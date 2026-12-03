"""Adapter-neutral container editing; binary codecs are supplied by the caller."""
from collections.abc import Mapping
import re


def rename_reference(value, old, new):
    if not isinstance(value, str):
        return value
    pattern = re.compile(r'([pP])' + re.escape(str(old)) + r'(?!\d)')
    return pattern.sub(lambda m: m[1] + str(new), value)


def rename_tree(value, old, new):
    if isinstance(value, Mapping):
        return {key: rename_tree(item, old, new) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(rename_tree(item, old, new) for item in value)
    return rename_reference(value, old, new)


class Container:
    def __init__(self, data, loader):
        self.env = loader(data)

    def objects(self, kind):
        return (obj for obj in self.env.objects if obj.type.name == kind)

    def encode(self):
        result = self.env.file.save(packer='lz4')
        if not isinstance(result, (bytes, bytearray)) or not result:
            raise ValueError('Container serializer returned no bytes')
        return bytes(result)

    def rename(self, old, new, container_name, deep=False):
        for obj in self.objects('AssetBundle'):
            tree = obj.read_typetree()
            tree['m_Name'] = container_name
            tree['m_Container'] = [[rename_reference(k, old, new), v] for k, v in tree.get('m_Container', [])]
            obj.save_typetree(tree)
        types = ['GameObject', 'Mesh'] + (['Texture2D', 'Material'] if deep else [])
        for kind in types:
            for obj in self.objects(kind):
                value = obj.read()
                name = getattr(value, 'm_Name', '')
                renamed = rename_reference(name, old, new)
                if name != renamed:
                    value.m_Name = renamed
                    value.save()
        if deep:
            for obj in self.objects('TextAsset'):
                value = obj.read()
                value.m_Name = rename_reference(value.m_Name, old, new)
                text = value.m_Script
                if not isinstance(text, str):
                    text = bytes(text).decode('utf-8', 'surrogateescape')
                value.m_Script = rename_reference(text, old, new)
                value.save()
            for obj in self.objects('MonoBehaviour'):
                obj.save_typetree(rename_tree(obj.read_typetree(), old, new))

    def replace_text(self, text):
        objects = list(self.objects('TextAsset'))
        if not objects:
            raise ValueError('No TextAsset in container')
        for obj in objects:
            value = obj.read()
            value.m_Script = text
            value.save()

    def texture_values(self):
        return [obj.read() for obj in self.objects('Texture2D')]

    def replace_images(self, image, writer, name=None, keep_size=False):
        targets = [v for v in self.texture_values() if not name or v.m_Name == name]
        if not targets:
            raise ValueError(f'no Texture2D {name or ""} in bundle')
        if name and len(targets) != 1:
            raise ValueError('Ambiguous texture name: ' + name)
        for value in targets:
            size = (value.m_Width, value.m_Height) if keep_size else image.size
            source = image if image.size == size else image.resize(size)
            writer(value, source)


def write_texture(value, image, formats, prefer_compressed=True, *, strict_format=False):
    """Preserve sampling settings and encode one mip level; never retry OOM."""
    chosen = formats.BC7 if prefer_compressed else formats.RGBA32
    try:
        value.set_image(image, target_format=chosen, mipmap_count=1)
    except MemoryError:
        raise
    except Exception:
        if not prefer_compressed or strict_format:
            raise
        value.set_image(image, target_format=formats.RGBA32, mipmap_count=1)
    if strict_format and int(getattr(value,"m_TextureFormat",-1))!=int(chosen):
        raise ValueError("Texture encoder did not honor the explicitly selected format.")
    settings = getattr(value, 'm_TextureSettings', None)
    for field, setting in {'m_FilterMode':1, 'm_Aniso':2, 'm_MipBias':0.0,
                           'm_WrapMode':1, 'm_WrapU':1, 'm_WrapV':1, 'm_WrapW':1}.items():
        if hasattr(settings, field):
            setattr(settings, field, setting)
    value.save()

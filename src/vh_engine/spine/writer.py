"""Build a validated edit plan for a Unity Spine bundle.

UnityPy is supplied by the caller; edits are kept in memory until serialization.
"""
from copy import deepcopy
import json
from vh_engine.errors import VHError
from vh_engine.spine.atlas import rename_pages, select_animation, page_names


def text_value(value):
    script = value.m_Script
    return script if isinstance(script, str) else bytes(script).decode('utf-8', 'surrogateescape')


def material_template(env, shader_name):
    shaders = {}
    materials = []
    for obj in env.objects:
        if obj.type.name == 'Shader':
            tree = obj.read_typetree()
            if tree.get('m_ParsedForm', {}).get('m_Name') == shader_name:
                shaders[obj.path_id] = tree
        elif obj.type.name == 'Material':
            materials.append(obj.read_typetree())
    matches = [(mat, shaders[ptr['m_PathID']]) for mat in materials
               if (ptr := mat.get('m_Shader', {})).get('m_FileID') == 0 and ptr.get('m_PathID') in shaders]
    if len(matches) != 1:
        raise VHError('Expected one material linked to the local Spine shader')
    return matches[0]


def _entries(items):
    for item in items:
        if isinstance(item, dict):
            yield item['first'], item['second']
        else:
            yield item[0], item[1]


def _material_edits(obj, tree, template, objects):
    mat, shader = template
    ptr = tree['m_Shader']
    target = objects.get(ptr['m_PathID'])
    if ptr['m_FileID'] != 0 or target is None or target.type.name != 'Shader':
        raise VHError('Second page has no local shader')
    result = deepcopy(mat)
    result.update(m_Name=tree['m_Name'], m_Shader=deepcopy(ptr))
    local = dict(_entries(tree['m_SavedProperties']['m_TexEnvs']))
    for name, props in _entries(result['m_SavedProperties']['m_TexEnvs']):
        if name in local:
            props['m_Texture'] = deepcopy(local[name]['m_Texture'])
        elif props.get('m_Texture', {}).get('m_PathID'):
            raise VHError(f'Cannot transfer texture pointer {name} between bundles')
    return [(target.save_typetree, deepcopy(shader)), (obj.save_typetree, result)]


def rewrite(data, card, source, template, loader, image_writer):
    env = loader(data)
    objects = {obj.path_id: obj for obj in env.objects}
    names = {f'P{card}': 0, f'P{card}_2': 1}
    edits, images, actors = [], [], set()
    for obj in objects.values():
        kind = obj.type.name
        if kind == 'TextAsset':
            value = obj.read()
            text = text_value(value)
            if text.lstrip().startswith('{'):
                try:
                    parsed = json.loads(text)
                except ValueError:
                    continue
                if not isinstance(parsed, dict) or 'skeleton' not in parsed or 'animations' not in parsed:
                    continue
                replacement = select_animation(source.skel, source.anim, 'animation').decode('utf-8')
            elif '.png' in text[:300] and page_names(text):
                replacement = rename_pages(source.atlas, card)
            else:
                continue
            edits.append((lambda s, value=value: _save_text(value, s), replacement))
        elif kind == 'Texture2D':
            value = obj.read()
            index = names.get(value.m_Name)
            if index is None or index >= len(source.textures):
                continue
            texture = source.textures[index]
            if 'img' in texture:
                images.append((value, texture['img']))
            else:
                tree = obj.read_typetree()
                raw = bytes(texture['raw'])
                if not raw or min(int(texture['w']), int(texture['h'])) <= 0:
                    raise VHError('Invalid raw Spine texture')
                tree.update(m_Width=texture['w'], m_Height=texture['h'], m_TextureFormat=texture['fmt'],
                            m_MipCount=1, m_CompleteImageSize=len(raw))
                tree['image data'] = raw
                tree['m_StreamData'] = {'offset': 0, 'size': 0, 'path': ''}
                edits.append((obj.save_typetree, tree))
        elif kind == 'Material' and template is not None and len(source.pages) > 1:
            tree = obj.read_typetree()
            if tree.get('m_Name') == f'P{card}_P{card}_2':
                edits.extend(_material_edits(obj, tree, template, objects))
        elif kind == 'MonoBehaviour':
            try:
                tree = obj.read_typetree()
            except Exception:
                continue
            if {'skeletonDataAsset', '_animationName'} <= tree.keys():
                tree['_animationName'] = 'animation'
                if source.loop is not None and 'loop' in tree:
                    tree['loop'] = source.loop
                ptr = tree.get('m_GameObject', {})
                if ptr.get('m_FileID', 0) == 0:
                    actors.add(ptr.get('m_PathID'))
                edits.append((obj.save_typetree, tree))
    if actors and (source.scale or source.pos):
        for obj in objects.values():
            if obj.type.name != 'Transform':
                continue
            tree = obj.read_typetree()
            ptr = tree.get('m_GameObject', {})
            if ptr.get('m_FileID', 0) != 0 or ptr.get('m_PathID') not in actors:
                continue
            if source.scale:
                tree['m_LocalScale'] = dict(source.scale)
            if source.pos:
                tree['m_LocalPosition'] = dict(source.pos)
            edits.append((obj.save_typetree, tree))
    if not edits and not images:
        return data
    for save, value in edits:
        save(value)
    for value, image in images:
        image_writer(value, image)
    return env.file.save(packer='lz4')


def _save_text(value, script):
    value.m_Script = script
    value.save()

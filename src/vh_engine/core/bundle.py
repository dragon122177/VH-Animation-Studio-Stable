"""Runtime bindings for the VH container service; UnityPy provides binary codecs."""
import UnityPy
from UnityPy.enums import TextureFormat
from vh_engine.formats.bundle import Container, rename_reference, write_texture
from vh_engine.errors import VHError

retag_str = rename_reference

def bundle_name(h):
    return h[:2] + '/' + h

def retag(data, old, new, h, deep):
    container = Container(data, UnityPy.load)
    container.rename(old, new, bundle_name(h), deep)
    return container.encode()

def set_image(d, img, bc7=True, *, strict_format=False):
    try:
        write_texture(d, img, TextureFormat, bc7, strict_format=strict_format)
    except MemoryError as exc:
        raise VHError(f'not enough memory to pack a {img.width}x{img.height} texture; reduce frame size or count') from exc
    except Exception as exc:
        if strict_format:
            raise VHError(f"Explicit {'BC7' if bc7 else 'RGBA32'} encoding failed; no automatic format fallback: {exc}") from exc
        raise

def replace_texture(data, img, name=None, keep_size=False, bc7=True, *, strict_format=False):
    container = Container(data, UnityPy.load)
    container.replace_images(img, lambda v, image: set_image(v, image, bc7, strict_format=strict_format), name, keep_size)
    return container.encode()

def replace_textasset(data, text):
    container = Container(data, UnityPy.load)
    container.replace_text(text)
    return container.encode()

def textures(data):
    return Container(data, UnityPy.load).texture_values()

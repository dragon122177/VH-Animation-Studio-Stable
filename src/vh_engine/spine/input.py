"""Validated Spine JSON/atlas/PNG import from local folders or ZIP archives."""
from pathlib import PurePosixPath
from io import BytesIO
import json
import re
import math
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.spine.atlas import parse_atlas

MAX_FILE = 128 * 1024 * 1024
MAX_PIXELS = 64 * 1024 * 1024


def _name(name):
    p = PurePosixPath(str(name).replace('\\','/'))
    if p.is_absolute() or '..' in p.parts or ':' in str(p):
        raise VHError('Unsafe path in Spine input')
    return p


def read_package(files, animation=None):
    entries = {}
    for key, reader in files.items():
        path = _name(key)
        canonical = str(path).casefold()
        if canonical in entries:
            raise VHError('Duplicate Spine input filename')
        entries[canonical] = (path, reader)
    def read(reader):
        data = reader()
        if not isinstance(data, bytes) or len(data) > MAX_FILE:
            raise VHError('Invalid or oversized Spine resource')
        return data
    atlases = [(path,reader) for path,reader in entries.values() if path.name.lower().endswith(('.atlas','.atlas.txt'))]
    if len(atlases) != 1:
        raise VHError('Select exactly one Spine atlas')
    atlas_path, atlas_reader = atlases[0]
    try:
        atlas = read(atlas_reader).decode('utf-8-sig')
    except UnicodeError as exc:
        raise VHError('Atlas must contain UTF-8 text') from exc
    skeletons = []
    for path,reader in entries.values():
        if path.name.lower().endswith(('.json','.json.txt')):
            try:
                doc = json.loads(read(reader).decode('utf-8-sig'))
            except (ValueError,UnicodeError):
                continue
            if isinstance(doc,dict) and isinstance(doc.get('animations'),dict) and isinstance(doc.get('skeleton'),dict):
                skeletons.append(doc)
    if len(skeletons) != 1:
        raise VHError('Expected exactly one Spine skeleton JSON (binary .skel is not supported)')
    doc = skeletons[0]
    names = doc['animations']
    if not names or (animation is not None and animation not in names):
        raise VHError('Spine skeleton has no selected animation')
    pages = parse_atlas(atlas)
    if not 1 <= len(pages) <= 2:
        raise VHError('The current Spine template supports one or two atlas pages')
    if len({p.filename.casefold() for p in pages}) != len(pages):
        raise VHError('Duplicate atlas page')
    lines = atlas.splitlines()
    textures = []
    for i,page in enumerate(pages):
        name = _name(page.filename)
        if name.suffix.lower() != '.png':
            raise VHError('Spine atlas textures must be PNG')
        key = str(atlas_path.parent / name).casefold()
        if key not in entries:
            raise VHError(f'Missing atlas texture: {name}')
        end = pages[i+1].line if i+1 < len(pages) else len(lines)
        # PMA applies to each page, not the entire atlas.
        pma = any(re.fullmatch(r'\s*pma\s*:\s*true\s*',x,re.I) for x in lines[page.line+1:end])
        try:
            with Image.open(BytesIO(read(entries[key][1]))) as im:
                if im.format != 'PNG' or im.width * im.height > MAX_PIXELS:
                    raise VHError('Invalid or oversized PNG texture')
                rgba = im.convert('RGBA')
        except (OSError,ValueError,Image.DecompressionBombError) as exc:
            raise VHError(f'Invalid atlas texture: {name}') from exc
        if not pma:
            rgba = premultiply_image(rgba)
        textures.append({'img':rgba})
    return json.dumps(doc,ensure_ascii=False,separators=(',',':')).encode('utf-8'),atlas,textures


def fit_bounds(bounds, box, base_scale, unit, zoom):
    try:
        x,y,w,h = (float(bounds[k]) for k in ('x','y','width','height'))
        zoom = float(zoom)
    except (TypeError,KeyError,ValueError):
        return None
    if not all(map(math.isfinite,(x,y,w,h,zoom))) or min(w,h,zoom)<=0:
        return None
    bx,by,bw,bh=box
    ratio=min(bw/w,bh/h)*zoom
    size=ratio*base_scale
    return {'x':size,'y':size,'z':1.0},{'x':(bx+bw/2-(x+w/2)*ratio)*unit,'y':(by+bh/2-(y+h/2)*ratio)*unit,'z':0.0}


def skeleton_metadata(data):
    """Read runtime version and ordered animation names from one validated JSON schema."""
    try:
        doc = json.loads(data)
        if not isinstance(doc, dict):
            raise ValueError('expected an object')
        meta = doc.get('skeleton') or {}
        animations = doc.get('animations') or {}
        if not isinstance(meta, dict) or not isinstance(animations, dict):
            raise ValueError('invalid metadata or animations')
        parts = re.match(r'([0-9]+)\.([0-9]+)', str(meta.get('spine') or ''))
        version = tuple(map(int, parts.groups())) if parts else None
        return version, tuple(animations)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise VHError(f'Invalid Spine skeleton JSON: {exc}') from exc


def premultiply_image(image):
    # Pillow's integer premultiplication uses the same round-to-nearest rule.
    rgba = image.convert('RGBA')
    return Image.frombytes('RGBA', rgba.size, rgba.convert('RGBa').tobytes())

"""Texture exchange for existing independently cloned cut-ins."""
from pathlib import Path
from PIL import Image
from vh_engine.errors import VHError, NotOurs


def quality(logical, qualities):
    return next((name for name in reversed(qualities) if name in logical.split('/')), qualities[0])


def filename_component(name):
    if not isinstance(name, str) or not name or name in ('.','..') or any(c in name for c in '/\\:\x00'):
        raise VHError('Invalid texture name in bundle')
    return name


def export_images(ctx, card, folder, *, catalog, owned_paths, qualities, textures, loader):
    output = Path(folder)
    output.mkdir(parents=True, exist_ok=True)
    images, atlases = {}, {}
    for logical in owned_paths(catalog, card):
        path = ctx.game.find_logical(logical)
        if path is None:
            continue
        payload = path.read_bytes()
        prefix = quality(logical, qualities)
        for texture in textures(payload):
            target = output / (prefix + '_' + filename_component(texture.m_Name) + '.png')
            if target in images:
                raise VHError(f'Ambiguous exported texture: {target.name}')
            images[target] = texture.image.copy()
        if logical.endswith('.atlas'):
            texts = [obj.read().m_Script for obj in loader(payload).objects if obj.type.name == 'TextAsset']
            if len(texts) == 1:
                content = texts[0]
                atlases[output / f'{prefix}_P{card}.atlas.txt'] = content if isinstance(content, str) else bytes(content).decode('utf-8','replace')
    for path, image in images.items():
        image.save(path, format='PNG')
    for path, text in atlases.items():
        path.write_text(text, encoding='utf-8')
    return list(images)


def import_images(ctx, card, sources, *, cloned, transaction, owned_paths, qualities, textures, replace):
    if not cloned(ctx, card):
        raise NotOurs('Clone the cut-in before replacing textures; a borrowed cut-in shares its images.')
    selected = {}
    for path in map(Path, sources):
        prefix = next((q for q in sorted(qualities, key=len, reverse=True) if path.stem.startswith(q+'_')), None)
        if prefix is None:
            continue
        key = prefix, path.stem[len(prefix)+1:]
        if key in selected:
            raise VHError(f'Duplicate input texture: {path.name}')
        selected[key] = path
    if not selected:
        raise VHError('No file named like the exported ones (SD_xxx.png / HighEnd_HD_xxx.png)')
    tx = transaction(ctx, 'cutin.reskin', card)
    prepared = []
    count = 0
    for logical in owned_paths(tx.catalog, card):
        path = tx.game.find_logical(logical)
        if path is None:
            continue
        payload = path.read_bytes()
        prefix = quality(logical, qualities)
        matches = [(texture.m_Name, selected[(prefix,texture.m_Name)]) for texture in textures(payload) if (prefix,texture.m_Name) in selected]
        if not matches:
            continue
        if len({name for name,_ in matches}) != len(matches):
            raise VHError('Ambiguous texture in resource')
        tx._observe(path)
        for name, file in matches:
            try:
                with Image.open(file) as im:
                    payload = replace(payload, im.convert('RGBA'), name=name, keep_size=True)
            except OSError as exc:
                raise VHError(f'{file.name}: cannot read image ({exc})') from exc
        prepared.append((path,payload))
        count += len(matches)
    if not prepared:
        raise VHError('No matching texture names. Use the names from reskin export.')
    for path, payload in prepared:
        tx.put_existing(path,payload)
    tx.commit()
    return count

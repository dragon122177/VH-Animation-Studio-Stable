"""Local, deterministic discovery of Spine exports; no remote catalog required."""
import json
from pathlib import Path
import os
from vh_engine.installation.cardmap import resolve
from vh_engine.errors import VHError

ATLAS_EXT = ('.atlas', '.atlas.txt')
BUNDLE_EXT = ('.bundle', '.ab', '.unity3d', '.assetbundle', '.zip')
MAP_FILE = 'cards.json'


def has_atlas(names):
    return any(str(name).lower().endswith(ATLAS_EXT) for name in names)


def is_export(path):
    try:
        return has_atlas(p.name for p in Path(path).iterdir() if p.is_file())
    except OSError:
        return False


def read_mapping(folder):
    file = Path(folder)/MAP_FILE
    if not file.is_file():
        return {}
    try:
        value = json.loads(file.read_text(encoding='utf-8-sig'))
        if not isinstance(value, dict):
            raise ValueError('expected a JSON object')
        return {str(k): int(v) for k,v in value.items()}
    except (ValueError, TypeError, OSError) as exc:
        raise VHError(f'{file}: invalid card mapping ({exc})') from exc


def discover(root, index, names=None, depth_limit=4):
    root = Path(root)
    if not root.exists():
        raise VHError(f'not found: {root}')
    if root.is_file() or is_export(root):
        return []
    groups = {}
    def add(path, mapping, directory=False):
        if not directory and path.name not in mapping and '.' in path.name and path.suffix.lower() not in BUNDLE_EXT:
            return
        try:
            match = resolve(path.name, mapping, index, names)
        except ValueError as exc:
            raise VHError(f'Invalid card mapping for {path.name}: {exc}') from exc
        if match:
            groups.setdefault(path.parent, []).append((path.name,*match,path))
    mappings = {}
    for folder, children, files in os.walk(root, followlinks=False):
        path = Path(folder)
        depth = len(path.relative_to(root).parts)
        children[:] = sorted(name for name in children if not (path/name).is_symlink())
        if depth and has_atlas(files):
            children.clear()
            add(path,mappings.get(path.parent,{}),True)
            continue
        if depth >= depth_limit:
            children.clear()
        mapping = mappings[path] = read_mapping(path)
        for name in sorted(files):
            if name != MAP_FILE and not (path/name).is_symlink():
                add(path/name,mapping)
    def rank(row):
        stem = row[0].split('.',1)[0]
        return (not stem.isdigit(), int(stem) if stem.isdigit() else 0, row[0])
    winners = {}
    for folder, rows in sorted(groups.items(), key=lambda item:(-len(item[1]),str(item[0]))):
        for row in sorted(rows,key=rank):
            winners.setdefault(row[1],row)
    return [winners[key] for key in sorted(winners)]

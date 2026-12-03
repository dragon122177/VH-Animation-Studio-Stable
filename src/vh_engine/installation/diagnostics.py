"""Offline, read-only workspace fingerprint. No media, credentials or resource contents."""
import argparse
import hashlib
import json
from pathlib import Path


def report(root):
    root = Path(root).resolve()
    if not (root / 'src/vh_engine/__init__.py').is_file():
        raise ValueError('Select an existing workspace')
    files = {}
    for p in sorted((root / 'src').rglob('*.py')):
        if p.is_symlink() or any(x.is_symlink() for x in p.parents if x != root and root in x.parents):
            continue
        if not p.is_file():
            continue
        with p.open('rb') as stream:
            h = hashlib.sha256()
            for chunk in iter(lambda: stream.read(65536), b''):
                h.update(chunk)
        files[p.relative_to(root).as_posix()] = h.hexdigest()
    return {'schema': 1, 'source_sha256': files, 'environment_present': (root / '.venv').is_dir()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    data = json.dumps(report(args.root), indent=2, sort_keys=True)
    with args.output.open('x', encoding='utf-8') as f:
        f.write(data + '\n')
    print('Diagnostic saved. No source contents or personal media included.')


if __name__ == '__main__':
    main()

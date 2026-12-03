"""Explicit offline import of a user-supplied public cardinfo JSON file."""
import argparse
from pathlib import Path
from vh_engine.installation.cardmap import read_index, MAX_BYTES, public_index
from vh_engine.studio.services import replace_bytes
from vh_engine.core.journal import home_dir
import json


def import_file(path, destination):
    with Path(path).open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Card database exceeds size limit')
    index = public_index(json.loads(data))
    # Store only fields needed by VH, no artwork, descriptions, or prices.
    rows = [{'id': pc, 'name': name, 'misc_info': [{'konami_id': cid}]}
            for pc, (cid, name) in sorted(index.items())]
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    replace_bytes(destination, json.dumps({'data': rows}, ensure_ascii=False).encode('utf-8'))
    return len(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('json_file', type=Path)
    args = p.parse_args()
    print('Imported associations:', import_file(args.json_file, home_dir() / 'vh-cardinfo.json'))


if __name__ == '__main__':
    main()

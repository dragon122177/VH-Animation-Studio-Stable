"""VH passcode index. No embedded third-party card database or automatic network access."""
import json
from pathlib import Path
import re


MAX_BYTES = 80_000_000


def number(value):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,8}', str(value)):
        raise ValueError('Invalid card identifier')
    n = int(value)
    if not n:
        raise ValueError('Invalid card identifier')
    return n


def public_index(document):
    """Read YGOPRODeck cardinfo?misc=yes; only retain passcode, Konami ID and name.

    Conflicting associations are excluded, never resolved by guessing.
    """
    if not isinstance(document, dict) or not isinstance(document.get('data'), list):
        raise ValueError('Expected cardinfo JSON with a data array')
    result, conflicts = {}, set()
    for card in document['data']:
        if not isinstance(card, dict):
            continue
        for info in card.get('misc_info') or []:
            if not isinstance(info, dict):
                continue
            try:
                cid = number(info.get('konami_id'))
                pc = number(card.get('id'))
            except ValueError:
                continue
            name = card.get('name')
            if not isinstance(name, str) or not name.strip():
                continue
            if pc in result and result[pc][0] != cid:
                conflicts.add(pc)
            result[pc] = (cid, name)
    for pc in conflicts:
        result.pop(pc, None)
    if not result:
        raise ValueError('No usable passcode/Konami ID associations')
    return result


def read_index(path):
    path = Path(path)
    if not path.is_file():
        return {}
    with path.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Card database exceeds size limit')
    return public_index(json.loads(data))


def resolve(name, mapping, index, game_names=None):
    """Explicit file mapping, P<game ID>, or exact public passcode, in that order."""
    stem = name.split('.', 1)[0]
    if name in mapping:
        cid, label = number(mapping[name]), ''
    elif re.fullmatch(r'P[0-9]{1,8}', stem, re.I):
        cid, label = number(stem[1:]), ''
    elif re.fullmatch(r'[0-9]{1,8}', stem) and int(stem) in index:
        cid, label = index[int(stem)]
    else:
        return None
    if game_names is not None:
        if cid not in game_names:
            return None
        label = game_names[cid]
    return cid, label

"""Independent selection and read-only resource inventory primitives."""
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
import os
import unicodedata


def normalize(value):
    chars = unicodedata.normalize('NFKD', str(value)).casefold()
    return ' '.join(''.join(c if c.isalnum() or c == '_' else ' ' for c in chars
                           if not unicodedata.combining(c)).split())


def unquote(value):
    return str(value).strip().strip('"').strip("'").strip()


def numeric_id(value):
    text = unquote(value)
    return int(text) if text.isascii() and text.isdecimal() else None


def explicit_id(value):
    text = str(value).strip()
    return numeric_id(text.rsplit('·', 1)[-1]) if '·' in text else numeric_id(text)


def candidates(query, hits, name, preferred=None):
    """Resolve exact names before partial matches; never guess a fuzzy match."""
    ids = list(dict.fromkeys(hits))
    exact = [i for i in ids if normalize(name(i)) == normalize(query)]
    ids = exact or ids
    if preferred is not None:
        eligible = [i for i in ids if preferred(i)]
        ids = eligible or ids
    return ids


def user_path(value):
    text = unquote(value) if value is not None else ''
    if not text:
        raise ValueError('no file given')
    return Path(os.path.expandvars(os.path.expanduser(text)))


@dataclass
class CardInfo:
    id: int
    name: str = ''
    cutin: str = None
    runfx: str = None
    effects: list = field(default_factory=list)
    sibling_cutin: list = field(default_factory=list)
    sibling_runfx: list = field(default_factory=list)

    @property
    def animated(self):
        return bool(self.cutin or self.runfx)


class InventoryView:
    """Snapshot only; adapters supply status pairs and effect records."""
    def __init__(self, cutins, effects, effect_records, timings, db=None):
        self.db = db
        self.cutin = dict(cutins)
        self.runfx = dict(effects)
        records = defaultdict(list)
        for row in effect_records:
            timing = row.get('runTiming')
            records[row['mrk']].append((timings.get(timing, timing), row.get('seLabel') or '',
                                        row.get('effectPath') or ''))
        self.effects = dict(records)

    def info(self, cid):
        cid = int(cid)
        siblings = [s for s in self.db.same_name(cid) if s != cid] if self.db is not None else []
        return CardInfo(cid, self.db.name(cid) if self.db is not None else '',
                        self.cutin.get(cid), self.runfx.get(cid), list(self.effects.get(cid, ())),
                        [s for s in siblings if s in self.cutin], [s for s in siblings if s in self.runfx])

    def cards_with(self, what, source=None):
        table = {'cutin': self.cutin, 'runfx': self.runfx}[what]
        return [self.info(cid) for cid in sorted(table) if source is None or table[cid] == source]

    def search(self, query, has=None, limit=50):
        if limit <= 0 or self.db is None:
            return []
        if has not in (None, 'cutin', 'runfx', 'any', 'none'):
            raise ValueError('Unknown inventory filter: '+str(has))
        out = []
        for cid, _ in self.db.search(query, limit=10000):
            info = self.info(cid)
            if has is not None and not {'cutin':bool(info.cutin), 'runfx':bool(info.runfx),
                                        'any':info.animated, 'none':not info.animated}[has]:
                continue
            out.append(info)
            if len(out) == limit:
                break
        return out

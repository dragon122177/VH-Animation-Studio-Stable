"""Runtime bindings for registration tables, preserving their stored layouts."""
import UnityPy
from vh_engine.formats.bundle import Container
from vh_engine.history.registry import Registry, conform
from vh_engine.errors import AssetMissing
from vh_engine.history.transactions import read_table_snapshot, persist_table_snapshot

CUTIN_GATE = 'Duel/ScriptableObject/CardIndividualData'
RUNFX_GATE = 'Duel/ScriptableObject/CardRunEffectSetting'
RUNFX_SIG = ('mrk', 'effectNo', 'player', 'runTiming', 'effectPath', 'seLabel')
_conform = conform

def runfx_sig(e):
    return tuple(e.get(k) for k in RUNFX_SIG)

class _ScriptableFile:
    def __init__(self, game):
        self.game = game
        self.path = game.find_logical(self.LOGICAL)
        if not self.path:
            raise AssetMissing(f'{self.LOGICAL} not found')
        raw, self.source_digest = read_table_snapshot(self.path)
        self.container = Container(raw, UnityPy.load)
        matches = []
        for obj in self.container.objects('MonoBehaviour'):
            tree = obj.read_typetree()
            if self.FIELD in tree:
                matches.append((obj, tree))
        if len(matches) != 1:
            raise AssetMissing(f'Expected exactly one {self.FIELD} in {self.LOGICAL}, found {len(matches)}')
        self._obj, self.tt = matches[0]
        self.registry = Registry(self.tt[self.FIELD], self.KEYS)

    @property
    def rel(self):
        if self.path is None:
            raise AssetMissing(f'Registration table unavailable: {self.LOGICAL}')
        return self.game.rel(self.path)

    def save(self, ctx):
        self._obj.save_typetree(self.tt)
        payload = self.container.encode()
        self.source_digest = persist_table_snapshot(
            ctx, self.path, self.source_digest, payload)

class CutinGate(_ScriptableFile):
    LOGICAL, FIELD, KEYS = CUTIN_GATE, 'monsterCutinTable', ('mrk',)

    def mrks(self):
        return {r['mrk'] for r in self.registry.records}

    def add(self, mrk):
        return self.registry.add_unique({'mrk': int(mrk)})

    def remove(self, mrk):
        return bool(self.registry.remove(lambda r: r['mrk'] == mrk))

class RunFxGate(_ScriptableFile):
    LOGICAL, FIELD, KEYS = RUNFX_GATE, 'infoList', RUNFX_SIG

    @property
    def entries(self):
        return self.registry.records

    def for_card(self, mrk):
        return self.registry.matching('mrk', mrk)

    def template(self):
        if not self.entries:
            raise AssetMissing('The effect list is empty; cannot infer its schema')
        return self.entries[0]

    def append(self, entries):
        self.registry.append_conforming(entries)

    def remove_matching(self, entries):
        sigs = {runfx_sig(r) for r in entries}
        return len(self.registry.remove(lambda r: runfx_sig(r) in sigs))

    def remove_card(self, mrk):
        return self.registry.remove(lambda r: r.get('mrk') == mrk)

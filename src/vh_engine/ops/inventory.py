"""Connect resource status readers to the independent VH inventory view."""
from vh_engine.studio.selection import CardInfo, InventoryView
from vh_engine.core.gate import CutinGate, RunFxGate
from vh_engine.ops import cutin, runfx


class Inventory(InventoryView):
    def __init__(self, game, journal, db=None):
        cutin_gate, effect_gate = CutinGate(game), RunFxGate(game)
        super().__init__(cutin.list_cards(game, journal, gate=cutin_gate),
                         runfx.list_cards(game, journal, gate=effect_gate),
                         effect_gate.entries, runfx.TIMING, db)

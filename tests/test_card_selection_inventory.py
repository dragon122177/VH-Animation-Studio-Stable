from types import SimpleNamespace
import pytest
from vh_engine.studio.selection import normalize, numeric_id, explicit_id, candidates, user_path, InventoryView
from vh_engine import pick
from vh_engine.errors import Ambiguous, CardNotFound, VHError


class Database:
    names = {1:'Álpha', 2:'Alpha', 3:'Alpha Beta', 4:'Other'}
    last_fuzzy = False
    def name(self, cid): return self.names.get(cid, '')
    def same_name(self, cid): return [i for i in self.names if normalize(self.name(i)) == normalize(self.name(cid))]
    def search(self, text, limit):
        return [(i,n) for i,n in self.names.items() if normalize(text) in normalize(n)][:limit]


def test_ids():
    assert numeric_id(' "22959" ') == 22959
    assert numeric_id('²') is None
    assert numeric_id('１２') is None
    assert explicit_id('Alpha · 22959') == 22959
    assert explicit_id('Alpha · beta') is None
    assert not pick.needs_names('22959')
    assert pick.card(None, '22959') == 22959


def test_exact_and_preferred():
    db = Database()
    assert candidates('alpha',[1,2,3,1],db.name) == [1,2]
    with pytest.raises(Ambiguous) as exc: pick.card(db,'alpha')
    assert exc.value.candidates == [1,2]
    assert pick.card(db,'alpha',SimpleNamespace(cutin={2:'game'}),'cutin') == 2
    assert pick.card(db,'alpha beta') == 3


def test_fuzzy_never_guesses():
    db = Database(); db.last_fuzzy = True
    with pytest.raises(Ambiguous): pick.card(db,'other')
    with pytest.raises(CardNotFound): pick.card(db,'missing')
    with pytest.raises(VHError): pick.card(None,'other')


def test_path(monkeypatch,tmp_path):
    monkeypatch.setenv('VH_TEST_PATH',str(tmp_path))
    assert user_path('"$VH_TEST_PATH/with spaces.mp4"') == tmp_path/'with spaces.mp4'
    with pytest.raises(VHError): pick.path('  ')


def inventory():
    return InventoryView([(1,'game'),(2,'yours')],[(3,'wiped')],
                         [{'mrk':3,'runTiming':5,'seLabel':None,'effectPath':'effect'}],{5:'Start'},Database())


def test_inventory_status():
    view = inventory()
    assert view.info(1).sibling_cutin == [2]
    assert view.info(3).effects == [('Start','','effect')]
    assert [x.id for x in view.cards_with('cutin','yours')] == [2]
    assert view.info(4).animated is False


def test_inventory_filter():
    view = inventory()
    assert [x.id for x in view.search('alpha','runfx')] == [3]
    assert [x.id for x in view.search('alpha','any',limit=1)] == [1]
    assert [x.id for x in view.search('','none')] == [4]
    assert view.search('',limit=0) == []


def test_snapshot_isolation():
    view = inventory(); info = view.info(3); info.effects.clear()
    assert view.info(3).effects == [('Start','','effect')]
    assert InventoryView([],[],[],{}).search('anything') == []


def test_adapter_integration(monkeypatch):
    from vh_engine.ops import inventory as mod
    monkeypatch.setattr(mod,'CutinGate',lambda g:object())
    monkeypatch.setattr(mod,'RunFxGate',lambda g:SimpleNamespace(entries=[{'mrk':1,'runTiming':1}]))
    monkeypatch.setattr(mod.cutin,'list_cards',lambda *a,**k:[(1,'game')])
    monkeypatch.setattr(mod.runfx,'list_cards',lambda *a,**k:[(1,'yours')])
    view = mod.Inventory(None,None,Database())
    assert view.info(1).cutin == 'game' and view.info(1).runfx == 'yours'

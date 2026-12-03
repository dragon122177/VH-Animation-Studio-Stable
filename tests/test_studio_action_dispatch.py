import ast
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from vh_engine.studio.studio_actions import local_source, texture_sources, framing_size, resync_report
from vh_engine.errors import VHError


def test_source_paths(tmp_path):
    file = tmp_path / 'a.png'; file.write_bytes(b'png')
    assert local_source(file, 'texture') == str(file)
    assert local_source(tmp_path, 'Spine', allow_folder=True) == str(tmp_path)
    assert texture_sources([file, file]) == [str(file)]
    with pytest.raises(VHError): local_source(tmp_path, 'file')
    with pytest.raises(VHError): local_source(tmp_path/'missing', 'Spine', allow_folder=True)
    with pytest.raises(VHError): local_source('', 'Spine')
    other = tmp_path/'a.txt'; other.touch()
    with pytest.raises(VHError): texture_sources([other])

@pytest.mark.parametrize('value',[float('nan'),float('inf'),0,-1])
def test_invalid_framing(value):
    with pytest.raises(VHError): framing_size(value)


def test_framing_and_sync():
    assert framing_size(400)==400
    summary, issues = resync_report({'cutin':[1], 'runfx':[], 'catalog':2,'lost_files':['a'],'moved':['b'],'broken':{42:None},'game_took_over':[8],'sound_reset':['SE']})
    assert 'catalog fixes 2' in summary and 'lost 1' in summary
    assert len(issues)==4 and '42:' in issues[1]
    assert resync_report({})[1]==()


def method(name):
    p=Path(__file__).resolve().parents[1]/'src/vh_engine/gui/app.py'
    from gui_source import gui_methods
    node=gui_methods()[name]
    env={};exec(compile(ast.Module(body=[node],type_ignores=[]),str(p),'exec'),env)
    return env[name]


def test_remove_dispatch():
    op=Mock(); picker=NS(value=lambda:42)
    view=NS(need_game=lambda:True,_confirm=lambda _:True,run=Mock())
    method('_remove_selected')(view,picker,op,'animation')
    view.run.assert_called_once_with(op,42)
    view._confirm=lambda _:False
    method('_remove_selected')(view,picker,op,'animation')
    assert view.run.call_count==1


def test_spine_dispatch(tmp_path):
    from vh_engine.ops.spine import port_card, port_all
    view=NS(need_game=lambda:True,_spine_src=lambda:str(tmp_path),cut_force=NS(isChecked=lambda:True),cut_card=NS(value=lambda:17),_confirm=lambda _:True,run=Mock())
    fn=method('_dispatch_spine'); fn(view,batch=False)
    view.run.assert_called_with(port_card,17,str(tmp_path),force=True)
    fn(view,batch=True);view.run.assert_called_with(port_all,str(tmp_path),force=True)
    view._confirm=lambda _:False;fn(view,batch=True);assert view.run.call_count==2


def test_inventory_cache_installation(monkeypatch):
    import vh_engine.ops.inventory as inv
    factory=Mock(side_effect=lambda *a: object());monkeypatch.setattr(inv,'Inventory',factory)
    view=NS(ctx=NS(game=object(),journal=object()),db=object(),_inv=None)
    fn=method('_inventory'); first=fn(view);assert fn(view) is first
    view.ctx=NS(game=object(),journal=object()); assert fn(view) is not first
    assert factory.call_count==2

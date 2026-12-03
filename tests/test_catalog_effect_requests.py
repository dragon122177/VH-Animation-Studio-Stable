from types import SimpleNamespace as NS
from unittest.mock import Mock
from pathlib import Path
import ast
import pytest
from vh_engine.studio.selection import InventoryView
from vh_engine.installation.index import NameIndex
from vh_engine.errors import VHError
from vh_engine.studio.studio_actions import catalog_page, effect_request, sound_request, spine_check_summary, sync_snapshot


def inventory():
    return InventoryView([(1,'game'), (9,'yours')], [(2,'game')], [], {}, NameIndex({i:f'Card {i}' for i in range(1,8)}))


def test_catalog_browse_and_pagination():
    inv=inventory()
    p=catalog_page(inv,size=3)
    assert (p.total,p.pages,p.index)==(8,3,0)
    assert [r.id for r in p.rows]==[1,2,3]
    assert [r.id for r in catalog_page(inv,index=99,size=3).rows]==[7,9]
    assert catalog_page(inv,index=-1,size=3).index==0


@pytest.mark.parametrize('kind,ids',[('cutin',[1,9]),('runfx',[2]),('any',[1,2,9]),('none',[3,4,5,6,7])])
def test_catalog_filters_without_query(kind,ids):
    assert [r.id for r in catalog_page(inventory(),kind=kind).rows]==ids


def test_query_filters_before_pagination():
    assert catalog_page(inventory(),'Card', 'none',size=2).total==5
    assert [r.id for r in catalog_page(inventory(),'Card 2').rows]==[2]


def test_effect_request_preserves_settings():
    source, options=effect_request(' frames ',48,768,6,'square',' SE_A ',True)
    assert source=='frames' and options==dict(n=48,cell=768,duration=6,mode='square',se_label='SE_A',video_audio=True)
    assert effect_request('v',48,768,6,'full','',False)[1]['se_label']==''


@pytest.mark.parametrize('args',[('',48,768,6,'full','',False),('v',48,768,6,'full','',True),('v',48,768,float('nan'),'full','A',True)])
def test_invalid_effect_request(args):
    with pytest.raises(VHError): effect_request(*args)


def test_sound_and_spine_reports():
    assert sound_request(' A ',' foo.wav ')==('A','foo.wav')
    assert sound_request('A')=='A'
    with pytest.raises(VHError): sound_request('A',' ')
    assert spine_check_summary([(1,'a',[]),(2,'b',['missing'])])==(2,((2,'b',('missing',)),))


def test_sync_snapshot():
    data=dict(rows=[dict(card=1,status='installed',source='a'),dict(card=2,status='missing',source='b')],group='g',fingerprint='x')
    assert sync_snapshot(data,NS(name=lambda c:str(c)))==([(1,'1','installed','a'),(2,'2','missing','b')],1,('g','x'))


def test_effect_callback_dispatch():
    source=Path(__file__).resolve().parents[1]/'src/vh_engine/gui/app.py'
    from gui_source import gui_methods
    node=gui_methods()['on_fx_video']
    scope={'VHError':VHError,'QMessageBox':Mock()};exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),scope)
    c=NS(fv_src=NS(text=lambda:'clip'),fv_frames=NS(value=lambda:48),fv_cell=NS(value=lambda:768),fv_dur=NS(value=lambda:6),fv_mode=NS(currentData=lambda:'square'),fv_sound=NS(currentText=lambda:'SE'),fv_audio=NS(isChecked=lambda:True),fv_lossless=NS(isChecked=lambda:True),fx_card=NS(value=lambda:42),run=Mock())
    scope['on_fx_video'](c)
    assert c.run.call_args.args[1:]==(42,'clip') and c.run.call_args.kwargs['video_audio'] and c.run.call_args.kwargs['lossless']

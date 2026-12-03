"""V31 compatibility coverage without authentic game assets or a live Qt process."""
import argparse
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from vh_engine.cli import build_parser, Session, COMMANDS
from vh_engine.errors import VHError
from vh_engine.spine.bundle_reader import extract, inspect_assets, classify_text, attachments
from vh_engine.studio.views import card_row, card_detail, donor_rows, history_rows, search_cards, fill_table
from vh_engine.studio.selection import CardInfo
from vh_engine.core.journal import Record

@pytest.mark.parametrize('route,extra,action', [
 ('menu',[],'ui'),('f',['Leo'],'search'),('remove',['1'],'rm'),('log',['--names'],'history'),
 ('fxsound info',['SE_A'],'sound_info'),('cutin video',['12','a.mp4','--replace-existing','--pop'],'video'),
 ('fxvideo',['12','a.mp4','--no-audio'],'fxvideo'),('spine',['folder','--all'],'spine'),
 ('mod export',['--name','Demo','--record','abc'],'mod'),('cutin reskin-import',['12','a.png'],'texture_in')])
def test_cli_routes(route,extra,action):
    result=build_parser().parse_args(route.split()+extra)
    assert result.action==action

def test_cli_native_keeps_zoom_and_no_donor(monkeypatch):
    from vh_engine.ops.video import cutin_flip
    from vh_engine import cli
    args=build_parser().parse_args('cutin video 123 source.mp4 --replace-existing --pop --sharp'.split())
    monkeypatch.setattr(cli,'_path',lambda x:x)
    apply=Mock(return_value='ok');monkeypatch.setattr(cutin_flip,'apply',apply)
    ctx=NS();assert Session(ctx,args).execute()=='ok'
    assert apply.call_args.args==(ctx,123,'source.mp4')
    assert apply.call_args.kwargs['donor'] is None and apply.call_args.kwargs['pop'] is True and apply.call_args.kwargs['sharp'] is True


def unity_obj(role,id=1,payload=None,tree=None):
    return NS(type=NS(name=role),path_id=id,read=lambda:payload,read_typetree=lambda:tree)

def bundle():
    doc={'skeleton':{'spine':'4.2'},'animations':{'idle':{}},'skins':[{'attachments':{'slot':{'a':{'path':'region'}}}}]}
    image=NS(m_Name='page',m_Width=2,m_Height=2,m_TextureFormat=4,get_image_data=lambda:b'pixels')
    return NS(objects=[unity_obj('TextAsset',1,NS(m_Script=json.dumps(doc))),unity_obj('TextAsset',2,NS(m_Script='page.png\nsize: 2,2\nregion\n')),unity_obj('Texture2D',3,image),unity_obj('MonoBehaviour',4,tree={'skeletonDataAsset':{},'_animationName':'idle','loop':True,'m_GameObject':{'m_PathID':5}}),unity_obj('GameObject',5,tree={'m_Component':[{'component':{'m_PathID':6}}]}),unity_obj('Transform',6,tree={'m_LocalScale':{'x':2},'m_LocalPosition':{'x':3}})])

def test_bundle_read_links_animation_and_transform():
    skel,atlas,textures,options=extract(bundle())
    assert json.loads(skel)['animations']=={'idle':{}}
    assert textures==[dict(raw=b'pixels',w=2,h=2,fmt=4)]
    assert options['anim']=='idle' and options['scale']=={'x':2} and options['pos']=={'x':3}
    assert options['loop'] is True

def test_bundle_missing_and_duplicate_textures():
    env=bundle(); env.objects=[o for o in env.objects if o.type.name!='Texture2D']
    with pytest.raises(VHError,match='expected one match'): extract(env)
    env=bundle(); env.objects.append(env.objects[2])
    with pytest.raises(VHError,match='expected one match'): extract(env)

def test_bundle_validation_reports_missing_references(tmp_path):
    path=tmp_path/'asset';path.write_bytes(b'dummy');env=bundle()
    assert not inspect_assets([('HD','asset',path)],lambda _:env,123,'Spine/Skeleton')
    env.objects=[o for o in env.objects if o.type.name!='Texture2D']
    env.objects.append(unity_obj('MonoBehaviour',9,tree={'skeletonDataAsset':{},'animationName':'absent'}))
    issues=inspect_assets([('HD','asset',path)],lambda _:env,123,'Spine/Skeleton')
    assert any('missing texture' in x for x in issues) and any('absent' in x for x in issues)

def test_unrelated_text_not_atlas():
    assert classify_text('some file.png mentioned in prose')==(None,None)
    assert classify_text('{"note":"example"}')==(None,None)

def test_gui_preserves_card_metadata_and_escapes_names():
    c=CardInfo(42,'<script>',None,'yours',[('chain','SE_A','x/path')],[13],[])
    assert card_row(c)==(42,'<script>','-','yours','cut-in on 13')
    assert '&lt;script&gt;' in card_detail(c) and 'SE_A' in card_detail(c)
    assert list(donor_rows([(42,'chain','SE_A','path',False)]))[0][-1]=='path  [not downloaded]'
    assert list(history_rows([Record('cutin.video',42,meta={'source':'a.mp4'})]))[0][-1]=='a.mp4'

def test_gui_table_restores_state_even_when_render_fails():
    table=Mock();table.isSortingEnabled.return_value=True;table.updatesEnabled.return_value=True
    def fail(x): raise RuntimeError('render failure')
    with pytest.raises(RuntimeError): fill_table(table,[(1,2)],fail,lambda t:None)
    assert table.setUpdatesEnabled.call_args.args==(True,) and table.setSortingEnabled.call_args.args==(True,)

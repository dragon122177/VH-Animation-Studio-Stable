from pathlib import Path
from types import SimpleNamespace as NS
import hashlib
import numpy as np
from PIL import Image
import pytest
from vh_engine.imaging.motion import apply_motion, validate
from vh_engine.ops.scene_inspect import describe, original_data


def test_background_is_behind_transition_and_overlay(tmp_path):
    bg=tmp_path/'bg.png'; Image.new('RGBA',(8,8),(0,0,255,255)).save(bg)
    overlay=tmp_path/'overlay.png'; Image.new('RGBA',(8,8),(0,0,0,0)).save(overlay)
    original=np.zeros((8,16,4),np.uint8); original[3:5,7:9]=[255,0,0,255]
    out=apply_motion([original.copy() for _ in range(3)],3,{'backdrop':str(bg),'overlay':str(overlay),'entrance':'fade','seconds':.5})
    assert tuple(out[0][3,7])==(0,0,255,255)
    assert tuple(out[1][3,7])==(255,0,0,255)
    assert tuple(out[1][0,4])==(0,0,255,255)
    assert out[1][0,0,3]==0


def test_backdrop_scale_and_alpha(tmp_path):
    bg=tmp_path/'bg.png'; Image.new('RGBA',(8,8),(0,0,255,255)).save(bg)
    out=apply_motion([np.zeros((8,8,4),np.uint8)],1,{'backdrop':str(bg),'backdrop_scale':.5,'backdrop_opacity':.5})[0]
    assert out[0,0,3]==0 and out[4,4,3]==128
    with pytest.raises(ValueError): validate({'backdrop_scale':float('nan')})


def test_both_media_saved_and_verified(tmp_path):
    from vh_engine.ops.autosync import save_recipe,resolve_settings
    paths=[tmp_path/n for n in ('source.mp4','overlay.png','background.gif')]
    for i,p in enumerate(paths): p.write_bytes(bytes([i]))
    ctx=NS(dry_run=False,journal=NS(folder=tmp_path/'journal'))
    recipe=save_recipe(ctx,1,paths[0],{'motion_options':{'overlay':str(paths[1]),'backdrop':str(paths[2]),'entrance':'fade'}})
    for p in paths: p.unlink()
    motion=resolve_settings(ctx,recipe)['motion_options']
    assert Path(motion['overlay']).read_bytes()==b'\x01'
    assert Path(motion['backdrop']).read_bytes()==b'\x02'
    Path(motion['backdrop']).write_bytes(b'bad')
    with pytest.raises(Exception,match='Saved backdrop changed'): resolve_settings(ctx,recipe)


def test_inspector_names_are_candidates_and_skeleton_slots_visible():
    tex=NS(type=NS(name='Texture2D'),read=lambda:NS(m_Name='BackgroundSquare',m_Width=128,m_Height=128))
    text=NS(type=NS(name='TextAsset'),read=lambda:NS(m_Name='P1',m_Script='{"bones":[],"slots":[{"name":"panel","attachment":"bg"}]}'))
    rows=describe([tex,text]); assert rows[0]['candidate'] and rows[1]['candidate']; assert rows[1]['attachments']==['bg']


def test_original_backup_only_if_verified(tmp_path):
    p=tmp_path/'current'; p.write_bytes(b'new'); b=tmp_path/'backup'; b.write_bytes(b'old')
    ctx=NS(game=NS(rel=lambda p:'current'),journal=NS(backup_path=lambda *args:b))
    rec=NS(modified={'current':'backup'},meta={'original_hashes':{'P1':hashlib.sha256(b'old').hexdigest()}})
    assert original_data(ctx,'P1',p,[rec])==(b'old','verified original backup')
    b.write_bytes(b'bad'); assert original_data(ctx,'P1',p,[rec])[0]==b'new'

def test_runtime_pop_independent():
    from vh_engine.ops.video.cutin_flip import resolve_pop
    options={'entrance':'fade'}
    assert resolve_pop('white',True,options) is True
    assert resolve_pop('matte',False,options) is False
    assert resolve_pop('matte',None,options) is False
    assert resolve_pop('matte',None,None) is True


def test_legacy_original_backup(tmp_path):
    p=tmp_path/'current'; p.write_bytes(b'new'); b=tmp_path/'backup'; b.write_bytes(b'old')
    ctx=NS(game=NS(rel=lambda p:'current'),journal=NS(backup_path=lambda *args:b))
    rec=NS(modified={'current':'backup'},meta={'original_hashes':{'P1':hashlib.sha1(b'old').hexdigest()[:16]}})
    assert original_data(ctx,'P1',p,[rec])==(b'old','original backup matches legacy journal digest')

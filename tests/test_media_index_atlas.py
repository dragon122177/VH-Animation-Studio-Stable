import json
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from vh_engine.installation.resources import SnapshotCache, DependencyIndex
from vh_engine.imaging.media import decode_frames, grid_layout, assemble
from vh_engine.formats.serialization import atlas_text, skeleton_text


def test_content_cache():
    cache=SnapshotCache(); calls=[]
    def decode(b):
        calls.append(b); return json.loads(b)
    a=cache.read(b'{"x":1}',decode); a['x']=9
    assert cache.read(b'{"x":1}',decode)=={'x':1}
    assert cache.read(b'{"x":2}',decode)=={'x':2}
    assert len(calls)==2


def test_index_preserves_metadata():
    data={'informations':[{'assetName':'a','dependencies':['b'],'unknown':9}],'meta':1}
    index=DependencyIndex(data)
    assert index.assign('a',['c'])==['b']
    assert index.assign('x',[]) is None
    assert index.dependencies('a')==['c']
    index.discard('x')
    assert data=={'informations':[{'assetName':'a','dependencies':['c'],'unknown':9}],'meta':1}


def test_catalog_invalidation(tmp_path):
    from vh_engine.core.catalog import Catalog, encode
    from types import SimpleNamespace
    p=tmp_path/'catalog'; game=SimpleNamespace(find=lambda _:p)
    first={'informations':[{'assetName':'a','dependencies':[]}]}
    p.write_bytes(encode(first)); c=Catalog(game); c.set('local',[])
    assert 'local' not in Catalog(game)
    first['informations'].append({'assetName':'b','dependencies':['a']})
    p.write_bytes(encode(first)); assert Catalog(game).deps('b')==['a']


def test_image_folder(tmp_path):
    for i in range(3): Image.new('RGB',(12,8),(i*50,0,0)).save(tmp_path/f'{i:02}.png')
    (tmp_path/'ignore.txt').write_text('x')
    frames=decode_frames(tmp_path,10)
    assert len(frames)==3 and [int(x[0,0,0]) for x in frames]==[0,50,100]


def test_video(tmp_path):
    import cv2
    p=tmp_path/'sample.mp4'; writer=cv2.VideoWriter(str(p),cv2.VideoWriter_fourcc(*'mp4v'),10,(32,24))
    assert writer.isOpened()
    for i in range(10): writer.write(np.full((24,32,3),i*20,np.uint8))
    writer.release()
    frames=decode_frames(p,10)
    assert len(frames)==10 and frames[-1].mean()>150 and frames[0].mean()<5
    assert all(a.shape==(24,32,3) for a in frames)


def test_grid_portrait():
    c,r=grid_layout(15,512,1536,4096)
    assert c*512<=4096 and r*1536<=4096 and c*r>=15


def test_grid_wide():
    c,r=grid_layout(18,1280,256,4096)
    assert c*1280<=4096 and r*256<=4096 and c*r>=18


def test_grid_capacity():
    with pytest.raises(ValueError): grid_layout(24,512,1536,4096)


def test_pack_and_alpha():
    frames=[np.full((8,12,4),(100,200,255,128),np.uint8) for _ in range(3)]
    sheet,c,r,regions=assemble(frames,True,limit=64)
    assert sheet.getpixel((0,0))==(50,100,128,128)
    assert frames==[None]*3
    assert len(regions)==3 and sheet.size==(c*12,r*8)
    assert 'bounds:' in atlas_text('page.png',sheet.size,regions)


def test_invalid_pack():
    f=[np.zeros((8,12,4),np.uint8),np.zeros((8,10,4),np.uint8)]
    with pytest.raises(ValueError): assemble(f,True)
    assert all(x is not None for x in f)


def test_serialization():
    j=json.loads(skeleton_text(2000,2900,['frame_0','frame_1'],8,False))
    assert 'bones' not in j['animations']['animation']
    assert j['animations']['animation']['slots']['frame']['attachment'][-1]['time']==8
    assert j['skeleton']['width']==2000
    assert 'bones' in json.loads(skeleton_text(20,30,['a','b'],8,True))['animations']['animation']
    with pytest.raises(ValueError): atlas_text('page.png',(8,8),[('a',4,4,8,8)])
    with pytest.raises(ValueError): skeleton_text(20,30,['a','a'],8)


def test_directory_counts(tmp_path):
    from vh_engine.installation.resources import DirectoryCounts
    a=tmp_path/'first'/'0000'/'ab'; b=tmp_path/'second'/'0000'/'ab'
    a.mkdir(parents=True); b.mkdir(parents=True)
    for i in range(3): (a/str(i)).touch()
    (b/'0').touch()
    c=DirectoryCounts()
    assert c.active_root(tmp_path)==a.parent
    for i in range(1,5): (b/str(i)).touch()
    assert c.active_root(tmp_path)==b.parent
    assert c.count(b,fresh=True)==5

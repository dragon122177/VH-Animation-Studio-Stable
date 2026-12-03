from types import SimpleNamespace as NS
from pathlib import Path
import pytest
from PIL import Image
from vh_engine.errors import VHError, NotOurs
from vh_engine.spine.discovery import discover
from vh_engine.formats.texture_io import export_images, import_images


def test_discovery_local_and_mapping(tmp_path):
    (tmp_path/'P123.zip').write_bytes(b'fake')
    d=tmp_path/'P456';d.mkdir();(d/'a.atlas').write_text('a.png')
    (tmp_path/'custom.bundle').write_bytes(b'fake')
    (tmp_path/'cards.json').write_text('{"custom.bundle":789}')
    assert [r[1] for r in discover(tmp_path,{}, {123:'One',456:'Two',789:'Three'})]==[123,456,789]
    assert [r[1] for r in discover(tmp_path,{}, {456:'Two'})]==[456]


def test_discovery_no_external_symlink(tmp_path):
    outside=tmp_path/'other';outside.mkdir();(outside/'P222.zip').write_bytes(b'x')
    root=tmp_path/'root';root.mkdir();(root/'link').symlink_to(outside,target_is_directory=True)
    assert discover(root,{})==[]


def test_texture_import_stages_all_before_commit(tmp_path):
    original=tmp_path/'resource';original.write_bytes(b'orig')
    source=tmp_path/'HighEnd_HD_hero.png';Image.new('RGBA',(4,4),'red').save(source)
    calls=[]
    game=NS(find_logical=lambda _:original)
    tx=NS(game=game,catalog=None,_observe=lambda p:calls.append(('watch',p)),put_existing=lambda p,b:calls.append(('stage',b)),commit=lambda:calls.append(('commit',)))
    kw=dict(cloned=lambda *_:True,transaction=lambda *_:tx,owned_paths=lambda *_:['a/HighEnd_HD/hero'],qualities=('SD','HighEnd_HD'),textures=lambda _: [NS(m_Name='hero')],replace=lambda data,img,**k:data+b'new')
    assert import_images(NS(),7,[source],**kw)==1
    assert calls==[('watch',original),('stage',b'orignew'),('commit',)]
    assert original.read_bytes()==b'orig'
    with pytest.raises(VHError,match='Duplicate'):import_images(NS(),7,[source,source],**kw)
    kw['cloned']=lambda *_:False
    with pytest.raises(NotOurs):import_images(NS(),7,[source],**kw)


def test_texture_export_rejects_path_escape(tmp_path):
    resource=tmp_path/'bundle';resource.write_bytes(b'abc')
    ctx=NS(game=NS(find_logical=lambda _:resource))
    kw=dict(catalog=None,owned_paths=lambda *_:['a/SD/hero'],qualities=('SD','HighEnd_HD'),textures=lambda _: [NS(m_Name='../escape',image=Image.new('RGBA',(4,4)))],loader=None)
    with pytest.raises(VHError,match='Invalid texture name'):export_images(ctx,1,tmp_path/'out',**kw)
    assert not (tmp_path/'escape.png').exists()

from types import SimpleNamespace as NS
from pathlib import Path
import pytest
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal, Record
from vh_engine.ops import tx
from vh_engine.errors import VHError

@pytest.fixture
def example(tmp_path):
    root=tmp_path/'game'; root.mkdir()
    game=NS(root=root,abs=lambda rel:root/rel,rel=lambda p:Path(p).relative_to(root).as_posix())
    j=Journal(tmp_path/'history')
    return Ctx(game,journal=j,check_running=False)

def add(ctx, op='cutin.clone', card=1):
    rec=Record(op,card)
    a=ctx.game.abs('a'); a.write_bytes(b'original')
    ctx.journal.backup(rec,a,'a'); a.write_bytes(b'changed')
    b=ctx.game.abs('b'); b.write_bytes(b'created'); rec.created=['b']
    rec.meta['sha']={x:tx.sha_of(ctx.game.abs(x).read_bytes()) for x in ['a','b']}
    ctx.journal.commit(rec)
    return rec,a,b

def test_full_undo(example):
    rec,a,b=add(example)
    tx.undo(example,[rec])
    assert a.read_bytes()==b'original' and not b.exists()
    assert not example.journal.load()
    assert example.journal.backup_path(rec,'a').exists()

def test_undo_delete_failure(example,monkeypatch):
    rec,a,b=add(example)
    delete=example.delete
    def fail(path):
        delete(path); raise OSError('failed after delete')
    monkeypatch.setattr(example,'delete',fail)
    with pytest.raises(OSError): tx.undo(example,[rec])
    assert a.read_bytes()==b'changed' and b.read_bytes()==b'created'
    assert example.journal.load()==[rec]

def test_undo_history_failure(example,monkeypatch):
    rec,a,b=add(example)
    def fail(records): raise OSError('history failure')
    monkeypatch.setattr(example.journal,'_save',fail)
    with pytest.raises(OSError): tx.undo(example,[rec])
    assert a.read_bytes()==b'changed' and b.read_bytes()==b'created'
    assert example.journal.load()==[rec]

def test_missing_backup_blocks(example):
    rec,a,b=add(example)
    example.journal.backup_path(rec,'a').unlink()
    with pytest.raises(VHError,match='Missing backup'): tx.undo(example,[rec])
    assert a.read_bytes()==b'changed' and b.exists()

def test_external_resource_protected(example):
    rec,a,b=add(example)
    b.write_bytes(b'official update')
    tx.undo(example,[rec])
    assert b.read_bytes()==b'official update'

def test_shared_file_preserved(example):
    rec,a,b=add(example)
    other=Record('cutin.clone',2,created=['b'],meta={'sha':{'b':tx.sha_of(b.read_bytes())}})
    example.journal.commit(other)
    tx.undo(example,[rec],[other])
    assert b.read_bytes()==b'created' and example.journal.load()==[other]

def test_resync_missing_does_not_register(example,monkeypatch):
    rec,a,b=add(example); b.unlink(); rec.cutin_mrks=[1]; example.journal.update([rec])
    p=example.game.abs('gate'); p.write_bytes(b'unchanged')
    calls=[]
    monkeypatch.setattr(tx,'CutinGate',lambda game:NS(path=p,add=lambda x:calls.append(x)))
    result=tx.resync(example)
    assert result['lost_files']==['b'] and calls==[]
    assert p.read_bytes()==b'unchanged'

def test_resync_old_group_hash(example,tmp_path):
    rec,a,b=add(example); b.unlink()
    example.game.localdata=tmp_path/'local'; old=example.game.localdata/'old'/'0000'/'b'; old.parent.mkdir(parents=True); old.write_bytes(b'wrong')
    assert tx.resync(example)['lost_files']==['b'] and not b.exists()
    old.write_bytes(b'created'); assert tx.resync(example)['moved']==['b'] and b.read_bytes()==b'created'


def spine_files():
    import io,json
    from PIL import Image
    im=Image.new('RGBA',(2,2),(200,100,50,128)); f=io.BytesIO(); im.save(f,format='PNG')
    files={'other.json':b'{}','folder/skeleton.json':json.dumps({'skeleton':{'spine':'4.2','x':0,'y':0,'width':2,'height':2},'animations':{'idle':{}}}).encode(), 'folder/test.atlas':b'a.png\npma: false\nregion\n\nb.png\npma: true\nregion2\n','folder/a.png':f.getvalue(),'folder/b.png':f.getvalue()}
    return {n:lambda data=data:data for n,data in files.items()}


def test_spine_mixed_pma_and_nested_archive():
    from vh_engine.ops.spine import Source
    source=Source.from_files(spine_files())
    assert source.anim=='idle'
    assert source.textures[0]['img'].getpixel((0,0))==(100,50,25,128)
    assert source.textures[1]['img'].getpixel((0,0))==(200,100,50,128)
    assert source.scale['x']>0


def test_spine_ambiguous_json():
    from vh_engine.spine.input import read_package
    files=spine_files(); files['duplicate.json']=files['folder/skeleton.json']
    with pytest.raises(VHError,match='exactly one Spine skeleton'):read_package(files)


def test_spine_path_escape():
    from vh_engine.spine.input import read_package
    files=spine_files();files['../bad.png']=files['folder/a.png']
    with pytest.raises(VHError,match='Unsafe path'):read_package(files)


def test_effect_new_registration_neutral():
    from vh_engine.ops.runfx import clean_entry
    schema={'mrk':123,'enable':0,'player':0,'effectNo':2,'blockInput':1,'finishSecond':-1.,'useCenterEffect':0,'effectPath':'old','centerEffectPath':'old','seLabel':'old','waitFinish':0,'cardMoveEffectTargetCardID':[42],'unknown':5}
    row=clean_entry(schema,777,'new','snd',2)
    assert row['mrk']==777 and row['blockInput']==0 and row['waitFinish']==1 and row['finishSecond']==2.8
    assert row['cardMoveEffectTargetCardID']==[] and row['unknown']==0 and schema['unknown']==5


def test_cutin_paths_and_ambiguous_scale():
    from vh_engine.ops import cutin as c
    p=c.prefab(12,c.SD); h=c.prefab(12,c.HD)
    low=c.base(12)+'/SD/0.5/P12'; high=c.base(12)+'/HighEnd_HD/1/P12'
    cat={p:[low,'/shared/P123'],h:[high]}
    class Catalog(dict):
        def deps(self,k): return self.get(k)
        def names(self): return self.keys()
    catalog=Catalog(cat)
    assert c.scale_dirs(catalog,12)=={c.SD:'0.5',c.HD:'1'}
    assert '/shared/P123' not in c.own_paths(catalog,12)
    catalog[p].append(c.base(12)+'/SD/0.9/P12')
    with pytest.raises(VHError,match='Ambiguous'): c.scale_dirs(catalog,12)


def test_unlink_stale_preserves_game_and_backups(example):
    from vh_engine.ops.autosync import unlink_stale
    import json
    example.game._active_root = lambda fresh=False: example.game.root
    rec,a,b = add(example)
    rec.created = []
    b.unlink()
    rec.meta = {'native_video':True, 'sha':{'a':tx.sha_of(a.read_bytes())}, 'recipe':{'source':'library/source.mp4'}}
    example.journal.update([rec])
    with pytest.raises(VHError, match='still matches'):
        unlink_stale(example,1)
    a.write_bytes(b'patch')
    example.dry_run=True
    assert unlink_stale(example,1) is None
    assert example.journal.load()==[rec]
    example.dry_run=False
    path=Path(unlink_stale(example,1))
    assert json.loads(path.read_text())['record']['id']==rec.id
    assert not example.journal.load()
    assert example.journal.backup_path(rec,'a').read_bytes()==b'original'
    assert a.read_bytes()==b'patch'


def test_unlink_stale_rejects_shared_resources(example):
    from vh_engine.ops.autosync import unlink_stale
    example.game._active_root = lambda fresh=False: example.game.root
    rec,a,b = add(example)
    rec.created=[]
    rec.meta={'native_video':True,'sha':{'a':tx.sha_of(a.read_bytes())}}
    example.journal.update([rec])
    a.write_bytes(b'patch')
    example.journal.commit(Record('cutin.clone',2,created=['a']))
    with pytest.raises(VHError,match='shares'):
        unlink_stale(example,1)
    assert len(example.journal.load())==2

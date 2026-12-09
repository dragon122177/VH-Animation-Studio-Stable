"""Simulated Unity bundles: test routing, journal, files and protection without game data."""
import json
from types import SimpleNamespace
from pathlib import Path
from zipfile import ZipFile
from unittest.mock import patch

import numpy as np
import pytest


from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal
from vh_engine.core.crc import get_crc
from vh_engine.ops import cutin as C
from vh_engine.ops.video import native as N, cutin_flip as V
from vh_engine.errors import VHError

CARD = 22222
class Game:
    def __init__(self, root):
        self.root = root
        self.root.mkdir()
    def path_for(self,h): return self.root / h[:2] / h
    def find(self,h):
        p=self.path_for(h)
        return p if p.is_file() else None
    def find_logical(self,lp): return self.find(get_crc(lp))
    def rel(self,p): return Path(p).relative_to(self.root).as_posix()
    def abs(self,rel): return self.root / rel
    def add(self,lp,data):
        p=self.path_for(get_crc(lp));p.parent.mkdir(exist_ok=True);p.write_bytes(data)
class Cat:
    def __init__(self,game, deps): self.game=game;self.table=deps
    def __contains__(self,k):return k in self.table
    def deps(self,k):return self.table.get(k)
    def names(self):return self.table.keys()
    def missing(self,k):return [x for x in self.table.get(k,[]) if not self.game.find_logical(x)]

@pytest.fixture
def env(tmp_path,monkeypatch):
    g=Game(tmp_path/'game'); ctx=Ctx(g, journal=Journal(tmp_path/'journal'), check_running=False)
    table={}; originals={}; tl=f'{C.base(CARD)}/P{CARD}Timeline'
    for q,scale in [(C.SD,'0.5'),(C.HD,'1')]:
        b=f'{C.base(CARD)}/{q}'; pf=C.prefab(CARD,q)
        names=[f'{b}/P{CARD}JS',f'{b}/{scale}/P{CARD}.atlas',f'{b}/{scale}/P{CARD}',tl]
        table[pf]=names;g.add(pf,b'prefab')
        for lp in names:
            originals[lp]=lp.encode();g.add(lp,originals[lp])
    cat=Cat(g,table)
    monkeypatch.setattr(N,'Catalog',lambda _:cat)
    monkeypatch.setattr(N,'CutinGate',lambda _:SimpleNamespace(mrks=lambda:{CARD}))
    from vh_engine.ops import mod_export
    monkeypatch.setattr(mod_export, '_registered', lambda _: {CARD})
    def txt(data,lp):
        if lp.endswith('JS'): return json.dumps({'skeleton':{'spine':'4.2.20'},'animations':{'animation':{}}})
        return f'P{CARD}.png\nsize:8,8\nframe\nbounds:0,0,8,8'
    monkeypatch.setattr(N,'_text',txt)
    monkeypatch.setattr(N,'_objects',lambda d,k:[SimpleNamespace(read=lambda:SimpleNamespace(m_Name=f'P{CARD}'))])
    track = SimpleNamespace(type=SimpleNamespace(name='MonoBehaviour'),
                            read_typetree=lambda: {'m_Name': 'Spine Animation State Track',
                                                   'm_Clips': [{'m_DisplayName': 'animation'}]})
    monkeypatch.setattr(N.UnityPy, 'load', lambda data: SimpleNamespace(objects=[track]))
    monkeypatch.setattr(V,'stretch_timeline',lambda d,s:d+b'timeline-new')
    monkeypatch.setattr(V,'replace_textasset',lambda d,s:d+b'text-new')
    monkeypatch.setattr(V,'replace_texture',lambda d,s,name:d+b'texture-new')
    monkeypatch.setattr(V,'make_frames',lambda *a,**k:[np.full((8,8,4),255,np.uint8) for _ in range(4)])
    monkeypatch.setattr(C,'clone',lambda *a,**k:pytest.fail('native mode must never clone'))
    return ctx,cat,originals

def test_native_build_export_remove(env,tmp_path):
    ctx,cat,originals=env
    rec=V.apply(ctx,CARD,'fake.mp4',n=4,cell=8,duration=8,donor=CARD,replace_existing=True)
    assert rec.meta['native_video'] and len(rec.modified)==7 and not rec.created and not rec.catalog and not rec.cutin_mrks
    assert all(ctx.game.find_logical(lp).read_bytes()!=data for lp,data in originals.items())
    assert len(ctx.journal.load())==1
    out=N.export_files(ctx,CARD,tmp_path)
    with ZipFile(out) as z:
        m=json.loads(z.read('manifest.json'));assert len(m['files'])==7
        assert 'native-video.json' not in z.namelist()
        assert len([x for x in z.namelist() if x.startswith('0000/')])==7
    C.remove(ctx,CARD)
    assert all(ctx.game.find_logical(lp).read_bytes()==data for lp,data in originals.items())
    assert not ctx.journal.load()

def test_dry_run(env):
    ctx,cat,originals=env;ctx.dry_run=True
    r=V.apply(ctx,CARD,'fake.mp4',n=4,cell=8,replace_existing=True)
    assert len(r.modified)==7 and not ctx.journal.load()
    assert all(ctx.game.find_logical(lp).read_bytes()==data for lp,data in originals.items())

def test_missing_file(env):
    ctx,cat,originals=env;ctx.game.find_logical(next(iter(originals))).unlink()
    with pytest.raises(VHError,match='missing dependency'):N.plan(ctx,CARD)

def test_foreign_reference(env):
    ctx,cat,originals=env;cat.table['other/card']=[next(iter(originals))]
    with pytest.raises(VHError,match='different resource'):N.plan(ctx,CARD)

def test_multi_page_rejected(env,monkeypatch):
    ctx,cat,originals=env
    monkeypatch.setattr(N,'_text',lambda data,lp: json.dumps({'skeleton':{'spine':'4.2'},'animations':{'animation':{}}}) if lp.endswith('JS') else f'P{CARD}.png\nsize:8,8\n\nP{CARD}_2.png\nsize:8,8')
    with pytest.raises(VHError,match='missing or unreferenced'):N.plan(ctx,CARD)

def test_repeat_rejected(env):
    ctx,cat,originals=env
    V.apply(ctx,CARD,'fake.mp4',n=4,cell=8,replace_existing=True)
    with pytest.raises(VHError,match='Remove it first'):N.plan(ctx,CARD)

def test_concurrent_change_rejected(env,monkeypatch):
    ctx,cat,originals=env
    lp=next(iter(originals));orig=V.make_frames
    def change(*a,**kw):
        ctx.game.find_logical(lp).write_bytes(b'external update');return orig(*a,**kw)
    monkeypatch.setattr(V,'make_frames',change)
    with pytest.raises(VHError,match='changed during processing'):V.apply(ctx,CARD,'fake.mp4',n=4,cell=8,replace_existing=True)
    assert not ctx.journal.load()
    assert all(ctx.game.find_logical(p).read_bytes()==d for p,d in originals.items() if p!=lp)

def test_rollback_on_write_failure(env,monkeypatch):
    ctx,cat,originals=env;write=ctx.write; count=0
    def flaky(p,d):
        nonlocal count
        count+=1
        if count==2:raise OSError('simulated write failure')
        return write(p,d)
    monkeypatch.setattr(ctx,'write',flaky)
    with pytest.raises(OSError,match='simulated'):V.apply(ctx,CARD,'fake.mp4',n=4,cell=8,replace_existing=True)
    assert not ctx.journal.load()
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())

@pytest.fixture
def multi(env,monkeypatch):
    ctx,cat,originals=env
    folder=f'{C.base(CARD)}/{C.HD}/1'
    atlas=f'{folder}/P{CARD}.atlas'
    pf=C.prefab(CARD,C.HD)
    old_text=N._text
    def txt(data,lp):
        if lp==atlas:
            return '\n\n'.join(f'P{CARD}{suffix}.png\nsize:8,8\nfilter:Linear,Linear' for suffix in ('','_2','_3'))
        return old_text(data,lp)
    monkeypatch.setattr(N,'_text',txt)
    by_data={}
    for i,suffix in enumerate(('','_2','_3')):
        name=f'P{CARD}{suffix}';lp=f'{folder}/{name}';mat=f'{folder}/P{CARD}_{name}'
        for k in (lp,mat):
            if k not in cat.table[pf]:
                cat.table[pf].append(k);ctx.game.add(k,k.encode())
        originals[lp]=lp.encode()
        by_data[(lp.encode(),'Texture2D')]=SimpleNamespace(path_id=10+i,read=lambda name=name:SimpleNamespace(m_Name=name))
        by_data[(mat.encode(),'Material')]=SimpleNamespace(path_id=20+i,read_typetree=lambda i=i:{'m_SavedProperties':{'m_TexEnvs':[['_MainTex',{'m_Texture':{'m_FileID':1,'m_PathID':10+i}}]]}})
    ap=f'{folder}/P{CARD}_Atlas';cat.table[pf].append(ap);ctx.game.add(ap,ap.encode())
    tt={'materials':[{'m_FileID':i+1,'m_PathID':20+i} for i in range(3)]}
    by_data[(ap.encode(),'MonoBehaviour')]=SimpleNamespace(read_typetree=lambda:tt)
    original_objects=N._objects
    monkeypatch.setattr(N,'_objects',lambda data,kind:[by_data[(data,kind)]] if (data,kind) in by_data else original_objects(data,kind))
    monkeypatch.setattr(V,'make_frames',lambda *a,**k:[np.full((8,12,4),i+30,np.uint8) for i in range(12)])
    captured={}
    def replace_text(data,text):
        captured[data.decode()]=text
        return text.encode()
    monkeypatch.setattr(V,'replace_textasset',replace_text)
    return ctx,cat,originals,captured,tt


def test_multi_pages_build_export_restore(multi,tmp_path):
    ctx,cat,originals,captured,tt=multi
    rec=V.apply(ctx,CARD,'fake.mp4',n=12,cell=8,duration=8,replace_existing=True)
    assert len(rec.modified)==9 and not rec.created and not rec.catalog and not rec.cutin_mrks
    for q in C.QUALITIES:
        b=f'{C.base(CARD)}/{q}';scale='1' if q==C.HD else '0.5'
        atlas=captured[f'{b}/{scale}/P{CARD}.atlas']
        assert len([x for x in atlas.splitlines() if x.endswith('.png')])==(3 if q==C.HD else 1)
        names=[x for x in atlas.splitlines() if x.startswith('frame_')]
        assert names==[f'frame_{i}' for i in range(12)]
        sk=json.loads(captured[f'{b}/P{CARD}JS'])
        assert list(sk['skins'][0]['attachments']['frame'])==names
    assert len(rec.meta['sheets'][C.HD])==3
    assert len(rec.meta['sheets'][C.SD])==1
    assert len(N.export_files(ctx,CARD,tmp_path).read_bytes())>0
    C.remove(ctx,CARD)
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())


def test_multi_page_wrong_material_order(multi):
    ctx,cat,originals,captured,tt=multi
    tt['materials'].reverse()
    with pytest.raises(VHError,match='mapping mismatch'):
        N.plan(ctx,CARD)
    assert not ctx.journal.load()


def test_multi_page_dry_run(multi):
    ctx,cat,originals,captured,tt=multi;ctx.dry_run=True
    rec=V.apply(ctx,CARD,'fake.mp4',n=12,cell=8,duration=8,replace_existing=True)
    assert len(rec.modified)==9 and not ctx.journal.load()
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())


def test_grid_wide_and_portrait():
    for fw,fh,n in [(1920,1080,80),(1400,2048,80),(2048,1400,80)]:
        cols=V._page_grid(n,fw,fh)
        assert cols*fw<=16384 and ((n+cols-1)//cols)*fh<=16384
    with pytest.raises(VHError,match='cannot fit'):
        V._page_grid(240,2048,2048)


def _source_build(env, tmp_path):
    ctx, cat, originals = env
    src = tmp_path / 'source.mp4'
    src.write_bytes(b'original video')
    ctx.game.group = 'v1'
    rec = V.apply(ctx, CARD, src, n=4, cell=8, duration=8, replace_existing=True, save_source=True)
    return ctx, originals, rec, src


def test_source_library_and_integrity(env,tmp_path):
    from vh_engine.ops.autosync import state
    ctx, originals, rec, src = _source_build(env,tmp_path)
    recipe = rec.meta['recipe']
    assert (ctx.journal.folder / recipe['source']).read_bytes() == src.read_bytes()
    assert recipe['settings']['duration'] == 8
    assert state(ctx,rec) == 'installed'
    path = ctx.game.abs(next(iter(rec.modified)))
    path.write_bytes(b'changed')
    assert state(ctx,rec) == 'partial conflict'
    with pytest.raises(VHError,match='restoration blocked'):
        C.remove(ctx,CARD)
    assert path.read_bytes() == b'changed'
    path.unlink()
    assert state(ctx,rec) == 'missing resources'


def test_rebuild_uses_new_originals(env,tmp_path):
    from vh_engine.ops.autosync import rebuild,state
    ctx, originals, old, src = _source_build(env,tmp_path)
    # Emulate fully replaced official resources with their original structural layout.
    for lp, data in originals.items():
        ctx.game.find_logical(lp).write_bytes(data)
    ctx.game.group = 'v2'
    src.unlink()
    assert state(ctx,old) == 'overwritten'
    new = rebuild(ctx,CARD)
    assert new.id != old.id
    assert ctx.journal.load() == [new]
    assert new.meta['group'] == 'v2'
    assert (ctx.journal.folder/'superseded'/(old.id+'.json')).is_file()
    assert (ctx.journal.backups/old.id).is_dir()
    assert state(ctx,new) == 'installed'
    C.remove(ctx,CARD)
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())


def test_rebuild_dry_run_and_source_corruption(env,tmp_path):
    from vh_engine.ops.autosync import rebuild,state
    ctx, originals, old, src = _source_build(env,tmp_path)
    for lp,data in originals.items():ctx.game.find_logical(lp).write_bytes(data)
    ctx.dry_run=True
    rebuild(ctx,CARD)
    assert ctx.journal.load()==[old] and state(ctx,old)=='overwritten'
    assert not (ctx.journal.folder/'superseded').exists()
    ctx.dry_run=False
    (ctx.journal.folder/old.meta['recipe']['source']).write_bytes(b'damaged')
    with pytest.raises(VHError,match='Saved source changed'):rebuild(ctx,CARD)
    assert ctx.journal.load()==[old]


def test_rebuild_blocks_partial_and_group_change(env,tmp_path):
    from vh_engine.ops.autosync import rebuild,state
    ctx, originals, old, src = _source_build(env,tmp_path)
    ctx.game.group='v2'
    assert state(ctx,old)=='group changed'
    with pytest.raises(VHError,match='restoration blocked'):C.remove(ctx,CARD)
    lp=next(iter(originals));ctx.game.find_logical(lp).write_bytes(originals[lp])
    with pytest.raises(VHError,match='complete|overwritten'):rebuild(ctx,CARD)
    assert ctx.journal.load()==[old]


def test_link_existing_source_and_backup_integrity(env,tmp_path):
    from vh_engine.ops.autosync import link_source,state
    ctx, _, originals=env
    rec=V.apply(ctx,CARD,'old.mp4',n=4,cell=8,replace_existing=True)
    src=tmp_path/'old.mp4';src.write_bytes(b'video')
    rec=link_source(ctx,CARD,src,dict(n=4,cell=8,duration=8))
    assert rec.meta['recipe'] and state(ctx,rec)=='installed'
    rel=next(iter(rec.modified));ctx.journal.backup_path(rec,rel).write_bytes(b'bad')
    with pytest.raises(VHError,match='backup integrity mismatch'):C.remove(ctx,CARD)
    assert state(ctx,rec)=='installed'


def test_rebuild_failure_retains_record(env,tmp_path,monkeypatch):
    from vh_engine.ops.autosync import rebuild,state
    ctx, originals, old, src = _source_build(env,tmp_path)
    for lp,data in originals.items():ctx.game.find_logical(lp).write_bytes(data)
    def fail(*a,**kw):raise OSError('simulated failure')
    monkeypatch.setattr(V,'replace_texture',fail)
    with pytest.raises(OSError,match='simulated'):rebuild(ctx,CARD)
    assert ctx.journal.load()==[old]
    assert state(ctx,old)=='overwritten'


def test_scan_status_and_cache(env,tmp_path,monkeypatch):
    from vh_engine.ops.autosync import scan
    from vh_engine.core import gate
    ctx, originals, rec, src = _source_build(env,tmp_path)
    monkeypatch.setattr(gate,'CutinGate',type('Gate',(),{'LOGICAL':'test_gate','__init__':lambda self,g:None,'mrks':lambda self:{CARD}}))
    result=scan(ctx, fresh=True)
    assert result['count']==1 and result['rows'][0]['status']=='installed'
    assert result['rows'][0]['source']=='Saved'
    assert (ctx.journal.folder/'vcvh-integrity.json').is_file()
    assert scan(ctx)['rows']==result['rows']


def test_numbered_spine_clip(monkeypatch):
    from copy import deepcopy
    from vh_engine.formats.timeline import animation_name, extend
    class Track:
        type = SimpleNamespace(name='MonoBehaviour')
        def __init__(self, name, clips):
            self.tree = {'m_Name': name, 'm_Clips': clips}
        def read_typetree(self):
            return deepcopy(self.tree)
        def save_typetree(self, tree):
            self.tree = tree
    def clip(name):
        return {'m_DisplayName': name, 'm_Start': 0.0, 'm_Duration': 1.6332999467849731}
    track = Track('Spine Animation State Track', [clip('animation5')])
    other = Track('Other', [clip('animation5')])
    fixture = SimpleNamespace(objects=[track, other], file=SimpleNamespace(save=lambda **kw: b'updated'))
    load = lambda _: fixture
    assert animation_name(b'original', load) == 'animation5'
    assert extend(b'original', 8.1, load, 'animation5') == b'updated'
    assert track.tree['m_Clips'][0]['m_Duration'] == 8.1
    assert other.tree['m_Clips'][0]['m_Duration'] == 1.6332999467849731
    assert extend(b'original', 2, load, 'animation5') == b'original'
    aliases = json.loads(V.gen_skeleton(100, 100, ['f0', 'f1'], 4, animation_name='animation5'))['animations']
    assert aliases['animation'] == aliases['animation5']
    track.tree['m_Clips'].append(clip('animation6'))
    with pytest.raises(VHError, match='Ambiguous'):
        animation_name(b'original', load)


def test_multi_page_exact_reuse_keeps_timing_and_zip(multi,tmp_path,monkeypatch):
    from zipfile import ZipFile
    ctx,cat,originals,captured,tt=multi
    frames=[np.full((8,12,4),30+i%4,np.uint8) for i in range(43)]
    monkeypatch.setattr(V,'make_frames',lambda *a,**k:list(frames))
    rec=V.apply(ctx,CARD,'fake.mp4',n=43,cell=8,duration=2.3,replace_existing=True)
    assert rec.meta['frames']==43 and rec.meta['atlas_frames']==4
    for q in C.QUALITIES:
        b=f'{C.base(CARD)}/{q}';scale='1' if q==C.HD else '0.5'
        atlas=captured[f'{b}/{scale}/P{CARD}.atlas']
        names=[x for x in atlas.splitlines() if x.startswith('frame_')]
        assert len(names)==4
        assert len([x for x in atlas.splitlines() if x.endswith('.png')])==(3 if q==C.HD else 1)
        sk=json.loads(captured[f'{b}/P{CARD}JS'])
        keys=sk['animations']['animation']['slots']['frame']['attachment']
        assert len(keys)==43 and keys[-1]['time']==2.3
        assert [k['name'] for k in keys]==[f'frame_{i%4}' for i in range(43)]
    with ZipFile(N.export_files(ctx,CARD,tmp_path)) as z:
        assert all(n.startswith('0000/') or n in ('Installation.txt','manifest.json') for n in z.namelist())
        assert z.testzip() is None


def test_independent_quality_hybrid_export(multi,tmp_path,monkeypatch):
    from vh_engine.imaging import region_reuse as R
    ctx,cat,originals,captured,tt=multi
    rng=np.random.default_rng(17)
    base=rng.integers(0,256,(384,512,4),dtype=np.uint8)
    base[...,3]=255
    frames=[]
    for i in range(12):
        f=base.copy()
        f[10:30,20:40,0]=i
        frames.append(f)
    monkeypatch.setattr(V,'make_frames',lambda *a,**k:list(frames))
    real=R.choose
    def choose(source,mapping,**kw):
        if kw['page_count']==1:
            return None
        kw['minimum_bytes']=0
        return real(source,mapping,**kw)
    monkeypatch.setattr(R,'choose',choose)
    monkeypatch.setattr(V,'replace_texture',lambda d,s,name,bc7=True:d+b'texture-new')
    rec=V.apply(ctx,CARD,'fake.mp4',n=12,cell=0,duration=2.3,replace_existing=True,lossless=True,sd_scale=1)
    assert rec.meta['quality_strategies']=={C.HD:'regional',C.SD:'traditional'}
    assert rec.meta['frames']==12
    for q in C.QUALITIES:
        b=f'{C.base(CARD)}/{q}';scale='1' if q==C.HD else '0.5'
        sk=json.loads(captured[f'{b}/P{CARD}JS'])
        tracks=sk['animations']['animation']['slots']
        assert all(len(s['attachment'])==12 and s['attachment'][-1]['time']==2.3 for s in tracks.values())
        assert len([x for x in captured[f'{b}/{scale}/P{CARD}.atlas'].splitlines() if x.endswith('.png')])==(3 if q==C.HD else 1)
    with ZipFile(N.export_files(ctx,CARD,tmp_path)) as z:
        assert z.testzip() is None
        assert len([n for n in z.namelist() if n.startswith('0000/')])==9
    C.remove(ctx,CARD)
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())


def test_quality_planning_failure_before_write(multi,monkeypatch):
    from vh_engine.imaging import region_reuse as R
    ctx,cat,originals,captured,tt=multi
    old=V._standard_layout
    calls=[]
    def layout(n,w,h,pages,lossless):
        if len(pages)==1:
            raise VHError('simulated SD capacity')
        return old(n,w,h,pages,lossless)
    def choose(source,mapping,**kw):
        calls.append(kw)
        return None
    monkeypatch.setattr(V,'_standard_layout',layout)
    monkeypatch.setattr(R,'choose',choose)
    with pytest.raises(VHError,match=r'SD \(RGBA32\): simulated SD capacity'):
        V.apply(ctx,CARD,'fake.mp4',n=12,cell=8,replace_existing=True,lossless=True)
    assert calls[0]['min_saving']==R.MIN_SAVING
    assert calls[1]['min_saving']==0.0
    assert not ctx.journal.load() and not captured
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())


def test_independent_formats_mixed_native_export(multi,tmp_path,monkeypatch):
    from vh_engine.imaging import region_reuse as R
    ctx,cat,originals,captured,tt=multi
    frames=[]
    rng=np.random.default_rng(19)
    base=rng.integers(0,256,(384,512,4),dtype=np.uint8)
    base[...,3]=255
    for i in range(12):
        f=base.copy()
        f[10:30,20:40,0]=i
        frames.append(f)
    monkeypatch.setattr(V,'make_frames',lambda *a,**k:list(frames))
    real=R.choose
    def choose(source,mapping,**kw):
        assert kw['page_count']==3
        kw['minimum_bytes']=0
        return real(source,mapping,**kw)
    monkeypatch.setattr(R,'choose',choose)
    calls=[]
    def encode(d,s,name,bc7=True,strict_format=False):
        calls.append((d.decode(),bc7,strict_format,s.size))
        return d+b'texture-new'
    monkeypatch.setattr(V,'replace_texture',encode)
    rec=V.apply(ctx,CARD,'fake.mp4',n=12,cell=0,duration=2.3,replace_existing=True,lossless=True,sd_lossless=False,sd_scale=1)
    assert rec.meta['quality_formats']=={C.HD:'RGBA32',C.SD:'BC7'}
    assert rec.meta['quality_strategies']=={C.HD:'regional',C.SD:'traditional'}
    assert len(calls)==4 and all(strict and bc7==(f'/{C.SD}/' in path) for path,bc7,strict,_ in calls)
    assert all(w%4==h%4==0 for path,bc7,strict,(w,h) in calls if bc7)
    assert rec.meta['frames']==12
    with ZipFile(N.export_files(ctx,CARD,tmp_path)) as z:
        assert z.testzip() is None
        assert len([n for n in z.namelist() if n.startswith('0000/')])==9
    C.remove(ctx,CARD)
    assert all(ctx.game.find_logical(lp).read_bytes()==d for lp,d in originals.items())


def test_build_default_does_not_copy_source(env,tmp_path):
    ctx, _, originals = env
    src = tmp_path/"unsaved.mp4"
    src.write_bytes(b"source")
    rec = V.apply(ctx,CARD,src,n=4,cell=8,replace_existing=True)
    assert rec.meta.get("recipe") is None
    assert not (ctx.journal.folder/"library").exists()
    assert all(ctx.journal.backup_path(rec,rel).is_file() for rel in rec.modified)

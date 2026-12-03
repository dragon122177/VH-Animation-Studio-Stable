from copy import deepcopy
from types import SimpleNamespace as NS
from pathlib import Path
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.effects.builder import build
from vh_engine.spine.install import prepare, rebuild, Installation
from vh_engine.studio.job_runtime import perform, callable_reference, supervise
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Record, Journal

class Obj:
    def __init__(self, pid, kind, tree=None):
        self.path_id=pid; self.type=NS(name=kind); self.tree=tree or {}; self.saved=0
    def read_typetree(self): return deepcopy(self.tree)
    def save_typetree(self, tree): self.tree=deepcopy(tree); self.saved+=1
    def read(self): return self

def ptr(pid, external=0): return {'m_PathID':pid,'m_FileID':external}
def scene():
    return [Obj(1,'AssetBundle',{'m_Container':[['old.prefab',{'asset':ptr(2)}],['other.asset',{'asset':ptr(3)}]]}),
            Obj(2,'GameObject',{'m_IsActive':False}), Obj(3,'Texture2D'),
            Obj(4,'ParticleSystem',{'m_GameObject':ptr(2),'InitialModule':{'startLifetime':{},'startSize':{},'startSpeed':{}},'EmissionModule':{'rateOverTime':{}},'UVModule':{'enabled':True}}),
            Obj(5,'ParticleSystemRenderer',{'m_GameObject':ptr(2),'m_Materials':[ptr(6)]}),
            Obj(6,'Material',{'m_SavedProperties':{'m_TexEnvs':[['_BaseMap',{'m_Texture':ptr(3)}]]}}),
            Obj(7,'Transform',{'m_GameObject':ptr(2),'m_Father':ptr(0)}),
            Obj(8,'PlayableDirector',{'m_PlayableAsset':ptr(9)}),
            Obj(9,'MonoBehaviour',{'m_Tracks':[ptr(10)]}),
            Obj(10,'MonoBehaviour',{'m_Clips':[{'m_Start':1,'m_Duration':1}]}),
            Obj(11,'MonoBehaviour',{'m_Clips':[{'m_Start':1,'m_Duration':1}]})]

def effect(objects, writer=lambda *a:None, **kw):
    defaults=dict(cols=2,rows=2,count=3,seconds=4,effect_id=90001,cap=1.,aspect=1.,size=400.)
    defaults.update(kw)
    return build(b'original',Image.new('RGBA',(8,8)),**defaults,loader=lambda _:NS(objects=objects,file=NS(save=lambda **k:b'output')),writer=writer,logical='effect/path',resource_name='ab/abc')

def test_effect_targets_reachable_track_and_preserves_other_container_entries():
    objects=scene(); writes=[]
    assert effect(objects,lambda o,i:writes.append(o.path_id))==b'output'
    assert writes==[3] and objects[9].tree['m_Clips'][0]['m_Duration']==4.5
    assert objects[10].saved==0 and objects[0].tree['m_Container'][1][0]=='other.asset'
    assert objects[3].tree['InitialModule']['maxNumParticles']==1

@pytest.mark.parametrize('mode',['external','ambiguous','bad_grid','cycle'])
def test_effect_fails_before_mutation(mode):
    objects=scene(); kw={}
    if mode=='external': objects[7].tree['m_PlayableAsset']=ptr(9,1)
    elif mode=='ambiguous': objects.append(Obj(12,'ParticleSystemRenderer',deepcopy(objects[4].tree)))
    elif mode=='bad_grid': kw['count']=5
    else: objects[6].tree['m_Father']=ptr(7)
    with pytest.raises(VHError): effect(objects,lambda *_:pytest.fail('texture written before validation'),**kw)
    assert not any(o.saved for o in objects)

def test_spine_prepares_all_bytes_before_install(tmp_path):
    names={'root1':tmp_path/'r1','root2':tmp_path/'r2'}
    for p in names.values(): p.write_bytes(b'donor')
    watched=[]
    c=NS(own_paths=lambda *_:list(names),QUALITIES=(1,2),prefab=lambda m,q:f'root{q}' if m==1 else f'target{q}')
    result=prepare(NS(find_logical=names.get),NS(deps=lambda _:[]),1,2,object(),watched.append,cutin=c,
                   rename=lambda data,*a,**k:data,rename_path=lambda n,*a:n+'new',encode=lambda data,*a:data+b'new',
                   material=lambda _:None,crc=lambda n:n,progress=lambda *a:None)
    assert set(result.outputs)=={'root1new','root2new'} and len(watched)==2
    names['root2'].unlink()
    with pytest.raises(VHError,match='Missing Spine template'):prepare(NS(find_logical=lambda n:names[n] if names[n].exists() else None),NS(deps=lambda _:[]),1,2,object(),watched.append,cutin=c,rename=None,rename_path=None,encode=None,material=None,crc=None,progress=None)

def fixture(tmp_path):
    from vh_engine.ops.tx import sha_of
    root=tmp_path/'game';root.mkdir();p=root/'resource';p.write_bytes(b'installed')
    game=NS(root=root,rel=lambda p:p.relative_to(root).as_posix(),path_for=lambda _:p)
    ctx=Ctx(game,journal=Journal(tmp_path/'history'),check_running=False)
    rec=Record('cutin.spine',123,modified={'resource':'original'},catalog={'target':{'new':['dep'],'prev':None}},meta={'sha':{'resource':sha_of(b'installed')}})
    ctx.journal.commit(rec);backup=ctx.journal.backup_path(rec,'resource');backup.parent.mkdir(parents=True);backup.write_bytes(b'original')
    return ctx,rec,p,backup

def test_spine_rebuild_preserves_record_and_backup(tmp_path):
    from vh_engine.ops.tx import Plan, sha_of
    ctx,rec,p,backup=fixture(tmp_path)
    new=rebuild(ctx,Plan(ctx),Installation({'key':b'next'},{'target':['dep']}),rec,NS(deps=lambda _:['dep']),'new.zip',sha_of)
    assert p.read_bytes()==b'next' and backup.read_bytes()==b'original' and new.id==rec.id
    assert ctx.journal.load()==[new] and new.meta['sha']['resource']==sha_of(b'next')

def test_spine_rebuild_rolls_back_on_history_error(tmp_path,monkeypatch):
    from vh_engine.ops.tx import Plan, sha_of
    ctx,rec,p,backup=fixture(tmp_path)
    def fail(_): raise OSError('history write failed')
    monkeypatch.setattr(ctx.journal,'_save',fail)
    with pytest.raises(OSError):rebuild(ctx,Plan(ctx),Installation({'key':b'next'},{'target':['dep']}),rec,NS(deps=lambda _:['dep']),'new.zip',sha_of)
    assert p.read_bytes()==b'installed' and backup.read_bytes()==b'original' and ctx.journal.load()==[rec]

def test_spine_rebuild_rejects_external_change(tmp_path):
    from vh_engine.ops.tx import Plan, sha_of
    ctx,rec,p,backup=fixture(tmp_path);p.write_bytes(b'game update')
    with pytest.raises(VHError,match='outside VH'):rebuild(ctx,Plan(ctx),Installation({'key':b'next'},{'target':['dep']}),rec,NS(deps=lambda _:['dep']),'new.zip',sha_of)
    assert p.read_bytes()==b'game update' and ctx.journal.load()==[rec]

def worker_example(ctx, value):
    from vh_engine.progress import tick
    tick('example',1,1)
    return value*2

def worker_bad_result(ctx): return lambda:None

def test_job_runtime():
    assert callable_reference(worker_example) and not callable_reference(lambda:None)
    assert perform(int,('2',),{})==('done',2)
    assert perform(int,('bad',),{})[0]=='fail'

def test_real_spawn_transport(tmp_path):
    root=tmp_path/'LocalData'/'0000'/'0000'/'ab';root.mkdir(parents=True);(root/'abcd1234').write_bytes(b'x')
    events=[];spec=(str(tmp_path),True,str(tmp_path/'history'),False)
    assert supervise(worker_example,spec,(7,),{},lambda *args:events.append(args))==('done',14)
    assert ('prog','example',1,1) in events
    status,message=supervise(worker_bad_result,spec,(),{},lambda *args:None)
    assert status=='fail' and 'serialized' in message

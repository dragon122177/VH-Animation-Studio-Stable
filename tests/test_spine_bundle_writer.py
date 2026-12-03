import json
from copy import deepcopy
from types import SimpleNamespace as NS
import pytest
from vh_engine.errors import VHError
from vh_engine.spine.writer import rewrite, material_template
from vh_engine.formats.timeline import extend

class Obj:
    def __init__(self, pid, kind, tree=None, text=None, name=None):
        self.path_id=pid; self.type=NS(name=kind); self.tree=tree or {}; self.saved=0
        self.value=NS(m_Script=text, m_Name=name, save=self.touch)
    def touch(self): self.saved += 1
    def read(self): return self.value
    def read_typetree(self): return deepcopy(self.tree)
    def save_typetree(self, tree): self.tree=deepcopy(tree); self.touch()

def env(*objs):
    return lambda _: NS(objects=objs, file=NS(save=lambda **kw: b'edited'))

def source():
    return NS(skel=b'{"skeleton":{"spine":"4.2"},"animations":{"idle":{}}}', anim='idle', atlas='old.png\nsize: 2,2\nregion\n', pages=['old'], textures=[], loop=False, scale={'x':2,'y':2,'z':1}, pos=None)

def test_writer_ignores_unrelated_json():
    a=Obj(1,'TextAsset',text='{"other":5}'); b=Obj(2,'TextAsset',text=source().skel.decode()); c=Obj(3,'TextAsset',text='old.png\nsize: 2,2\nregion\n')
    assert rewrite(b'original',123,source(),None,env(a,b,c),None)==b'edited'
    assert a.saved==0 and json.loads(a.value.m_Script)=={'other':5}
    assert list(json.loads(b.value.m_Script)['animations'])==['animation']
    assert c.value.m_Script.startswith('P123.png')

def test_writer_targets_all_local_actors_only():
    a=Obj(1,'MonoBehaviour',{'skeletonDataAsset':{},'_animationName':'idle','loop':True,'m_GameObject':{'m_FileID':0,'m_PathID':9}})
    b=Obj(2,'Transform',{'m_GameObject':{'m_FileID':0,'m_PathID':9}})
    c=Obj(3,'Transform',{'m_GameObject':{'m_FileID':1,'m_PathID':9}})
    rewrite(b'x',123,source(),None,env(a,b,c),None)
    assert a.tree['_animationName']=='animation' and not a.tree['loop']
    assert b.tree['m_LocalScale']['x']==2 and c.saved==0

def test_writer_rejects_bad_texture_before_edit():
    s=source();s.textures=[{'raw':b'', 'w':1,'h':1,'fmt':4}]
    a=Obj(1,'TextAsset',text=s.skel.decode()); b=Obj(2,'Texture2D',name='P123')
    with pytest.raises(VHError,match='Invalid raw'):rewrite(b'x',123,s,None,env(a,b),None)
    assert a.saved==0

def test_writer_no_changes():
    assert rewrite(b'x',123,source(),None,env(Obj(1,'GameObject')),None)==b'x'

def test_material_uses_shader_pointer_not_last_object():
    shader=Obj(1,'Shader',{'m_ParsedForm':{'m_Name':'Spine/Skeleton'}})
    good=Obj(2,'Material',{'m_Name':'good','m_Shader':{'m_FileID':0,'m_PathID':1}})
    other=Obj(3,'Material',{'m_Name':'other','m_Shader':{'m_FileID':1,'m_PathID':1}})
    assert material_template(env(shader,good,other)(None),'Spine/Skeleton')[0]['m_Name']=='good'

def test_timeline_preflight_is_read_only():
    o=Obj(1,'MonoBehaviour',{'m_FixedDuration':2.,'m_Clips':[{'m_DisplayName':'animation','m_Start':1.,'m_Duration':1.}]})
    assert extend(b'x',0,env(o))==b'x' and o.saved==0
    assert extend(b'x',5,env(o))==b'edited' and o.tree['m_Clips'][0]['m_Duration']==4.
    assert o.tree['m_FixedDuration']==5

@pytest.mark.parametrize('value',[-1,float('nan'),float('inf')])
def test_invalid_timeline(value):
    with pytest.raises(VHError,match='Invalid timeline duration'):extend(b'x',value,lambda _:pytest.fail('loader invoked'))

def framing_fixture(tmp_path):
    from vh_engine.core.context import Ctx
    from vh_engine.core.journal import Journal, Record
    from vh_engine.ops.tx import sha_of
    root=tmp_path/'game';root.mkdir();path=root/'effect';path.write_bytes(b'original')
    ctx=Ctx(NS(root=root,rel=lambda p:p.relative_to(root).as_posix()), journal=Journal(tmp_path/'history'),check_running=False)
    r=Record('runfx.video',1,meta={'grid':[4,5],'sha':{'effect':sha_of(b'original')}});ctx.journal.commit(r)
    a=Obj(1,'ParticleSystem',{'m_GameObject':{'m_PathID':7},'UVModule':{'enabled':True,'tilesX':4,'tilesY':5}})
    b=Obj(2,'ParticleSystemRenderer',{'m_GameObject':{'m_PathID':7},'m_MaxParticleSize':1.0})
    return ctx,r,path,a,b

def test_framing_updates_history_and_resource(tmp_path):
    from vh_engine.effects.framing import resize
    from vh_engine.ops.tx import sha_of
    ctx,r,path,a,b=framing_fixture(tmp_path)
    resize(ctx,r,path,0.8,env(a,b))
    assert b.tree['m_MaxParticleSize']==0.8
    assert path.read_bytes()==b'edited'
    assert ctx.journal.load()[0].meta['sha']['effect']==sha_of(b'edited')

def test_framing_rolls_back_when_history_write_fails(tmp_path,monkeypatch):
    from vh_engine.effects.framing import resize
    ctx,r,path,a,b=framing_fixture(tmp_path)
    def fail(_): raise OSError('history failure')
    monkeypatch.setattr(ctx.journal,'update',fail)
    with pytest.raises(OSError): resize(ctx,r,path,0.8,env(a,b))
    assert path.read_bytes()==b'original' and ctx.journal.load()==[r]

def test_framing_rejects_ambiguous_renderers(tmp_path):
    from vh_engine.effects.framing import resize
    ctx,r,path,a,b=framing_fixture(tmp_path)
    c=Obj(3,'ParticleSystemRenderer',{'m_GameObject':{'m_PathID':7}})
    with pytest.raises(VHError,match='uniquely'):resize(ctx,r,path,0.8,env(a,b,c))
    assert path.read_bytes()==b'original' and ctx.journal.load()==[r]

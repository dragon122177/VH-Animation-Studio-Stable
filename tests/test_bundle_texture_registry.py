from types import SimpleNamespace as NS
from copy import deepcopy
from PIL import Image
import pytest
from vh_engine.formats.bundle import Container, rename_reference, rename_tree, write_texture
from vh_engine.history.registry import Registry, conform
from vh_engine.core import gate

class Object:
    def __init__(self, kind, value=None, tree=None):
        self.type = NS(name=kind)
        self.value, self.tree = value, tree
    def read(self): return self.value
    def read_typetree(self): return deepcopy(self.tree)
    def save_typetree(self, value): self.tree = deepcopy(value)

class Texture:
    def __init__(self, name, fail=None):
        self.m_Name = name
        self.m_Width, self.m_Height = 4, 6
        self.m_TextureSettings = NS(m_FilterMode=0, m_WrapU=0)
        self.fail, self.calls, self.saved = fail, [], 0
    def set_image(self, image, target_format, mipmap_count):
        self.calls.append((image.size, target_format, mipmap_count))
        if self.fail is not None:
            error, self.fail = self.fail, None
            raise error
    def save(self): self.saved += 1

FORMATS = NS(BC7=25, RGBA32=4)

def container(*objects):
    return Container(b'input', lambda _: NS(objects=objects, file=NS(save=lambda packer: b'encoded' if packer=='lz4' else b'')))

def test_reference_boundaries():
    assert rename_reference('p12/P123/P12.png',12,88)=='p88/P123/P88.png'
    assert rename_tree({'key':['P12',5,('p12',)]},12,88)=={'key':['P88',5,('p88',)]}

def test_texture_named_and_keep_size():
    a,b=Texture('a'),Texture('b')
    c=container(Object('Texture2D',a),Object('Texture2D',b))
    c.replace_images(Image.new('RGBA',(8,9)),lambda v,i:write_texture(v,i,FORMATS),'a',True)
    assert a.calls==[((4,6),25,1)] and a.saved==1 and not b.calls
    assert a.m_TextureSettings.m_FilterMode==1 and a.m_TextureSettings.m_WrapU==1
    assert c.encode()==b'encoded'

def test_missing_and_duplicate_texture():
    a,b=Texture('same'),Texture('same')
    c=container(Object('Texture2D',a),Object('Texture2D',b))
    for name in ('missing','same'):
        with pytest.raises(ValueError): c.replace_images(Image.new('RGBA',(2,2)),lambda *a:pytest.fail('unexpected write'),name)

def test_texture_fallback():
    a=Texture('a',ValueError('compression'))
    write_texture(a,Image.new('RGBA',(2,2)),FORMATS)
    assert [x[1] for x in a.calls]==[25,4] and a.saved==1

def test_texture_oom_no_fallback():
    a=Texture('a',MemoryError())
    with pytest.raises(MemoryError): write_texture(a,Image.new('RGBA',(2,2)),FORMATS)
    assert len(a.calls)==1 and a.saved==0

def test_text_and_reference_preservation():
    t=Texture('P12'); t.m_Script=b'P12.png'
    a=Object('AssetBundle',tree={'m_Name':'old','m_Container':[['p12',{'m_PathID':42}]]})
    m=Object('MonoBehaviour',tree={'path':'P12','ptr':{'m_PathID':42}})
    c=container(a,m,Object('TextAsset',t))
    c.rename(12,88,'ab/abcd',True)
    assert a.tree['m_Container']==[['p88',{'m_PathID':42}]]
    assert m.tree=={'path':'P88','ptr':{'m_PathID':42}}
    assert t.m_Script=='P88.png'
    c.replace_text('new')
    assert t.m_Script=='new'
    with pytest.raises(ValueError): container().replace_text('new')

def test_invalid_codec_response():
    c=Container(b'',lambda _:NS(objects=[],file=NS(save=lambda **k:b'')))
    with pytest.raises(ValueError): c.encode()

def test_registry_defaults_and_mutation():
    records=[{'id':1,'flag':True,'values':[9],'details':{'n':7}}]
    r=Registry(records,('id',))
    assert not r.add_unique({'id':1})
    r.append_conforming([{'id':2,'extra':4}])
    assert records[1]=={'id':2,'flag':False,'values':[],'details':{'n':0}}
    assert r.remove(lambda row:row['id']==2)==[{'id':2,'flag':False,'values':[],'details':{'n':0}}]
    assert len(records)==1

def test_gate_roundtrip_simulated(tmp_path, monkeypatch):
    p=tmp_path/'bundle';p.write_bytes(b'original')
    obj=Object('MonoBehaviour',tree={'monsterCutinTable':[{'mrk':7}],'other':42})
    monkeypatch.setattr(gate.UnityPy,'load',lambda _:NS(objects=[obj],file=NS(save=lambda **k:b'edited')))
    game=NS(find_logical=lambda _:p,rel=lambda x:x.name)
    g=gate.CutinGate(game)
    assert g.mrks()=={7} and g.add(8) and not g.add(8) and g.remove(7)
    g.save(NS(write=lambda path,data:path.write_bytes(data)))
    assert p.read_bytes()==b'edited' and obj.tree=={'monsterCutinTable':[{'mrk':8}],'other':42}

def test_gate_rejects_ambiguous(tmp_path, monkeypatch):
    p=tmp_path/'bundle';p.write_bytes(b'original')
    objects=[Object('MonoBehaviour',tree={'monsterCutinTable':[]}) for _ in range(2)]
    monkeypatch.setattr(gate.UnityPy,'load',lambda _:NS(objects=objects))
    with pytest.raises(Exception,match='exactly one'): gate.CutinGate(NS(find_logical=lambda _:p))
    assert p.read_bytes()==b'original'


def test_explicit_texture_does_not_fallback():
    a=Texture('a',ValueError('compression failed'))
    with pytest.raises(ValueError,match='compression failed'):
        write_texture(a,Image.new('RGBA',(4,4)),FORMATS,strict_format=True)
    assert [x[1] for x in a.calls]==[25] and a.saved==0


def test_explicit_texture_checks_actual_format():
    a=Texture('a')
    a.m_TextureFormat=FORMATS.RGBA32
    with pytest.raises(ValueError,match='selected format'):
        write_texture(a,Image.new('RGBA',(4,4)),FORMATS,strict_format=True)
    assert a.saved==0
    a.m_TextureFormat=FORMATS.BC7
    write_texture(a,Image.new('RGBA',(4,4)),FORMATS,strict_format=True)
    assert a.saved==1

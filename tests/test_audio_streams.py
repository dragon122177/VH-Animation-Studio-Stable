from types import SimpleNamespace as NS
from copy import deepcopy
import pytest
from vh_engine.errors import VHError
from vh_engine.ops import sound
from vh_engine.ops.video import audio

class Clip:
    type = NS(name='AudioClip')
    def __init__(self, name, source):
        self.tree = {'m_Name': name, 'm_Resource': {'m_Source': source, 'm_Offset': 100, 'm_Size': 500}}
    def read_typetree(self): return deepcopy(self.tree)
    def save_typetree(self, tree): self.tree = tree

class Bundle:
    def __init__(self):
        self.files = {name: NS(flags=5, data=b'original') for name in ('x.resource', 'y.resource')}
    def save(self, packer):
        assert packer == 'lz4'
        return b'encoded'

def test_select_one_clip():
    first, second = Clip('SE_ONE','archive:/x.resource'), Clip('SE_TWO','y.resource')
    bundle = Bundle(); previous = deepcopy(second.tree); old = bundle.files['y.resource']
    assert sound.replace_stream(NS(objects=[first,second], file=bundle),'SE_ONE',b'\0'*40,2,44100,lambda data:NS(data=data)) == b'encoded'
    assert second.tree == previous and bundle.files['y.resource'] is old
    assert bundle.files['x.resource'].data.startswith(b'FSB5') and first.tree['m_Resource']['m_Offset'] == 0

def test_refuse_shared_audio_stream():
    bundle=Bundle(); first,second=Clip('SE_ONE','x.resource'),Clip('SE_TWO','x.resource')
    old=bundle.files['x.resource']
    with pytest.raises(VHError,match='shared'):
        sound.replace_stream(NS(objects=[first,second],file=bundle),'SE_ONE',b'\0'*40,2,44100,lambda data:NS(data=data))
    assert bundle.files['x.resource'] is old

@pytest.mark.parametrize('label',['../escape','a/b',''])
def test_sound_label_path(label):
    with pytest.raises(VHError): sound.clip_path(label)

@pytest.mark.parametrize('ratio',[.125,.75,1,2,16])
def test_tempo_chain(ratio):
    from math import prod
    factors=[float(x.split('=')[1]) for x in audio._atempo(ratio)]
    assert all(.5<=f<=2 for f in factors)
    assert prod(factors)==pytest.approx(ratio)


def test_bad_label_is_not_listed():
    assert sound.on_disk(NS(), '../bad') is False

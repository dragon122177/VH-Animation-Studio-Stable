from pathlib import Path
from types import SimpleNamespace as NS
import pytest
from PIL import Image
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal, Record
from vh_engine.ops import sound, tx
from vh_engine.errors import VHError
from vh_engine.imaging.raster import composite_preview

@pytest.fixture
def audio_case(tmp_path, monkeypatch):
    root = tmp_path/'game'; root.mkdir()
    source = root/'clip'; source.write_bytes(b'original')
    game = NS(root=root, find_logical=lambda _:source, rel=lambda p:Path(p).relative_to(root).as_posix(), abs=lambda rel:root/rel)
    ctx = Ctx(game, journal=Journal(tmp_path/'history'), check_running=False)
    monkeypatch.setattr(sound, 'read_wav', lambda p:(str(p).encode()*4, 1, 48000))
    monkeypatch.setattr(sound.UnityPy, 'load', lambda b:b)
    monkeypatch.setattr(sound, 'replace_stream', lambda env,label,pcm,channels,rate:b'encoded:'+pcm)
    return ctx, source

def test_first_and_second_replace_preserve_original(audio_case):
    ctx, source = audio_case
    one = sound.replace(ctx,'SE_A','one')
    backup=ctx.journal.backup_path(one,'clip')
    assert backup.read_bytes()==b'original'
    two = sound.replace(ctx,'SE_A','two')
    assert one.id==two.id and ctx.journal.load()==[two]
    assert source.read_bytes()==b'encoded:'+b'two'*4
    assert backup.read_bytes()==b'original'
    sound.restore(ctx,'SE_A')
    assert source.read_bytes()==b'original' and ctx.journal.load()==[]

def test_failed_history_keeps_prior_sound(audio_case, monkeypatch):
    ctx, source=audio_case
    rec=sound.replace(ctx,'SE_A','one'); previous=source.read_bytes()
    def fail(_): raise OSError('history')
    monkeypatch.setattr(ctx.journal,'_save',fail)
    with pytest.raises(OSError): sound.replace(ctx,'SE_A','two')
    assert source.read_bytes()==previous and ctx.journal.load()==[rec]

def test_failed_initial_write_rolls_back_backup(audio_case, monkeypatch):
    ctx,source=audio_case
    real=ctx.write
    def fail(p,b):
        real(p,b)
        if p==source: raise OSError('resource')
    monkeypatch.setattr(ctx,'write',fail)
    with pytest.raises(OSError): sound.replace(ctx,'SE_A','one')
    assert source.read_bytes()==b'original' and ctx.journal.load()==[]
    assert not list(ctx.journal.backups.rglob('*.bak'))

def test_external_audio_change_protected(audio_case):
    ctx, source=audio_case
    rec=sound.replace(ctx,'SE_A','one'); source.write_bytes(b'game update')
    with pytest.raises(VHError,match='changed'): sound.replace(ctx,'SE_A','two')
    assert source.read_bytes()==b'game update' and ctx.journal.load()==[rec]

def test_original_backup_tampering_protected(audio_case):
    ctx,source=audio_case
    rec=sound.replace(ctx,'SE_A','one'); before=source.read_bytes()
    ctx.journal.backup_path(rec,'clip').write_bytes(b'bad backup')
    with pytest.raises(VHError,match='backup changed'): sound.replace(ctx,'SE_A','two')
    assert source.read_bytes()==before and ctx.journal.load()==[rec]

def test_audio_assignment_rollback(audio_case,monkeypatch):
    from vh_engine.core import gate as gate_module
    ctx,source=audio_case
    p=ctx.game.root/'gate';p.write_bytes(b'old gate')
    row=dict(mrk=7,effectNo=-1,seLabel='SE_OLD')
    effect=Record('runfx.video',7,runfx_added=[dict(row)])
    ctx.journal.commit(effect)
    class Gate:
        path=p
        def __init__(self, game): self.entries=[dict(row)]
        def for_card(self, card): return self.entries
        def save(self,ctx):
            ctx.write(self.path,b'new gate');raise OSError('gate write')
    monkeypatch.setattr(gate_module,'RunFxGate',Gate)
    with pytest.raises(OSError): sound.replace(ctx,'SE_A','one',card=7,assign_effect=True)
    assert source.read_bytes()==b'original' and p.read_bytes()==b'old gate'
    assert ctx.journal.load()==[effect]

def test_dry_run(audio_case):
    ctx,source=audio_case;ctx.dry_run=True
    sound.replace(ctx,'SE_A','one')
    assert source.read_bytes()==b'original' and not ctx.journal.load()
    assert not ctx.journal.backups.exists()

@pytest.mark.parametrize('pma,pixel,expected',[(False,(200,100,50,128),(120,70,45)),(True,(100,50,25,128),(119,69,44)),(False,(255,0,0,0),(40,40,40)),(False,(7,9,11,255),(7,9,11))])
def test_preview_math(pma,pixel,expected):
    assert composite_preview(Image.new('RGBA',(1,1),pixel),pma).getpixel((0,0))==expected

import math
import wave
from pathlib import Path
import pytest
from vh_engine.history.maintenance import write_rollback, wav_info, select_animation
from vh_engine.ops import spine, runfx, sound
from vh_engine.ops.video import audio
from vh_engine.errors import VHError


def test_transaction_failure(tmp_path):
    a,b=tmp_path/'a',tmp_path/'b'; a.write_bytes(b'old')
    with pytest.raises(RuntimeError, match='failure'):
        with write_rollback([a,b],tmp_path/'recovery'):
            a.write_bytes(b'new'); b.write_bytes(b'new'); raise RuntimeError('failure')
    assert a.read_bytes()==b'old' and not b.exists()
    assert not list((tmp_path/'recovery').iterdir())


def test_transaction_success(tmp_path):
    a=tmp_path/'a'; a.write_bytes(b'old')
    with write_rollback([a,a],tmp_path/'recovery'):
        a.write_bytes(b'new')
    assert a.read_bytes()==b'new'

@pytest.mark.parametrize('v',[0,-1,float('inf'),float('nan'),True])
def test_effect_duration(v):
    with pytest.raises(VHError): runfx.clean_entry({},1,'','',v)


def test_animation_selection():
    assert select_animation(['idle','animation'],None)=='animation'
    with pytest.raises(ValueError): select_animation(['idle'],'unknown')
    with pytest.raises(ValueError): select_animation([],None)


def test_spine_rename_collision():
    import json
    source={'animations':{'animation':{'old':1},'animation_orig':{'keep':1},'walk':{'new':1}}}
    output=json.loads(spine.rename_anim(json.dumps(source).encode(),'walk'))['animations']
    assert output=={'animation':{'new':1},'animation_orig':{'keep':1},'animation_orig_':{'old':1}}

@pytest.mark.parametrize('pcm',[b'',b'\0',b'\0'*3])
def test_invalid_pcm(pcm):
    with pytest.raises(ValueError): sound.build_fsb5_pcm16(pcm,1,44100)


def write_wav(p):
    with wave.open(str(p),'wb') as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(44100); f.writeframes(b'\0'*400)


def test_ffmpeg_keeps_output_on_failure(tmp_path,monkeypatch):
    src=tmp_path/'video.mp4'; dst=tmp_path/'out.wav'; src.touch(); dst.write_bytes(b'old')
    monkeypatch.setattr(audio,'has_audio',lambda _:True); monkeypatch.setattr(audio,'ffmpeg_exe',lambda:'ffmpeg')
    def fail(args): Path(args[-1]).write_bytes(b'partial'); return 1,'failed'
    monkeypatch.setattr(audio,'_run',fail)
    with pytest.raises(VHError): audio.extract(src,dst)
    assert dst.read_bytes()==b'old' and not list(tmp_path.glob('.vh-audio-*'))


def test_ffmpeg_validates_output(tmp_path,monkeypatch):
    src=tmp_path/'video.mp4'; dst=tmp_path/'out.wav'; src.touch(); dst.write_bytes(b'old')
    monkeypatch.setattr(audio,'has_audio',lambda _:True); monkeypatch.setattr(audio,'ffmpeg_exe',lambda:'ffmpeg')
    monkeypatch.setattr(audio,'_run',lambda args:(0,''))
    with pytest.raises(VHError): audio.extract(src,dst)
    assert dst.read_bytes()==b'old'
    def success(args): write_wav(Path(args[-1])); return 0,''
    monkeypatch.setattr(audio,'_run',success)
    assert audio.extract(src,dst)==dst and wav_info(dst)==(2,2,44100,100)


def test_ffmpeg_real(tmp_path):
    src=tmp_path/'source.wav'; dst=tmp_path/'output.wav'; write_wav(src)
    try: audio.ffmpeg_exe()
    except VHError: pytest.skip('FFmpeg unavailable')
    audio.extract(src,dst,loud=False)
    assert wav_info(dst)[:3]==(2,2,44100)


def test_tx_restores_game_and_history_on_gate_failure(tmp_path):
    from types import SimpleNamespace
    from vh_engine.core.context import Ctx
    from vh_engine.core.journal import Journal
    from vh_engine.ops.tx import Tx
    from vh_engine.core.journal import Record
    root=tmp_path/'game'; root.mkdir(); a=root/'a'; a.write_bytes(b'old')
    gate=root/'gate'; gate.write_bytes(b'gate-old')
    g=SimpleNamespace(rel=lambda p:Path(p).relative_to(root).as_posix())
    ctx=Ctx(g,journal=Journal(tmp_path/'journal'),check_running=False)
    ctx.journal.commit(Record('existing',123)); history=ctx.journal.file.read_bytes()
    tx=Tx(ctx,'test',1); tx.put_existing(a,b'new')
    def fail(c):
        c.write(gate,b'gate-new'); raise RuntimeError('gate failed')
    tx._cutin=SimpleNamespace(path=gate,save=fail)
    with pytest.raises(RuntimeError,match='gate failed'): tx.commit()
    assert a.read_bytes()==b'old' and gate.read_bytes()==b'gate-old'
    assert ctx.journal.file.read_bytes()==history


def test_gui_refuses_close_while_busy():
    import ast
    from unittest.mock import Mock
    from types import SimpleNamespace
    p=Path(__file__).resolve().parents[1]/'src/vh_engine/gui/app.py'
    tree=ast.parse(p.read_text(encoding='utf-8'))
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Main')
    node=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='closeEvent')
    env={'QMessageBox':Mock()}; exec(compile(ast.Module(body=[node],type_ignores=[]),str(p),'exec'),env)
    event=Mock(); env['closeEvent'](SimpleNamespace(_busy=1),event)
    event.ignore.assert_called_once()

from pathlib import Path
from types import SimpleNamespace as NS
import struct
import wave
import pytest
from vh_engine.errors import VHError
from vh_engine.history.mod_history import kinds_by_card
from vh_engine.spine.atlas import parse_atlas, rename_pages, region_names
from vh_engine.effects.curve import frame_curve
from vh_engine.formats.audio_codec import build_fsb5_pcm16, read_wav
from vh_engine.history.transactions import execute
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal, Record


def test_historical_operation_categories():
    assert kinds_by_card(NS(load=lambda:[Record('pack.cutin',1),Record('runfx.video',1)]))=={1:{'cutin','runfx'}}


def test_mod_only_cli():
    from vh_engine.cli import build_parser
    parser=build_parser()
    assert parser.parse_args(['mod','export','--name','Test','--record','abc']).record==['abc']
    with pytest.raises(SystemExit): parser.parse_args(['pack','install','x.zip'])


def test_atlas_multiple_pages():
    src='p.png\nsize: 3,3\nregion\n  xy: 0,0\n\nq.png\nsize: 4,4\nregion2\n'
    assert [x.filename for x in parse_atlas(src)]==['p.png','q.png']
    assert region_names(src)=={'region','region2'}
    assert rename_pages(src,123)==src.replace('p.png','P123.png').replace('q.png','P123_2.png')
    with pytest.raises(VHError): rename_pages('p.png\n\np.png\n',123)


@pytest.mark.parametrize('grid', [(0,2,2),(5,2,2),(1,0,1),(True,2,2),(1.5,2,2)])
def test_invalid_effect_grid(grid):
    with pytest.raises(VHError): frame_curve(*grid)


def test_grid_curve():
    c=frame_curve(3,2,2)
    assert c['maxCurve']['m_Curve'][-1]['value']==.625
    assert c['maxCurve']==c['minCurve'] and c['maxCurve'] is not c['minCurve']


@pytest.mark.parametrize('width,raw,expected',[(1,b'\x00\x80\xff',(-32768,0,32512)),(2,struct.pack('<3h',-32768,0,32767),(-32768,0,32767)),(3,b'\x00\x00\x80\x00\x00\x00\xff\xff\x7f',(-32768,0,32767)),(4,struct.pack('<3i',-2147483648,0,2147483647),(-32768,0,32767))])
def test_pcm_width(tmp_path,width,raw,expected):
    path=tmp_path/'x.wav'
    with wave.open(str(path),'wb') as w:
        w.setnchannels(1);w.setsampwidth(width);w.setframerate(44100);w.writeframes(raw)
    pcm,c,r=read_wav(path)
    assert (c,r)==(1,44100) and struct.unpack('<3h',pcm)==expected
    fsb=build_fsb5_pcm16(pcm,c,r)
    assert fsb[:4]==b'FSB5' and len(fsb)==100 and fsb[68:74]==pcm


def test_execute_rolls_back_all_targets(tmp_path):
    a=tmp_path/'a'; b=tmp_path/'b'; a.write_bytes(b'old')
    ctx=Ctx(NS(),journal=Journal(tmp_path/'j'),check_running=False)
    def fail(): b.write_bytes(b'bad'); raise RuntimeError('test')
    with pytest.raises(RuntimeError): execute(ctx,[lambda:a.write_bytes(b'new'),fail],[a,b])
    assert a.read_bytes()==b'old' and not b.exists()


def test_gui_only_mod_distribution():
    import ast
    p=Path(__file__).resolve().parents[1]/'src/vh_engine/gui/app.py'
    text=p.read_text(encoding='utf-8'); tree=ast.parse(text)
    from vh_engine.studio.theme import WORKSPACES
    assert "Mods" in dict(WORKSPACES) and 'Export Mod ZIP' in text
    assert not any(isinstance(n,ast.FunctionDef) and n.name in {'on_pack_export','on_pack_install','on_native_export'} for n in ast.walk(tree))


def test_transaction_rejects_stale_source(tmp_path):
    from vh_engine.ops.tx import Tx
    a=tmp_path/'a';a.write_bytes(b'old')
    ctx=Ctx(NS(rel=lambda p:Path(p).name),journal=Journal(tmp_path/'j'),check_running=False)
    tx=Tx(ctx,'test',123);tx.put_existing(a,b'new')
    a.write_bytes(b'updated externally')
    with pytest.raises(VHError,match='changed while preparing'): tx.commit()
    assert a.read_bytes()==b'updated externally' and not ctx.journal.load()

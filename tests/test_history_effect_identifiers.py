from types import SimpleNamespace as NS
import pytest
from vh_engine.errors import VHError
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal
from vh_engine.ops.video import runfx_flip as fx

@pytest.mark.parametrize('identifier', ['../outside', '/absolute', '..', 'a/b', 'a\\b'])
def test_history_namespace_rejects_escape(identifier):
    with pytest.raises(VHError):
        Journal.for_game(NS(install_id=identifier))


def test_history_namespace_preserves_valid_path(monkeypatch,tmp_path):
    monkeypatch.setenv('VH_HOME',str(tmp_path))
    assert Journal.for_game(NS(install_id='123abc')).folder == tmp_path/'123abc'

@pytest.mark.parametrize('value', [True, '90001', -1, 1.5])
def test_effect_id_validation(value):
    with pytest.raises(VHError): fx.effect_path(value)


def test_effect_reserved_token_and_legacy_history(monkeypatch):
    monkeypatch.setattr('secrets.randbelow',lambda n:0)
    journal=NS(load=lambda:[NS(meta={'effect_id':'90002'})])
    assert fx.free_id({fx.effect_path(90001,True)},journal=journal)==90003
    assert fx.effect_path(90003)=='Duel/Timeline/Card/tcg/Ef90003/Ef90003'


def test_effect_on_disk_skipped(monkeypatch):
    from vh_engine.core.crc import get_crc
    monkeypatch.setattr('secrets.randbelow',lambda n:0)
    game=NS(find=lambda h: h==get_crc(fx.effect_path(90001)))
    assert fx.free_id({},game=game)==90002


def test_guard_blocks_readonly(monkeypatch,tmp_path):
    monkeypatch.setenv('VH_READONLY','1')
    ctx=Ctx(NS(),journal=Journal(tmp_path),check_running=False)
    with pytest.raises(VHError,match='read-only'):ctx.guard()
    ctx.dry_run=True
    ctx.guard()

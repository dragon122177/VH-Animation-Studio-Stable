import pytest
from vh_engine.gui.__main__ import launch
from vh_engine.errors import Ambiguous, GameRunning
from vh_engine.core.crc import resolve_illust
from vh_engine.core import game as vh_game


def test_launch_delegates():
    assert launch(lambda: 17) == 17


def test_launch_failure_is_reported(monkeypatch, capsys):
    import vh_engine.gui.__main__ as startup
    monkeypatch.setattr(startup.sys, 'platform', 'linux')
    def fail():
        raise ImportError('missing module')
    assert launch(fail) == 1
    assert 'missing module' in capsys.readouterr().err


def test_candidate_error_snapshots_mutable_list():
    cards = [11, 12]
    error = Ambiguous('name', cards)
    cards.clear()
    assert error.candidates == [11, 12]
    assert '2 cards' in str(error)


@pytest.mark.parametrize('path,region,expected', [('x/<_CARD_ILLUST_>/z','tcg','x/tcg/z'),
    ('<_CARD_ILLUST_>.<_CARD_ILLUST_>','ocg','ocg.ocg'), ('unmarked','tcg','unmarked')])
def test_region_resolution(path, region, expected):
    assert resolve_illust(path, region) == expected


def test_region_rejects_invalid_input():
    with pytest.raises(TypeError): resolve_illust(None)


def test_running_guard(monkeypatch):
    monkeypatch.setattr(vh_game, 'is_running', lambda: False)
    assert vh_game.ensure_closed() is None
    monkeypatch.setattr(vh_game, 'is_running', lambda: True)
    with pytest.raises(GameRunning): vh_game.ensure_closed()

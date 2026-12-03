from io import BytesIO
from pathlib import Path
import hashlib
import pytest
from vh_engine.bootstrap import setup as setup
from vh_engine.installation import settings as vh_settings


def test_profile(tmp_path):
    assert setup.profile('Auto', tmp_path) == 'Core'
    (tmp_path / 'VH-PORTABLE').touch()
    assert setup.profile('Auto', tmp_path) == 'Full'
    d = tmp_path / '.vh_runtime'; d.mkdir()
    (d/'profile.txt').write_text('Core')
    assert setup.profile('Auto', tmp_path) == 'Core'
    assert setup.profile('Full', tmp_path) == 'Full'


def test_model_atomic(tmp_path, monkeypatch):
    data = b'test model'
    monkeypatch.setattr(setup, 'MODEL_SHA256', hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(setup, 'MODEL_SIZE', len(data))
    p = tmp_path/'models'/'weights.pth'
    with pytest.raises(OSError,match='Incomplete model download'): setup.download_weights(p, lambda *a, **k: BytesIO(b'bad'))
    assert not p.exists() and p.with_name(p.name+'.part').read_bytes()==b'bad'
    setup.download_weights(p, lambda *a, **k: BytesIO(data))
    assert p.read_bytes() == data
    setup.download_weights(p, lambda *a, **k: pytest.fail('existing model redownloaded'))


def test_core_reuses_environment(monkeypatch):
    monkeypatch.setattr(setup, 'probe', lambda code: True)
    monkeypatch.setattr(setup, 'pip', lambda *a: pytest.fail('working environment reinstalled'))
    setup.install_core()


def test_explicit_home_wins(tmp_path, monkeypatch):
    monkeypatch.setenv('VH_HOME', str(tmp_path))
    assert vh_settings.history_home() == tmp_path

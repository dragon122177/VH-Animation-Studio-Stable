import struct
import sys
from pathlib import Path
import zlib
from concurrent.futures import ThreadPoolExecutor
import pytest
from vh_engine.core.crypto import crypt
from vh_engine.core.crc import get_crc
from vh_engine.core.cards import _keystream, text_decrypt, find_key, _split
from vh_engine.core.journal import home_dir, Journal, Record
from vh_engine.errors import AssetMissing
from vh_engine import __version__


def test_format_known_vector():
    assert crypt(bytes(32)).hex() == '959ac7adcb3d775242ac0b140efc3e093ef3c53de5d906cda17964e8226f8729'
    assert get_crc('123456789') == 'cbf43926'
    assert get_crc('Duel/Asset') != get_crc('duel/asset')
    assert get_crc('#/<_PLATFORM_>/abc<_RESOURCE_TYPE_>') == get_crc('abc')


def test_codec_concurrent_cache():
    cases = [(bytes([i])*size, f'key{i%4}') for i,size in enumerate([0,100,900,80,10000,4000,320,9000])]
    with ThreadPoolExecutor(max_workers=4) as pool:
        encrypted = list(pool.map(lambda pair:crypt(*pair), cases))
        decoded = list(pool.map(lambda pair:crypt(*pair), zip(encrypted, [k for _,k in cases])))
    assert decoded == [v for v,_ in cases]


def test_card_codec():
    raw = b'First\0Second\0'
    encoded = bytes(a^int(b) for a,b in zip(zlib.compress(raw), _keystream(len(zlib.compress(raw)),731)))
    assert find_key(encoded) % 256 == 731 % 256
    assert text_decrypt(encoded,731)==raw
    idx = b''.join(struct.pack('<II',i,0) for i in [0,0,6,len(raw)])
    assert _split(idx,raw)==['First','Second']
    with pytest.raises(AssetMissing): _split(idx[:-8]+struct.pack('<II',999,0),raw)


def test_existing_history_unchanged(tmp_path,monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    monkeypatch.delenv('VH_HOME',raising=False)
    from vh_engine.installation import settings
    root=tmp_path/'studio'
    root.mkdir()
    monkeypatch.setattr(settings, 'installation_root', lambda: root)
    assert home_dir()==root/'data'
    (tmp_path/'VH').mkdir()
    expected=tmp_path/'VH'
    assert home_dir()==expected
    existing=tmp_path/'existing-data'
    journal=Journal(existing/'game'); journal.commit(Record('cutin.video',123,id='stable'))
    assert home_dir()==expected
    monkeypatch.setenv('VH_HOME',str(existing))
    assert home_dir()==existing
    assert Journal(home_dir()/'game').load()[0].id=='stable'
    monkeypatch.setenv('VH_HOME',str(tmp_path/'custom'))
    assert home_dir()==tmp_path/'custom'


def test_active_namespace():
    root=Path(__file__).resolve().parents[1]
    packages={p.parent.name for p in (root/'src').glob('*/__init__.py')}
    assert packages=={'vh_engine'}
    import re
    version=re.search(r'^version = "([^"]+)"$',(root/'pyproject.toml').read_text(encoding='utf-8'),re.M)
    assert version and __version__==version.group(1)

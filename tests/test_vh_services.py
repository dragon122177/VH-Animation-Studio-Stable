import json
from pathlib import Path
import pytest
from vh_engine.studio import services as S
from vh_engine.core.journal import Journal, Record
from vh_engine.errors import VHError


def test_atomic_failure_preserves_destination(tmp_path, monkeypatch):
    dst = tmp_path / 'asset'
    dst.write_bytes(b'old')
    def fail(*args):
        raise OSError('disk failure')
    monkeypatch.setattr(S, '_replace', fail)
    with pytest.raises(OSError):
        S.replace_bytes(dst, b'new')
    assert dst.read_bytes() == b'old'
    assert list(tmp_path.iterdir()) == [dst]


def test_atomic_copy(tmp_path):
    src = tmp_path / 'source'; src.write_bytes(b'hello')
    dst = tmp_path / 'target'; dst.write_bytes(b'old')
    S.replace_copy(src, dst)
    assert src.read_bytes() == dst.read_bytes() == b'hello'


def test_event_bus_isolation_and_unsubscribe():
    bus = S.EventBus(); events = []
    def bad(*args): raise RuntimeError('listener')
    bus.subscribe(bad)
    off = bus.subscribe(events.append)
    bus.publish(1); off(); off(); bus.publish(2)
    assert events == [1]


def test_json_list_rejects_invalid_schema(tmp_path):
    path = tmp_path / 'history.json'; store = S.JsonList(path)
    assert store.read() == []
    store.write([{'a': 1}]); assert store.read() == [{'a': 1}]
    path.write_text('{}')
    with pytest.raises(ValueError): store.read()


def test_legacy_history_compatibility(tmp_path):
    j = Journal(tmp_path)
    legacy = {'id': 'abcdef', 'card': 22959, 'op': 'cutin.mdpro3', 'time': 2.0,
              'modified': {'ab/abcdef00': 'ab_abcdef00'}, 'meta': {'recipe': 'keep'}, 'future': 1}
    j.file.write_text(json.dumps([legacy]))
    backup = j.backups / 'abcdef' / 'ab_abcdef00'
    backup.parent.mkdir(parents=True); backup.write_bytes(b'original')
    rec = j.load()[0]
    assert rec.op == 'cutin.spine' and rec.meta['recipe'] == 'keep'
    assert j.backup_path(rec, 'ab/abcdef00').read_bytes() == b'original'
    j.update([rec]); assert j.load()[0] == rec


def test_backup_collision_and_first_write(tmp_path):
    j = Journal(tmp_path/'history'); rec = Record('custom', 1)
    a=tmp_path/'a'; a.write_bytes(b'A')
    b=tmp_path/'b'; b.write_bytes(b'B')
    j.backup(rec,a,'a/b_c'); j.backup(rec,b,'a_b/c'); j.backup(rec,b,'a/b_c')
    assert j.backup_path(rec,'a/b_c').read_bytes()==b'A'
    assert j.backup_path(rec,'a_b/c').read_bytes()==b'B'
    j.commit(rec)
    with pytest.raises(VHError): j.commit(rec)
    assert j.load()==[rec]
    j.drop([rec.id]); assert not j.load()


def test_invalid_identifier_blocks_backup(tmp_path):
    j=Journal(tmp_path/'history'); r=Record('custom',1,id='..')
    with pytest.raises(VHError): j.backup(r,tmp_path/'missing','a',True)

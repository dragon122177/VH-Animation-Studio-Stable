import json
from pathlib import Path
import pytest
from vh_engine.bootstrap import updater as U

OLD=b'VALUE=1\n'; NEW=b'VALUE=2\n'
PATH='src/vh_engine/imaging/preview.py'; SOURCE='studio/'+PATH

@pytest.fixture
def channel(tmp_path):
    (tmp_path/PATH).parent.mkdir(parents=True); (tmp_path/PATH).write_bytes(OLD)
    for f in ('.venv/keep','library/video.mp4','models/keep','backups/keep'):
        p=tmp_path/f; p.parent.mkdir(exist_ok=True); p.write_bytes(b'personal')
    m={'schema':1,'workspace':U.WORKSPACE,'version':1,'files':[{'path':PATH,'source':SOURCE,'sha256':U.digest(NEW),'previous':[U.digest(OLD)]}]}
    def get(path): return json.dumps(m).encode() if path == U.CHANNEL_MANIFEST else NEW
    return tmp_path,m,get

def test_update(channel):
    root,m,get=channel
    with U.lock(root):
        assert U.check(root,get)==m
        U.stage(root,m,get)
        assert (root/PATH).read_bytes()==OLD
        assert U.apply_pending(root)==1
        assert U.apply_pending(root)==0
    assert (root/PATH).read_bytes()==NEW and U.version(root)==1
    assert U.check(root,get) is None
    for f in ('.venv/keep','library/video.mp4','models/keep','backups/keep'):
        assert (root/f).read_bytes()==b'personal'
    assert any(p.read_bytes()==OLD for p in (root/'.vh_updates/history').rglob('preview.py'))

def test_bad_hash(channel):
    root,m,get=channel
    with pytest.raises(ValueError,match='hash mismatch'): U.stage(root,m,lambda _:b'wrong')
    assert not (root/U.PENDING_FILE).exists()
    assert (root/PATH).read_bytes()==OLD

@pytest.mark.parametrize('path',['../x.py','.venv/evil.py','src/../evil.py','src/vh_updater.py','src/vh_engine/gui/app.py','src/unapproved_package/gui/app.py','library/a.py'])
def test_scope(channel,path):
    root,m,get=channel; m['files'][0]['path']=path
    with pytest.raises(ValueError): U.check(root,get)

def test_local_conflict(channel):
    root,m,get=channel; U.stage(root,m,get); (root/PATH).write_bytes(b'my edits')
    with pytest.raises(ValueError,match='Local file changed'): U.apply_pending(root)
    assert (root/PATH).read_bytes()==b'my edits'

def test_rollback(channel,monkeypatch):
    root,m,get=channel; U.stage(root,m,get)
    original=U.atomic
    def fail(path,data):
        if path==root/U.VERSION_FILE: raise OSError('simulated disk failure')
        original(path,data)
    monkeypatch.setattr(U,'atomic',fail)
    with pytest.raises(OSError): U.apply_pending(root)
    assert (root/PATH).read_bytes()==OLD and U.version(root)==0
    assert not (root/'.vh_updates/active.json').exists()

def test_recovery(channel):
    root,m,get=channel; backup=root/'.vh_updates/history/interrupted'; (backup/PATH).parent.mkdir(parents=True)
    (backup/PATH).write_bytes(OLD); (root/PATH).write_bytes(NEW)
    U.atomic(root/'.vh_updates/active.json',U._json({'backup':backup.relative_to(root).as_posix(),'files':[{'path':PATH,'old':U.digest(OLD),'new':U.digest(NEW)}]}))
    assert U.recover(root) and (root/PATH).read_bytes()==OLD

def test_lock(channel):
    root,_,_=channel
    with U.lock(root):
        with pytest.raises(RuntimeError):
            with U.lock(root): pass


def test_component_source_must_be_canonical(channel):
    root, manifest, get = channel
    manifest['files'][0]['source'] = 'updates/payload/preview.py'
    with pytest.raises(ValueError, match='Invalid update entry'):
        U.check(root, get)


def test_transaction_explicit_deletion_rollback(tmp_path, monkeypatch):
    old = tmp_path / 'old.py'
    old.write_bytes(b'original')
    original = U.atomic
    def fail(path, data):
        if path == tmp_path / 'new.py':
            raise OSError('test rollback')
        original(path, data)
    monkeypatch.setattr(U, 'atomic', fail)
    with U.lock(tmp_path):
        with pytest.raises(OSError):
            U.transaction(tmp_path, {'old.py': None, 'new.py': b'new'}, 'test')
    assert old.read_bytes() == b'original'
    assert not (tmp_path / 'new.py').exists()


def test_transaction_deletion_and_reinstall(tmp_path):
    old = tmp_path / 'obsolete.py'
    old.write_bytes(b'old')
    with U.lock(tmp_path):
        assert U.transaction(tmp_path, {'obsolete.py': None}, 'test') == 1
        assert U.transaction(tmp_path, {'obsolete.py': None}, 'test') == 0
    assert not old.exists()
    assert any(p.read_bytes() == b'old' for p in (tmp_path/'.vh_updates/history').rglob('obsolete.py'))

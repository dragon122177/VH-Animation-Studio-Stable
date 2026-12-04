import json
import pytest
from vh_engine.bootstrap import stable_update as S
from vh_engine.bootstrap import updater as U

NAME='src/vh_engine/gui/appearance.py'
OLD=b'x=1\n'; NEW=b'x=2\n'

def setup(root):
    path=root/NAME; path.parent.mkdir(parents=True); path.write_bytes(OLD.replace(b'\n',b'\r\n'))
    m={'schema':1,'product':'VH Animation Studio','files':[{'path':NAME,'sha256':U.digest(NEW),'previous':[U.digest(OLD)]}]}
    return m,lambda name:json.dumps(m).encode() if name==S.MANIFEST else NEW

def test_stage_restart_and_preserve(tmp_path):
    m,get=setup(tmp_path)
    (tmp_path/'models').mkdir(); (tmp_path/'models/keep').write_bytes(b'private')
    with U.lock(tmp_path):
        p=S.check(tmp_path,get); assert p['count']==1
        S.stage(tmp_path,p,get); assert (tmp_path/NAME).read_bytes()!=NEW
        assert S.apply_pending(tmp_path)==1
        assert S.check(tmp_path,get) is None
    assert (tmp_path/NAME).read_bytes()==NEW
    assert (tmp_path/'models/keep').read_bytes()==b'private'
    assert list((tmp_path/'.vh_updates/history').rglob('appearance.py'))

def test_repository_config(tmp_path):
    assert S.configuration(tmp_path)==S.DEFAULT_REPO
    assert S.configure(tmp_path,'https://github.com/owner/another.git')=='https://github.com/owner/another'
    assert S.configuration(tmp_path)=='https://github.com/owner/another'

@pytest.mark.parametrize('url',['http://github.com/a/b','https://evil.example/a/b','https://github.com/a/b?x=1','https://github.com/a/..','https://github.com/a/b/tree/main'])
def test_bad_repo(url):
    with pytest.raises(ValueError): S.repository(url)

@pytest.mark.parametrize('name',['../escape.py','models/a.py','src/vh_engine/../../x.py','.venv/test.py','LICENSE','src/vh_engine/X.py:evil'])
def test_scope(tmp_path,name):
    m,get=setup(tmp_path); m['files'][0]['path']=name
    with pytest.raises(ValueError): S.check(tmp_path,get)

def test_hash_mismatch(tmp_path):
    m,get=setup(tmp_path)
    with pytest.raises(ValueError): S.stage(tmp_path,S.check(tmp_path,get),lambda _:b'bad')
    assert not (tmp_path/S.PENDING).exists()

def test_edit_after_staging(tmp_path):
    m,get=setup(tmp_path); S.stage(tmp_path,S.check(tmp_path,get),get)
    (tmp_path/NAME).write_bytes(b'local edit')
    with pytest.raises(ValueError): S.apply_pending(tmp_path)
    assert (tmp_path/NAME).read_bytes()==b'local edit'

def test_switch_after_stage(tmp_path):
    m,get=setup(tmp_path); S.stage(tmp_path,S.check(tmp_path,get),get)
    with pytest.raises(ValueError): S.configure(tmp_path,'https://github.com/a/b')

def test_dependency_change_blocked(tmp_path):
    (tmp_path/'pyproject.toml').write_text('version = "1.0"\ndependencies = []\n')
    S.check_payload(tmp_path,'pyproject.toml',b'version = "2.0"\ndependencies = []\n')
    with pytest.raises(ValueError): S.check_payload(tmp_path,'pyproject.toml',b'version = "2.0"\ndependencies = ["new"]\n')


def test_restart_uses_same_interpreter_and_managed_launcher(tmp_path, monkeypatch):
    from vh_engine.bootstrap import restart as R
    from unittest.mock import Mock
    run = Mock()
    monkeypatch.setattr(R.subprocess, 'Popen', run)
    monkeypatch.setattr(R.sys, 'executable', 'test-python')
    R.spawn_restart(tmp_path)
    args, kwargs = run.call_args
    assert args[0] == ['test-python', '-m', 'vh_engine.bootstrap.launch', '--restart']
    assert kwargs['cwd'] == str(tmp_path.resolve())
    assert kwargs['env']['PYTHONPATH'] == str(tmp_path.resolve()/'src')
    assert kwargs['close_fds'] is True


def test_restart_waits_for_old_lock_and_never_retries_body(tmp_path, monkeypatch):
    from vh_engine.bootstrap import restart as R
    from contextlib import contextmanager
    events = []
    @contextmanager
    def fake_lock(root):
        events.append('try')
        if len(events) == 1:
            raise RuntimeError('VH is already running. Close all VH windows.')
        try:
            yield
        finally:
            events.append('release')
    monkeypatch.setattr(R, 'lock', fake_lock)
    monkeypatch.setattr(R.time, 'sleep', lambda _: None)
    with pytest.raises(RuntimeError, match='body failed'):
        with R.launch_lock(tmp_path, wait=True):
            events.append('body')
            raise RuntimeError('body failed')
    assert events == ['try', 'try', 'body', 'release']


def test_restart_lock_normal_start_and_timeout_fail_closed(tmp_path, monkeypatch):
    from vh_engine.bootstrap import restart as R
    from contextlib import contextmanager
    @contextmanager
    def busy(root):
        raise RuntimeError('VH is already running. Close all VH windows.')
        yield
    monkeypatch.setattr(R, 'lock', busy)
    for options in ({}, {'wait': True, 'timeout': 0}):
        with pytest.raises(RuntimeError, match='already running'):
            with R.launch_lock(tmp_path, **options):
                pytest.fail('Busy launcher must not start')


def test_applied_update_relaunches_clean_interpreter(tmp_path, monkeypatch):
    from vh_engine.bootstrap import launch as L, restart as R
    from contextlib import nullcontext
    from unittest.mock import Mock
    monkeypatch.setattr(L, 'launch_lock', lambda root, wait: nullcontext())
    monkeypatch.setattr(L, 'apply_pending', lambda root: 3)
    spawn = Mock()
    monkeypatch.setattr(L, 'spawn_restart', spawn)
    assert L.main() == 0
    assert spawn.call_args.kwargs == {'applied': 3}
    run = Mock()
    monkeypatch.setattr(R.subprocess, 'Popen', run)
    R.spawn_restart(tmp_path, applied=3)
    assert run.call_args.args[0][-2:] == ['--restart', '--applied=3']

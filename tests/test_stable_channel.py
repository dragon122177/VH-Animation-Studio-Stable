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


def test_check_and_stage_use_one_immutable_revision(tmp_path,monkeypatch):
    m,get=setup(tmp_path)
    commits=iter(['a'*40,'b'*40])
    monkeypatch.setattr(S,'revision',lambda repo:next(commits))
    calls=[]
    def fetch(repo,name,commit):
        calls.append((name,commit))
        return get(name)
    monkeypatch.setattr(S,'get_from',fetch)
    proposal=S.check(tmp_path)
    assert proposal['commit']=='a'*40
    S.stage(tmp_path,proposal)
    assert calls==[(S.MANIFEST,'a'*40),(NAME,'a'*40)]
    assert next(commits)=='b'*40
    assert S.apply_pending(tmp_path)==1


def test_revision_requests_fresh_main_reference(monkeypatch):
    import io
    from unittest.mock import Mock
    calls=[]
    def open_url(req,timeout):
        calls.append(req.full_url)
        assert req.get_header('Cache-control')=='no-cache, no-store'
        r=io.BytesIO(json.dumps({'ref':'refs/heads/main','object':{'type':'commit','sha':'c'*40}}).encode())
        r.geturl=lambda:req.full_url
        return r
    monkeypatch.setattr(S.urllib.request,'urlopen',open_url)
    assert S.revision(S.DEFAULT_REPO)=='c'*40
    assert '/git/ref/heads/main?vh_check=' in calls[0]
    with pytest.raises(ValueError,match='Invalid source revision'):
        S.get_from(S.DEFAULT_REPO,NAME,'main')


def test_retry_reuses_only_verified_cache(tmp_path):
    m,get=setup(tmp_path)
    proposal=S.check(tmp_path,get)
    cache=U.safe_path(tmp_path,'.vh_updates/cache/'+U.digest(NEW))
    U.atomic(cache,b'corrupt')
    with pytest.raises(ValueError,match='integrity'):
        S.stage(tmp_path,proposal,lambda _:b'bad')
    U.atomic(cache,NEW)
    def unexpected(_):
        pytest.fail('Verified cached payload should not be downloaded again')
    S.stage(tmp_path,proposal,unexpected)
    assert S.apply_pending(tmp_path)==1

def test_verified_cache_is_not_rewritten(tmp_path,monkeypatch):
    m,get=setup(tmp_path)
    proposal=S.check(tmp_path,get)
    cache=U.safe_path(tmp_path,'.vh_updates/cache/'+U.digest(NEW))
    U.atomic(cache,NEW)
    original=U.atomic
    writes=[]
    def recorded(path,data):
        writes.append(path)
        return original(path,data)
    monkeypatch.setattr(U,'atomic',recorded)
    S.stage(tmp_path,proposal,lambda _:pytest.fail('Unexpected download'))
    assert cache not in writes
    assert U.safe_path(tmp_path,S.PENDING) in writes
    assert S.apply_pending(tmp_path)==1


def test_rolling_downloads_do_not_wait_for_slow_first_file(tmp_path,monkeypatch):
    import threading
    monkeypatch.setattr(S,'DOWNLOAD_WORKERS',2)
    names=[f'src/vh_engine/rolling_{i}.py' for i in range(3)]
    data={name:f'x={i}\\n'.replace('\\n','\n').encode() for i,name in enumerate(names)}
    manifest={'schema':1,'product':'VH Animation Studio','files':[
        {'path':name,'sha256':U.digest(data[name]),'previous':[None]} for name in names]}
    third_started=threading.Event()
    def get(name):
        if name==S.MANIFEST:
            return json.dumps(manifest).encode()
        if name==names[0]:
            assert third_started.wait(10), 'A slow first download stalled the rolling window'
        if name==names[2]:
            third_started.set()
        return data[name]
    S.stage(tmp_path,S.check(tmp_path,get),get)
    assert S.apply_pending(tmp_path)==3

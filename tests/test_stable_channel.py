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

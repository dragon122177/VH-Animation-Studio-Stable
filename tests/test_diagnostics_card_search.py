import hashlib
from vh_engine.installation.index import NameIndex
from vh_engine.installation.diagnostics import report


def test_rank_and_id():
    index = NameIndex({12:'Whisker Blitzclique', 123:'Whisker', 4:'Whisker'})
    assert index.search('whisker')[0] == (4,'Whisker')
    assert index.search('12')[0][0] == 12
    assert index.same_name(4) == [4,123]
    assert index.name(0) == ''


def test_normalize_and_empty():
    index = NameIndex({1:'Électricité',2:'Electric Dragon'})
    assert index.search('electricite') == [(1,'Électricité')]
    assert index.search('!!!') == []
    assert index.search('electric',0) == []


def test_fuzzy_state_cached():
    index = NameIndex({1:'Mitsurugi'})
    assert index.search('mitsurigi') == [(1,'Mitsurugi')]
    assert index.last_fuzzy
    assert index.search('mitsurugi') == [(1,'Mitsurugi')]
    assert not index.last_fuzzy
    assert index.search('mitsurigi') and index.last_fuzzy


def test_diagnostic_privacy(tmp_path):
    src=tmp_path/'src/vh_engine'; src.mkdir(parents=True)
    p=src/'__init__.py'; p.write_bytes(b'VERSION=15')
    (tmp_path/'secret.txt').write_text('private')
    (tmp_path/'.venv').mkdir()
    r=report(tmp_path)
    assert r['source_sha256']=={'src/vh_engine/__init__.py':hashlib.sha256(p.read_bytes()).hexdigest()}
    assert r['environment_present']

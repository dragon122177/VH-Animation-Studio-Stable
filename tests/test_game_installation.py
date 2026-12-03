from pathlib import Path
from types import SimpleNamespace
import json
import os
import pytest
from vh_engine.core.game import Game, confined, detect_game_dir, steam_libraries, running_from_tasklist
from vh_engine.installation.game_catalog import LocalCardCatalog, build_mapping, resource_paths
from vh_engine.errors import VHError, AssetMissing, GameNotFound


def test_steam_library_modern_and_legacy(tmp_path):
    root=tmp_path/'Steam'; (root/'steamapps').mkdir(parents=True)
    external=tmp_path/'Steam Library'; legacy=tmp_path/'old'
    (root/'steamapps/libraryfolders.vdf').write_text(f'"libraryfolders" {{ "0" {{ "path" "{root}" }} "1" {{ "path" "{external}" }} "2" "{legacy}" }}')
    assert list(steam_libraries([root]))==[root,external,legacy]


def test_installation_override(tmp_path,monkeypatch):
    (tmp_path/'LocalData').mkdir(); monkeypatch.setenv('VH_GAME',str(tmp_path))
    assert detect_game_dir()==tmp_path
    with pytest.raises(GameNotFound): detect_game_dir(tmp_path/'wrong')


@pytest.mark.parametrize('bad',['../bad','ab/../../bad','C:\\evil','/tmp/file','\\\\host\\share\\file','ab/file:stream',''])
def test_confined_rejects(tmp_path,bad):
    with pytest.raises(VHError): confined(tmp_path,bad)


def test_game_identity_and_paths(tmp_path):
    root=tmp_path/'LocalData'/'group'/'0000'; (root/'ab').mkdir(parents=True)
    game=Game(tmp_path)
    assert game.group=='group' and game.path_for('abcdef01')==root/'ab'/'abcdef01'
    assert game.rel(game.path_for('abcdef01'))=='ab/abcdef01'
    assert game.find('abcdef01') is None
    with pytest.raises(VHError): game.path_for('not-hash')
    outside=tmp_path/'other'; outside.mkdir(); (root/'link').symlink_to(outside,target_is_directory=True)
    with pytest.raises(VHError): game.abs('link/file')


def test_process_exact_match():
    assert running_from_tasklist('"masterduel.exe","123","Console","1","1 K"\n')
    assert not running_from_tasklist('"notmasterduel.exe","123"\n')
    assert not running_from_tasklist('INFO: No tasks are running which match the specified criteria.')


def test_mapping_blocks_misaligned_and_conflicting_tables():
    assert build_mapping([0,1,2],['',' One ','Two'])=={1:'One',2:'Two'}
    with pytest.raises(AssetMissing): build_mapping([1,2],['One'])
    with pytest.raises(AssetMissing): build_mapping([1,1],['One','Two'])


@pytest.fixture
def catalog(tmp_path):
    folder='0123456789abcdef'; root=tmp_path/'game'; (root/'aa').mkdir(parents=True)
    table=resource_paths(folder,'en-US'); paths={k:root/'aa'/('aa00000'+str(i)) for i,k in enumerate(table)}
    for p in paths.values(): p.write_bytes(b'raw')
    paths['name'].write_bytes(f'card/data/{folder}/en-us/card_name'.encode())
    game=SimpleNamespace(root=root,find_logical=lambda s:next((paths[k] for k,v in table.items() if v==s),None))
    calls=[]
    def unity(data):
        calls.append(data)
        return SimpleNamespace(objects=[SimpleNamespace(type=SimpleNamespace(name='MonoBehaviour'),read_typetree=lambda:{'m_CardidNormalFontSizePairDatas':[{'cardid':1},{'cardid':2}]})])
    def create():
        return LocalCardCatalog(game,None,cache=tmp_path/'cards.json',unity_load=unity,decode=lambda b,k:b,find_key=lambda b:1,split=lambda i,b:['One','Two'],textasset=lambda b:b)
    return create,paths,calls,tmp_path/'cards.json'


def test_catalog_discovery_and_content_cache(catalog):
    create,paths,calls,cache=catalog
    assert create().load().names=={1:'One',2:'Two'}
    assert len(calls)==1
    assert create().load().name(2)=='Two' and len(calls)==1
    p=paths['indx']; stat=p.stat(); p.write_bytes(b'new'); os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns))
    assert create().load().name(1)=='One' and len(calls)==2
    assert json.loads(cache.read_text())['schema']==2


def test_catalog_repairs_corrupt_cache(catalog):
    create,paths,calls,cache=catalog
    cache.write_text('[]'); assert create().load().name(1)=='One'
    doc=json.loads(cache.read_text()); doc['names']={'bad':'Oops'}; cache.write_text(json.dumps(doc))
    assert create().load().name(2)=='Two' and len(calls)==2


def test_catalog_compressed_discovery(catalog):
    create,paths,calls,cache=catalog
    paths['name'].write_bytes(b'compressed data')
    cat=create(); loader=cat._unity_load
    def compressed(data):
        if data==b'compressed data':
            return SimpleNamespace(objects=[SimpleNamespace(type=SimpleNamespace(name='AssetBundle'),read_typetree=lambda:{'m_Container':[('card/data/0123456789abcdef/en-us/card_name',None)]})])
        return loader(data)
    cat._unity_load=compressed
    assert cat.load().name(1)=='One'

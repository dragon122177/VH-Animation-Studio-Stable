from types import SimpleNamespace as NS
import pytest
from vh_engine.core.catalog import Catalog, encode, decode
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal
from vh_engine.errors import VHError
from vh_engine.ops.tx import Plan
from vh_engine.history.transactions import Transaction, read_table_snapshot


def fixture(tmp_path):
    path = tmp_path / 'catalog'
    path.write_bytes(encode({'informations': [{'assetName':'a','dependencies':[], 'extra':7}], 'version':3}))
    game = NS(find=lambda _:path, find_logical=lambda _:None, rel=lambda p:p.name)
    ctx = Ctx(game, journal=Journal(tmp_path/'history'), check_running=False)
    return path, ctx


def test_catalog_rejects_stale_save(tmp_path):
    path, ctx = fixture(tmp_path)
    cat = Catalog(ctx.game)
    cat.set('b',['a'])
    newer = encode({'informations':[], 'version':4})
    path.write_bytes(newer)
    with pytest.raises(VHError,match='Table changed'):
        cat.save(ctx)
    assert path.read_bytes() == newer


def test_transaction_binds_to_read_not_later_observation(tmp_path):
    path,ctx = fixture(tmp_path)
    def factory(game):
        cat=Catalog(game)
        path.write_bytes(b'externally changed')
        return cat
    tx=Transaction(ctx,'test',1)
    with pytest.raises(VHError,match='Table changed'):
        tx._load_table('_catalog',factory)
    assert path.read_bytes()==b'externally changed'


def test_plan_rejects_stale_factory(tmp_path):
    path,ctx = fixture(tmp_path)
    def factory(game):
        cat=Catalog(game)
        path.write_bytes(b'external')
        return cat
    with pytest.raises(VHError,match='Table changed'):
        Plan(ctx).table(factory)


def test_catalog_iteration_stable_and_metadata_preserved(tmp_path):
    path,ctx=fixture(tmp_path)
    cat=Catalog(ctx.game)
    names=cat.names()
    cat.set('b',['a'])
    assert list(names)==['a'] and list(cat.names())==['a','b']
    cat.save(ctx)
    cat.set('a',['b'])
    cat.save(ctx)
    data=decode(path.read_bytes())
    assert data['version']==3 and data['informations'][0]['extra']==7
    assert data['informations'][0]['dependencies']==['b']


@pytest.mark.parametrize('name,deps',[('',[]),('a','b'),('a',[None]),('a',[''])])
def test_catalog_invalid_edits(tmp_path,name,deps):
    _,ctx=fixture(tmp_path)
    cat=Catalog(ctx.game)
    before=encode(cat.data)
    with pytest.raises(VHError):cat.set(name,deps)
    assert encode(cat.data)==before


def test_catalog_dry_run_preserves_original_digest(tmp_path):
    path,ctx=fixture(tmp_path)
    ctx.dry_run=True
    cat=Catalog(ctx.game); old=cat.source_digest; data=path.read_bytes()
    cat.set('b',[]);cat.save(ctx)
    assert cat.source_digest==old and path.read_bytes()==data


def test_catalog_malformed_file(tmp_path):
    path,ctx=fixture(tmp_path)
    path.write_bytes(encode({'informations':[{}]}))
    with pytest.raises(VHError,match='Invalid local game catalog'):
        Catalog(ctx.game)


def test_snapshot_rejects_symlink(tmp_path):
    path,_=fixture(tmp_path)
    link=tmp_path/'linked'
    try:link.symlink_to(path)
    except OSError:pytest.skip('symlinks unavailable')
    with pytest.raises(VHError,match='Invalid table'):
        read_table_snapshot(link)

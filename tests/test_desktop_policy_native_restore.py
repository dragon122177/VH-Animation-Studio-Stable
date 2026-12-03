import sys
from types import SimpleNamespace
import pytest
from vh_engine.installation.settings import setting, history_home, read_only
from vh_engine.errors import VHError
from vh_engine.cli import open_desktop as run
from vh_engine.core.journal import Journal, Record
from vh_engine.core.context import Ctx
from vh_engine.ops.tx import sha_of
from vh_engine.history.native_restore import restore
from vh_engine.core.crc import get_crc


def test_configuration_precedence(monkeypatch):
    monkeypatch.delenv('VH_GAME', raising=False)
    assert setting('VH_GAME') is None
    monkeypatch.setenv('VH_GAME', 'new')
    assert setting('VH_GAME') == 'new'
    monkeypatch.setenv('VH_ESRGAN','existing-model')
    assert setting('VH_ESRGAN') == 'existing-model'
    with pytest.raises(ValueError): setting('UNKNOWN_SETTING')


def test_desktop_entry_write_policy(monkeypatch):
    monkeypatch.delenv('VH_READONLY', raising=False)
    calls=[]
    monkeypatch.setitem(sys.modules, 'vh_engine.gui.app', SimpleNamespace(main=lambda **kw: calls.append(kw) or 0))
    assert run(game_dir='local') == 0
    assert calls == [dict(argv=[], game_dir='local')]
    with pytest.raises(VHError): run(game_dir='local',dry_run=True)
    monkeypatch.setenv('VH_READONLY','1')
    assert read_only()
    with pytest.raises(VHError): run(game_dir='local')
    assert len(calls)==1


@pytest.fixture
def native_case(tmp_path):
    root = tmp_path/'game'; root.mkdir()
    game=SimpleNamespace(root=root, abs=lambda rel:root/rel, rel=lambda p:p.relative_to(root).as_posix())
    journal=Journal(tmp_path/'history')
    ctx=Ctx(game, journal=journal, check_running=False)
    rec=Record('cutin.video',42,meta={'native_video':True,'original_hashes':{},'sha':{}})
    paths=[]
    for logical in ['a','b']:
        h=get_crc(logical); rel=f'{h[:2]}/{h}'; path=root/rel
        path.parent.mkdir(exist_ok=True); path.write_bytes(b'original-'+logical.encode())
        journal.backup(rec,path,rel)
        rec.meta['original_hashes'][logical]=sha_of(path.read_bytes())
        path.write_bytes(b'mod-'+logical.encode())
        rec.meta['sha'][rel]=sha_of(path.read_bytes())
        paths.append(path)
    journal.commit(rec)
    return ctx,rec,paths


def test_native_restore_rollback(native_case,monkeypatch):
    ctx,rec,paths=native_case
    before=[p.read_bytes() for p in paths]; original_write=ctx.write
    def fail(path,data):
        if path==paths[1]: raise OSError('simulated write failure')
        original_write(path,data)
    monkeypatch.setattr(ctx,'write',fail)
    with pytest.raises(OSError, match='simulated'):
        restore(ctx,[rec])
    assert [p.read_bytes() for p in paths]==before
    assert ctx.journal.load()==[rec]
    assert (ctx.journal.backups/rec.id).exists()


def test_native_restore_keeps_backups(native_case):
    ctx,rec,paths=native_case
    restore(ctx,[rec]); assert not ctx.journal.load()
    assert all(p.read_bytes().startswith(b'original-') for p in paths)
    assert all(ctx.journal.backup_path(rec,rel).exists() for rel in rec.modified)


def test_native_restore_dry_run(native_case):
    ctx,rec,paths=native_case; ctx.dry_run=True
    restore(ctx,[rec]); assert ctx.journal.load()==[rec]
    assert all(p.read_bytes().startswith(b'mod-') for p in paths)


def test_native_restore_shared_files(native_case):
    ctx,rec,paths=native_case
    ctx.journal.commit(Record('cutin.other',43,created=[next(iter(rec.modified))]))
    with pytest.raises(VHError, match='Another history record'):restore(ctx,[rec])
    assert all(p.read_bytes().startswith(b'mod-') for p in paths)
    assert len(ctx.journal.load())==2

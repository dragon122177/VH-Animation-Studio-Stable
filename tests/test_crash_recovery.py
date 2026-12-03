from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from vh_engine.errors import VHError
from vh_engine.history import crash_recovery as R
from vh_engine.studio.services import replace_bytes


def context(tmp_path):
    game=tmp_path/"game"
    game.mkdir()
    history=tmp_path/"history"
    history.mkdir()
    return SimpleNamespace(game=SimpleNamespace(root=game),journal=SimpleNamespace(folder=history),dry_run=False)


def interrupted(ctx,path,after):
    # Simulate an abrupt worker exit by leaving its published intent/snapshot
    # instead of allowing the Python exception handler to run.
    folder=ctx.journal.folder/(R.PREFIX+"test")
    folder.mkdir()
    kind,rel,_=R.locate(ctx,path)
    before=R.digest(path)
    (folder/"0.bak").write_bytes(path.read_bytes())
    data={"schema":1,"state":"active","roots":{k:str(v) for k,v in R.roots(ctx).items()},
          "rows":[{"kind":kind,"relative":rel,"before":before,"known":[before,__import__("hashlib").sha256(after).hexdigest()]}]}
    R.persist(folder,data)
    path.write_bytes(after)
    return folder,data


def test_success_and_ordinary_exception(tmp_path):
    ctx=context(tmp_path)
    path=ctx.game.root/"resource"
    path.write_bytes(b"original")
    with pytest.raises(RuntimeError):
        with R.protected(ctx,[path]):
            replace_bytes(path,b"new")
            raise RuntimeError("fail")
    assert path.read_bytes()==b"original" and not R.pending(ctx)
    with R.protected(ctx,[path]):
        replace_bytes(path,b"success")
    assert path.read_bytes()==b"success" and not R.pending(ctx)


def test_interrupted_restore_and_external_conflict(tmp_path):
    ctx=context(tmp_path)
    path=ctx.game.root/"resource"
    path.write_bytes(b"original")
    folder,data=interrupted(ctx,path,b"partial")
    with pytest.raises(VHError,match="Interrupted"):
        R.guard(ctx)
    path.write_bytes(b"game update")
    with pytest.raises(VHError,match="unknown change"):
        R.restore(ctx,folder,data)
    assert path.read_bytes()==b"game update" and folder.exists()
    path.write_bytes(b"partial")
    R.restore(ctx,folder,data)
    assert path.read_bytes()==b"original" and not R.pending(ctx)


def test_corrupt_backup_blocks_recovery(tmp_path):
    ctx=context(tmp_path)
    path=ctx.game.root/"resource"
    path.write_bytes(b"original")
    folder,data=interrupted(ctx,path,b"partial")
    (folder/"0.bak").write_bytes(b"corrupt")
    with pytest.raises(VHError,match="checksum"):
        R.restore(ctx,folder,data)
    assert path.read_bytes()==b"partial"


def test_memory_budget():
    from vh_engine.imaging.memory_budget import check,GIB
    assert check(GIB,free=8*GIB)==GIB
    with pytest.raises(VHError,match="safe budget"):
        check(10*GIB,free=8*GIB)

import os
import time
from pathlib import Path
from vh_engine.bootstrap import storage as S
from vh_engine.bootstrap import updater as U


def test_live_preview_is_protected(tmp_path):
    work=S.PreviewWork(tmp_path)
    folder=Path(work.name)
    try:
        (folder/"args.json").write_text("{}")
        assert S.cleanup_previews(tmp_path,now=time.time()+7200)==0
        assert folder.exists()
    finally:
        work.cleanup()
    assert not folder.exists()


def test_crash_leftovers_and_unknown_files(tmp_path):
    work=S.PreviewWork(tmp_path)
    folder=Path(work.name)
    work._owner.__exit__(None,None,None)
    work._owner=None
    (folder/"rgba-0000.bin").write_bytes(b"123")
    (folder/"unknown.txt").write_text("protect")
    assert S.cleanup_previews(tmp_path,now=time.time()+7200)==0
    (folder/"unknown.txt").unlink()
    assert S.cleanup_previews(tmp_path,now=time.time()+7200)>0
    assert not folder.exists()


def test_pending_updates_preserve_downloads(tmp_path):
    cache=tmp_path/".vh_updates/cache"
    cache.mkdir(parents=True)
    blob=cache/("a"*64)
    blob.write_bytes(b"cache")
    pending=tmp_path/".vh_updates/stable-pending.json"
    pending.write_text("{}")
    assert S.cleanup_updates(tmp_path)==0 and blob.exists()
    pending.unlink()
    (cache/"unknown").write_text("keep")
    assert S.cleanup_updates(tmp_path)==5
    assert not blob.exists() and (cache/"unknown").exists()


def test_keep_five_successful_and_all_unknown(tmp_path):
    src=tmp_path/"README.md"
    src.write_text("zero")
    for i in range(7):
        assert U.transaction(tmp_path,{"README.md":str(i).encode()},"studio")==1
    history=tmp_path/".vh_updates/history"
    unknown=history/"studio-legacy"
    unknown.mkdir()
    (unknown/"journal.json").write_text("{}")
    assert len(list(history.iterdir()))==8
    S.cleanup_updates(tmp_path)
    assert len(list(history.iterdir()))==6
    assert unknown.exists()
    assert src.read_text()=="6"

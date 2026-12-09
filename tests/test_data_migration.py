"""Offline portable migration contracts with synthetic personal data."""
from pathlib import Path
import pytest
from vh_engine.bootstrap import data_migration as M
from vh_engine.installation import settings
from vh_engine.errors import VHError


@pytest.fixture
def roots(tmp_path, monkeypatch):
    root = tmp_path / "studio"
    root.mkdir()
    legacy = tmp_path / "appdata" / "VH"
    legacy.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(legacy.parent))
    monkeypatch.delenv("VH_HOME", raising=False)
    monkeypatch.delenv("VH_READONLY", raising=False)
    monkeypatch.setattr(settings, "installation_root", lambda: root)
    monkeypatch.setattr(settings, "setting", lambda name: None)
    (legacy / "profile" / "mod-library").mkdir(parents=True)
    (legacy / "profile" / "journal.json").write_bytes(b"[]")
    (legacy / "profile" / "mod-library" / "SFW.vhmod.zip").write_bytes(b"private data")
    (legacy / "empty").mkdir()
    return root, legacy


def test_copy_verify_switch_and_retain(roots):
    root, legacy = roots
    result = M.migrate(root)
    assert result["status"] == "migrated"
    assert M._snapshot(root / "data") == M._snapshot(legacy)
    assert settings.history_home() == root / "data"
    assert (root / "VH-PORTABLE").is_file()
    assert M.migrate(root)["status"] == "already-local"


def test_conflicting_destination_never_overwritten(roots):
    root, legacy = roots
    (root / "data").mkdir()
    (root / "data" / "other").write_bytes(b"other")
    with pytest.raises(VHError, match="differs"):
        M.migrate(root)
    assert (root / "data" / "other").read_bytes() == b"other"
    assert not (root / "VH-PORTABLE").exists()
    assert settings.history_home() == legacy


def test_pending_transaction_blocks(roots):
    root, legacy = roots
    (legacy / "profile" / "vh-crash-tx-pending").mkdir()
    with pytest.raises(VHError, match="interrupted"):
        M.migrate(root)
    assert not (root / "data").exists()


def test_copy_damage_does_not_switch(roots, monkeypatch):
    root, legacy = roots
    original = M._copy
    def damaged(src, dst, manifest):
        original(src, dst, manifest)
        (dst / "profile" / "journal.json").write_bytes(b"damaged")
    monkeypatch.setattr(M, "_copy", damaged)
    with pytest.raises(VHError, match="verification"):
        M.migrate(root)
    assert not (root / "data").exists()
    assert not (root / "VH-PORTABLE").exists()
    assert (legacy / "profile" / "journal.json").read_bytes() == b"[]"


def test_retry_identical_destination(roots):
    import shutil
    root, legacy = roots
    shutil.copytree(legacy, root / "data")
    assert M.migrate(root)["status"] == "migrated"


def test_custom_home_blocks(roots, monkeypatch):
    root, legacy = roots
    monkeypatch.setattr(settings, "setting", lambda name: str(legacy) if name == "VH_HOME" else None)
    with pytest.raises(VHError, match="Explicit VH_HOME"):
        M.migrate(root)
    assert not (root / "VH-PORTABLE").exists()


def test_running_launcher_blocks_migration(roots):
    root, legacy = roots
    with M.lock(root):
        with pytest.raises(RuntimeError, match="already running"):
            M.migrate(root)
    assert not (root / "data").exists()


def test_symlink_source_blocks_migration(roots):
    root, legacy = roots
    outside = root.parent / "external.txt"
    outside.write_bytes(b"do not copy")
    try:
        (legacy / "linked").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable on this Windows account")
    with pytest.raises(VHError, match="Unsafe link"):
        M.migrate(root)
    assert not (root / "data").exists()

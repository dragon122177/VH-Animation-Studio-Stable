"""Local library and portable default regression contracts."""
from vh_engine.installation import settings
from vh_engine.core.journal import Journal
from vh_engine.ops import mod_library as L


def test_new_history_local_and_legacy_retained(tmp_path, monkeypatch):
    root = tmp_path / "studio"
    root.mkdir()
    legacy = tmp_path / "appdata"
    legacy.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(legacy))
    monkeypatch.setattr(settings, "setting", lambda _: None)
    monkeypatch.setattr(settings, "installation_root", lambda: root)
    assert settings.history_home() == root / "data"
    (legacy / "VH").mkdir()
    assert settings.history_home() == legacy / "VH"
    (root / "VH-PORTABLE").touch()
    assert settings.history_home() == root / "data"


def test_library_read_does_not_create_or_delete(tmp_path):
    journal = Journal(tmp_path / "data" / "profile")
    folder = L.destination(journal)
    assert not folder.exists()
    assert L.entries(journal) == []
    assert L.destination(journal, create=True) == folder
    broken = folder / "broken.vhmod.zip"
    broken.write_bytes(b"invalid archive")
    rows = L.entries(journal)
    assert len(rows) == 1 and not rows[0]["valid"]
    assert broken.read_bytes() == b"invalid archive"

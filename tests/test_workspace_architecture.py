"""Version, composed workspace and resource snapshot contracts."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from vh_engine import __version__
from vh_engine.errors import VHError
from vh_engine.history.transactions import persist_table_snapshot
from gui_source import gui_methods


def test_release_version_matches_project():
    import re
    root = Path(__file__).resolve().parents[1]
    version = re.search(r'^version = "([^"]+)"$', (root/'pyproject.toml').read_text(), re.M)
    assert version and version.group(1) == __version__


def test_composed_workspace_contains_existing_actions():
    methods = gui_methods()
    assert {'_tab_cutin', '_tab_runfx', '_tab_cards', '_tab_mods', '_tab_sync', '_tab_history',
            'on_cut_video', 'on_preview', 'on_fx_video', 'on_fs_inject', 'on_link_source'} <= methods.keys()


def test_snapshot_persistence_checks_before_and_after_write(tmp_path):
    target = tmp_path/'table'; target.write_bytes(b'original')
    expected = sha256(b'original').hexdigest()
    ctx = SimpleNamespace(dry_run=False, write=lambda p, data: p.write_bytes(data))
    new = persist_table_snapshot(ctx, target, expected, b'changed')
    assert new == sha256(b'changed').hexdigest()
    ctx.write = Mock()
    with pytest.raises(VHError, match='Table changed'):
        persist_table_snapshot(ctx, target, expected, b'not applied')
    ctx.write.assert_not_called()
    with pytest.raises(VHError, match='Table changed'):
        persist_table_snapshot(ctx, target, new, b'write failed')


def test_snapshot_dry_run_retains_read_digest(tmp_path):
    target = tmp_path/'table'; target.write_bytes(b'original')
    expected = sha256(b'original').hexdigest()
    ctx = SimpleNamespace(dry_run=True, write=Mock())
    assert persist_table_snapshot(ctx, target, expected, b'new') == expected
    assert target.read_bytes() == b'original'
    ctx.write.assert_called_once_with(target, b'new')


def test_qt_workspace_startup_without_game(monkeypatch, qt_app):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PySide6')
    from PySide6.QtCore import QCoreApplication, QEvent
    from vh_engine.gui.app import Main
    from vh_engine.gui.animation_workspace import AnimationWorkspace
    from vh_engine.gui.effects_workspace import EffectsWorkspace
    app = qt_app
    monkeypatch.setattr(Main, '_open_game', lambda self, path: None)
    window = Main()
    try:
        assert isinstance(window, AnimationWorkspace) and isinstance(window, EffectsWorkspace)
        assert window.tabs.count() == 6
        assert window.cv_cell.value() == 0
        assert window.cv_scale.value() == 100
        assert window.cv_hd_format.currentData() is True
        assert window.cv_sd_format.currentData() is True
        assert window.fv_lossless.isChecked()
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()


def test_packages_have_no_loose_modules():
    root = Path(__file__).resolve().parents[1]
    assert not list((root/'src').glob('vh_*.py'))
    assert 'py-modules' not in (root/'pyproject.toml').read_text()
    for name in ('bootstrap', 'imaging', 'formats', 'installation', 'history', 'spine', 'effects', 'studio'):
        assert (root/'src/vh_engine'/name/'__init__.py').is_file()
    assert not (root/'src/vh_engine/ops/pack.py').exists()
    assert not (root/'src/vh_engine/tui.py').exists()


def test_bootstrap_root_matches_installation():
    from vh_engine.bootstrap import setup
    assert setup.ROOT == Path(__file__).resolve().parents[1]


def test_integrity_scan_is_startup_or_explicit_only():
    import ast
    methods = gui_methods()
    assert '_auto_scan' not in methods
    assert '_sync_timer' not in ast.unparse(methods['__init__'])
    assert '_scan_sync' not in ast.unparse(methods['_after_change'])
    assert '_scan_sync(True)' in ast.unparse(methods['_open_game'])
    assert '_scan_sync(True)' in ast.unparse(methods['_tab_sync'])


def test_update_restart_is_explicit_and_guarded():
    import ast
    methods = gui_methods()
    update = ast.unparse(methods['_check_updates'])
    restart = ast.unparse(methods['_restart_after_update'])
    assert 'stage(root, manifest)' in update
    assert 'self._restart_after_update()' in update
    assert 'self._busy or self._jobs' in restart
    assert 'self.close()' in restart


def test_editor_scrollbar_keeps_tall_content_reachable(monkeypatch, qt_app):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PySide6')
    from PySide6.QtCore import Qt, QCoreApplication, QEvent
    from PySide6.QtWidgets import QLabel, QVBoxLayout
    from vh_engine.gui.widgets import _scroll
    app = qt_app
    layout = QVBoxLayout()
    for i in range(20):
        label = QLabel(str(i))
        label.setMinimumHeight(48)
        layout.addWidget(label)
    area = _scroll(layout)
    try:
        area.resize(300, 220)
        area.show()
        app.processEvents()
        assert area.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOn
        bar = area.verticalScrollBar()
        assert bar.maximum() > 0
        bar.setValue(bar.maximum())
        assert bar.value() == bar.maximum()
    finally:
        area.close()
        area.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()

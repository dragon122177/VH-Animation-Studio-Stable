"""Workspace contract checks, with no Qt installation needed."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
from vh_engine.studio.theme import WORKSPACES, workspace_meta, game_label_text, QSS

SOURCE = Path(__file__).resolve().parents[1] / 'src/vh_engine/gui/app.py'


from gui_source import gui_methods


def test_workspace_order_and_fallback():
    assert [name for name, _ in WORKSPACES] == ['Animations', 'Catalog', 'Effects', 'Synchronization', 'Mods', 'History']
    assert workspace_meta(0) == WORKSPACES[0]
    assert workspace_meta(-1)[0] == 'VH Studio'
    assert workspace_meta(6)[0] == 'VH Studio'


def test_game_display_preserves_folder_on_both_platforms():
    assert game_label_text(r'C:\Games\Master Duel', '0000') == 'Master Duel  /  group 0000'
    assert game_label_text('/games/Master Duel', '42') == 'Master Duel  /  group 42'


def test_navigation_refresh_and_heading():
    methods = gui_methods()
    scope = {'workspace_meta':workspace_meta}
    exec(compile(ast.Module(body=[methods['_workspace_changed'],methods['_update_workspace_heading']],type_ignores=[]),str(SOURCE),'exec'),scope)
    w=NS(nav=NS(currentRow=lambda:0,setCurrentRow=Mock()),page_title=Mock(),page_detail=Mock(),refresh=Mock())
    w._update_workspace_heading=lambda n:scope['_update_workspace_heading'](w,n)
    scope['_workspace_changed'](w,2)
    w.nav.setCurrentRow.assert_called_once_with(2)
    w.page_title.setText.assert_called_once_with('Effects')
    w.page_detail.setText.assert_called_once_with(WORKSPACES[2][1])
    w.refresh.assert_called_once()


def test_activity_log_toggle_keeps_existing_console():
    node=gui_methods()['_toggle_activity']; env={}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),'exec'),env)
    w=NS(console=Mock(),log_toggle=Mock())
    for opened in (True,False):
        env['_toggle_activity'](w,opened)
        w.console.setVisible.assert_called_with(opened)
        w.log_toggle.setText.assert_called_with('Hide activity log' if opened else 'Show activity log')


def test_builder_preserves_controls_and_pinned_actions():
    tree=gui_methods()['_tab_cutin']
    methods=gui_methods()
    assert 'self._add_spine_workspace(right)' in ast.unparse(tree)
    text=ast.unparse(tree)+'\n'+ast.unparse(methods['_add_spine_workspace'])
    for val in ('Konami pop-in zoom','Real-ESRGAN (anime)','Entrance animation','Square background (optional)','Overlay (optional)','Replace existing animation (no donor)','Import to this card','Restore original','Use custom local Real-ESRGAN weights… (optional)'):
        assert val in text
    for name in ('slide_left','slide_right','slide_up','slide_down','wipe_left','wipe_right','wipe_up','fade','zoom'):
        assert name in text
    for callback in ('on_cut_video','on_preview','on_link_source'):
        assert 'self.'+callback in text
    assert 'return _editor_panel(left, right, actions)' in text
    assert 'ActionBar' in text


def test_ui_theme_distinguishes_disabled_and_primary_controls():
    assert 'QPushButton#Primary:disabled' in QSS
    assert 'QListWidget#Navigation::item:selected' in QSS
    assert 'QLineEdit:focus' in QSS

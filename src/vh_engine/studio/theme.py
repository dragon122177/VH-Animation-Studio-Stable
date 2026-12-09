"""VH Studio visual system. No processing or game dependencies."""
from pathlib import PurePath, PureWindowsPath

WORKSPACES = (
    ('Animations', 'Create cut-ins, compose motion and layers, preview, and build.'),
    ('Catalog', 'Find cards by name or ID and open them in the correct editor.'),
    ('Effects', 'Build activation effects, adjust framing, and replace sound.'),
    ('Synchronization', 'Check local asset integrity and rebuild from saved sources.'),
    ('Mods', 'Browse your saved editions, switch animations and export mods.'),
    ('History', 'Review recorded operations and the location of local backups.'),
)


def workspace_meta(index):
    return WORKSPACES[index] if 0 <= index < len(WORKSPACES) else ('VH Studio', 'Select a workspace.')


def game_label_text(path, group):
    raw = str(path)
    name = (PureWindowsPath(raw) if '\\' in raw else PurePath(raw)).name or raw
    return f'{name}  /  group {group}'


QSS = '''
QWidget { color: #e6edf5; background: #111722; font-family: "Segoe UI"; font-size: 13px; }
QMainWindow, QWidget#WorkspaceRoot { background: #101420; }
QFrame#TopBar, QFrame#Sidebar, QFrame#WorkspacePanel, QFrame#ActivityPanel, QFrame#LibraryPanel, QFrame#ActionBar {
    background: #181e2e; border: 1px solid #293649; border-radius: 14px;
}
QLabel, QCheckBox { background: transparent; }
QCheckBox { spacing: 10px; min-height: 24px; }
QCheckBox::indicator, QAbstractItemView::indicator { width: 22px; height: 22px; border: 2px solid #a7bbd1; border-radius: 4px; background: #101923; }
QCheckBox::indicator:unchecked:hover, QAbstractItemView::indicator:unchecked:hover { border-color: #e3f4ff; background: #26384b; }
QCheckBox::indicator:checked, QAbstractItemView::indicator:checked { background: #8ee3d3; border-color: #d7fff5; }
QCheckBox::indicator:indeterminate, QAbstractItemView::indicator:indeterminate { background: #8ee3d3; border-color: #d7fff5; }
QCheckBox::indicator:unchecked:disabled, QAbstractItemView::indicator:unchecked:disabled { border-color: #596979; background: #192330; }
QCheckBox::indicator:checked:disabled, QAbstractItemView::indicator:checked:disabled { border-color: #8caaa9; background: #617d83; }
QCheckBox:focus { color: #d7fff5; }
QLabel#Brand { color: #f4f8fc; font-size: 30px; font-weight: 800; }
QLabel#SectionTitle { font-size: 25px; font-weight: 700; color: #f4f8fc; }
QLabel#PanelTitle { font-size: 15px; font-weight: 650; color: #f4f8fc; }
QLabel#Muted { color: #9daec1; font-size: 12px; }
QLabel#Eyebrow { color: #85a3be; font-size: 11px; font-weight: 700; }
QLabel#GameLocation { color: #a8e5d9; font-size: 12px; }
QLabel#Status { color: #dce8f5; font-weight: 600; }
QGroupBox { background: #182332; border: 1px solid #314154; border-radius: 10px; margin-top: 17px; padding: 13px 12px 12px 12px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 1px 7px; color: #b5d0e8; background: #182332; }
QPushButton { background: #243347; border: 1px solid #3b4c62; border-radius: 7px; padding: 7px 12px; min-height: 18px; }
QPushButton:hover { background: #304660; border-color: #789ac2; }
QPushButton:pressed, QPushButton:checked { background: #162d43; border-color: #7cb8ff; }
QPushButton#Primary { background: #9fb5ff; color: #0b2036; border: 1px solid #bdcaff; font-weight: 700; }
QPushButton#Primary:hover { background: #c3d0ff; }
QPushButton#Danger { color: #ffb6bd; background: #40262f; border-color: #69414f; }
QPushButton#Danger:hover { background: #57323d; }
QPushButton:disabled, QCheckBox:disabled, QLabel:disabled { color: #738197; }
QPushButton#Primary:disabled { background: #324154; border-color: #435166; color: #8192a6; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QListWidget, QTableWidget {
    background: #0f1722; color: #e6edf5; border: 1px solid #344357; border-radius: 7px;
    padding: 5px; selection-background-color: #254a6f; selection-color: #f3f8ff;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { min-height: 22px; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: #9fb5ff; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { background: #18202c; color: #718197; }
QListWidget#Navigation { background: transparent; border: none; outline: none; padding: 0; }
QListWidget#Navigation::item { color: #b7c6d9; border: 1px solid transparent; border-radius: 8px; padding: 12px 9px; }
QListWidget#Navigation::item:selected { background: #343f62; border: 1px solid #667bb6; color: #d9ebff; font-weight: 700; }
QListWidget#Navigation::item:hover:!selected { background: #202e3f; }
QListWidget::item { padding: 5px; }
QListWidget#ModCardRail { padding: 4px; outline: none; }
QListWidget#ModCardRail::item { padding: 7px; border: 1px solid transparent; border-radius: 7px; }
QListWidget#ModCardRail::item:selected { background: #303e5f; border-color: #778ac6; color: #eff4ff; }
QListWidget#ModCardRail::item:hover:!selected { background: #202e3f; }
QTableWidget#ModEditions { alternate-background-color: #172334; }
QTableWidget#ModEditions::item { padding: 7px; }
QTableWidget#ModEditions::item:selected { background: #35496a; color: #f0f5ff; }
QTableWidget { gridline-color: #263445; alternate-background-color: #15202d; }
QHeaderView::section { background: #223043; color: #b9cce0; border: none; border-bottom: 1px solid #36495e; padding: 8px 6px; font-weight: 600; }
QTableCornerButton::section { background: #223043; border: none; }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: #233043; padding: 10px 15px; }
QTabBar::tab:selected { color: #a9d5ff; border-bottom: 2px solid #9fb5ff; }
QScrollArea, QWidget#ScrollContent { background: #111722; border: 0; }
QScrollBar:vertical { background: #131c28; width: 15px; margin: 0; }
QScrollBar:horizontal { background: #131c28; height: 15px; margin: 0; }
QScrollBar::handle { background: #7691af; border-radius: 6px; min-height: 30px; min-width: 30px; }
QScrollBar::handle:hover { background: #a6bfd9; }
QScrollBar::handle:pressed { background: #9fb5ff; }
QScrollBar::handle:disabled { background: #344357; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: #354b63; width: 8px; height: 8px; }
QSplitter::handle:hover { background: #7691af; }
QProgressBar { background: #0e1621; border: 1px solid #304154; border-radius: 5px; min-height: 13px; max-height: 17px; text-align: center; }
QProgressBar::chunk { background: #8ed8cd; border-radius: 4px; }
QPlainTextEdit#ActivityConsole { background: #0d141e; }
QToolTip { background: #263a50; color: #f4f8fc; border: 1px solid #5b7490; padding: 5px; }
'''

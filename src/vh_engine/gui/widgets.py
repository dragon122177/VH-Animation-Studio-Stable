"""Reusable Qt controls, source selectors and editor layout."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFormLayout,
    QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QSplitter, QTableWidgetItem, QVBoxLayout, QWidget)
from vh_engine.errors import VHError

VIDEO_MODES = [("full", "Full screen — whole video as is, nothing cut"),
               ("square", "Square — crop the middle"),
               ("white", "White background (native) — transparent, no crop"),
               ("matte", "Subject cut-out — remove complex background (optional)")]

def _mode_box():
    box = QComboBox()
    box.setAccessibleName('Image processing mode')
    for key, label in VIDEO_MODES:
        box.addItem(label, userData=key)
        box.setItemData(box.count()-1, label, Qt.ToolTipRole)
    if box.count():
        box.setCurrentIndex(0)
    from .help_ui import combo_help
    combo_help(box,{'full':'Keep the entire source image; no subject crop or background removal.','square':'Crop the center to a square; outer image content may be lost.','white':'Remove the selected solid chroma background; no subject crop.','matte':'Local AI subject segmentation for complex backgrounds; compare the processed preview.'})
    return box

def _scroll(layout):
    """Host tall settings panels in a scrollable container without compressing their controls."""
    from PySide6.QtWidgets import QFrame, QScrollArea
    inner = QWidget()
    inner.setObjectName("ScrollContent")
    layout.setContentsMargins(2, 4, 8, 8)
    layout.setSpacing(14)
    inner.setLayout(layout)
    area = QScrollArea()
    area.setWidget(inner)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    return area

def _cell(val):
    text = '' if val is None else str(val)
    item = QTableWidgetItem(text)
    item.setToolTip(text)
    return item

def _fit_columns(tbl):
    """Configure interactive columns and defer measurement until the table is populated."""
    header = tbl.horizontalHeader()
    header.setMinimumSectionSize(48)
    header.setSectionResizeMode(QHeaderView.Interactive)
    header.setStretchLastSection(True)
    tbl.setWordWrap(False)
    tbl.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)

def _autosize(tbl):
    # Size once per populated table, then clamp non-stretch columns for long names.
    tbl.resizeColumnsToContents()
    for column in range(max(0, tbl.columnCount() - 1)):
        width = tbl.columnWidth(column)
        tbl.setColumnWidth(column, max(48, min(420, width + 12)))

def _card_spin(value=0, what="card"):
    from vh_engine.gui.cardpick import CardPicker
    picker = CardPicker(value, what)
    picker.setAccessibleName(str(what))
    picker.setToolTip('Search by card name or exact game ID. Choose the intended printing.' if what!='donor' else 'Select the donor card with the existing resource to borrow or clone.')
    return picker

def _btn(text, slot, kind=None, tooltip=None):
    from .help_ui import ACTIONS,tip
    button = QPushButton(text)
    button.setAccessibleName(text)
    description=tooltip or ACTIONS.get(text)
    if description:
        tip(button,description)
    if kind is not None:
        button.setObjectName(kind)
    from functools import partial
    button.clicked.connect(partial(_invoke_action, button, slot))
    return button

def _invoke_action(button, action, checked=False):
    try:
        action()
    except VHError as error:
        QMessageBox.warning(button.window(), "Check the input", str(error))

def _row(*widgets):
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    for element in widgets:
        if isinstance(element, int):
            layout.addStretch(max(0, element))
            continue
        layout.addWidget(element)
    return container

def _heading(text, role="Muted"):
    label = QLabel(text)
    label.setObjectName(role)
    label.setWordWrap(True)
    return label

def _form_card(title):
    group = QGroupBox(title)
    form = QFormLayout(group)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(9)
    return group, form

def _editor_panel(left, right, actions=None):
    page = QWidget()
    layout = QHBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    splitter = QSplitter(Qt.Horizontal)
    splitter.setChildrenCollapsible(False)
    rail = QFrame()
    rail.setObjectName("LibraryPanel")
    rail.setLayout(left)
    rail.setMinimumWidth(210)
    details = QWidget()
    editor = QVBoxLayout(details)
    editor.setContentsMargins(0, 0, 0, 0)
    editor.setSpacing(8)
    editor.addWidget(_scroll(right), 1)
    if actions is not None:
        editor.addWidget(actions)
    splitter.addWidget(rail)
    splitter.addWidget(details)
    splitter.setStretchFactor(0, 1)
    splitter.setStretchFactor(1, 3)
    splitter.setSizes([260, 720])
    layout.addWidget(splitter)
    return page

class FilePick(QWidget):
    """Source selection shared by video, model and Spine controls."""
    def __init__(self, caption, filt="", folder=False, allow_folder=False):
        super().__init__()
        self.caption = caption
        self.filt = filt
        self.folder = bool(folder)
        self.allow_folder = bool(allow_folder)
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Choose a folder…" if self.folder else "Choose or paste a path…")
        self.edit.setClearButtonEnabled(True)
        from .help_ui import tip
        tip(self,f'Choose or paste the {caption.lower()} source path. The original source is not edited.')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(_btn("Browse…", self._pick))
        if self.allow_folder and not self.folder:
            layout.addWidget(_btn("Folder…", self._pick_dir))

    def _pick(self):
        from vh_engine.studio.views import picker_directory
        if self.folder:
            self._pick_dir()
            return
        path, _ = QFileDialog.getOpenFileName(self, self.caption, picker_directory(self.text()), self.filt)
        if path:
            self.edit.setText(path)

    def _pick_dir(self):
        from vh_engine.studio.views import picker_directory
        chosen = QFileDialog.getExistingDirectory(self, self.caption, picker_directory(self.text()))
        if chosen:
            self.edit.setText(chosen)

    def text(self):
        return self.edit.text().strip().strip('"')

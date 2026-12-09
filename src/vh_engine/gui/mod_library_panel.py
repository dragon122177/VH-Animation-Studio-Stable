"""Card-first, read-only library browsing; mutations use the existing job dispatcher."""
from PySide6.QtCore import Qt, QSignalBlocker, QSize
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
from vh_engine.ops import mod_library as L
from .widgets import _btn, _heading, _row


def plain_label(text="", role="Muted"):
    label = _heading(text, role)
    label.setTextFormat(Qt.PlainText)
    return label


class LibraryPanel(QWidget):
    """No filesystem writes, no automatic preview decoding, and no live hash scan."""
    def __init__(self, dispatch, save, reload, storage, export_live, import_private, export_private):
        super().__init__()
        self.dispatch = dispatch
        self.rows = []
        self.profile = None
        self.legacy = False
        self.names = {}
        self.recorded = set()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(9)
        self.summary = plain_label("Your saved animation editions", "PanelTitle")
        self.save_button = _btn("+ Save edition", save, "Primary")
        more = _btn("More…", lambda: menu.exec(more.mapToGlobal(more.rect().bottomLeft())))
        menu = QMenu(more)
        for text, fn in (("Export installed mods…", export_live),
                         ("Import private archive…", import_private),
                         ("Export private archive…", export_private),
                         ("Storage & cache…", storage)):
            menu.addAction(text, fn)
        self.legacy_action = menu.addAction("Show older recovery archives")
        self.legacy_action.setCheckable(True)
        def legacy_changed(checked):
            self.legacy = checked
            reload()
        self.legacy_action.toggled.connect(legacy_changed)
        outer.addWidget(_row(self.summary, 1, _btn("Refresh", reload), more, self.save_button))
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        rail = QFrame()
        rail.setObjectName("LibraryPanel")
        rail.setMinimumWidth(200)
        left = QVBoxLayout(rail)
        left.setContentsMargins(10, 10, 10, 10)
        left.addWidget(_heading("CARDS", "Eyebrow"))
        self.card_search = QLineEdit()
        self.card_search.setPlaceholderText("Find card or ID…")
        self.card_search.setClearButtonEnabled(True)
        self.cards = QListWidget()
        self.cards.setObjectName("ModCardRail")
        self.cards.setAccessibleName("Cards with saved editions")
        left.addWidget(self.card_search)
        left.addWidget(self.cards, 1)
        split.addWidget(rail)

        right = QFrame()
        right.setObjectName("LibraryPanel")
        layout = QVBoxLayout(right)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self.heading = plain_label("All editions", "PanelTitle")
        layout.addWidget(self.heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search edition title…")
        self.search.setClearButtonEnabled(True)
        self.category = QComboBox()
        self.collection = QComboBox()
        layout.addWidget(self.search)
        layout.addWidget(_row(self.category, self.collection))
        self.editions = QTableWidget(0, 3)
        self.editions.setObjectName("ModEditions")
        self.editions.setHorizontalHeaderLabels(["Edition title", "Category", "Size"])
        self.editions.verticalHeader().hide()
        self.editions.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.editions.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.editions.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.editions.setAlternatingRowColors(True)
        self.editions.setShowGrid(False)
        self.editions.setWordWrap(False)
        self.editions.verticalHeader().setDefaultSectionSize(40)
        header = self.editions.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.editions.setAccessibleName("Saved editions")
        layout.addWidget(self.editions, 1)
        self.detail_title = plain_label("Select an edition", "PanelTitle")
        self.details = plain_label("Save an installed animation to start your collection.")
        layout.addWidget(self.detail_title)
        layout.addWidget(self.details)
        self.activate = _btn("Activate edition", lambda: self.act("quick"), "Primary")
        self.preview = _btn("Preview", lambda: self.act("preview"))
        self.edit = _btn("Edit details…", lambda: self.act("edit"))
        self.export = _btn("Export ZIP…", lambda: self.act("export"))
        self.review = _btn("Review…", lambda: self.act("activate"))
        self.verify = _btn("Verify installed", lambda: self.act("verify"))
        self.delete = _btn("Delete…", lambda: self.act("delete"), "Danger")
        layout.addWidget(_row(self.activate, self.preview, self.edit, self.export))
        layout.addWidget(_row(self.verify, self.review, 1, self.delete))
        self.note = plain_label("Close Master Duel before activating. Unsaved displaced editions are not backed up.")
        layout.addWidget(self.note)
        split.addWidget(right)
        split.setSizes([240, 680])
        outer.addWidget(split, 1)
        self.card_search.textChanged.connect(self.filter_cards)
        self.cards.currentItemChanged.connect(self.card_changed)
        self.search.textChanged.connect(self.render_editions)
        self.category.currentIndexChanged.connect(self.render_editions)
        self.collection.currentIndexChanged.connect(self.render_editions)
        self.editions.itemSelectionChanged.connect(self.selection_changed)
        self.set_rows([], None)

    def selected_card(self):
        item = self.cards.currentItem()
        return item.data(Qt.UserRole) if item else None

    def selected_rows(self):
        return [self.rows[self.editions.item(index.row(), 0).data(Qt.UserRole)]
                for index in sorted(self.editions.selectionModel().selectedRows(), key=lambda i: i.row())]

    def set_rows(self, rows, profile, names=None, recorded=None):
        same = self.profile == profile
        card = self.selected_card() if same else None
        selected = {str(row["path"]) for row in self.selected_rows()} if same else set()
        self.rows = list(rows)
        self.profile = profile
        self.names = names or {}
        self.recorded = recorded or set()
        if not same:
            with QSignalBlocker(self.card_search), QSignalBlocker(self.search):
                self.card_search.clear()
                self.search.clear()
        with QSignalBlocker(self.cards):
            self.cards.clear()
            item = QListWidgetItem(f"All editions  ·  {len(rows)}")
            item.setData(Qt.UserRole, None)
            item.setSizeHint(QSize(0, 42))
            self.cards.addItem(item)
            target = item
            groups = L.card_groups(rows)
            for group in sorted(groups, key=lambda g: (str(self.names.get(g["id"]) or g["label"]).casefold(), g["id"])):
                cid = group["id"]
                title = str(self.names.get(cid) or group["label"])
                item = QListWidgetItem(f"{title}\nP{cid}  ·  {len(group['editions'])} saved")
                item.setData(Qt.UserRole, cid)
                item.setSizeHint(QSize(0, 56))
                self.cards.addItem(item)
                if cid == card:
                    target = item
            self.cards.setCurrentItem(target)
        with QSignalBlocker(self.cards):
            self.filter_cards()
        self.refresh_filters(reset=not same)
        self.render_editions(preferred=selected)
        readable = sum(1 for r in rows if r["valid"])
        size = sum(r.get("size", 0) for r in rows)
        self.summary.setText(f"{len(groups)} cards  ·  {readable} editions  ·  {size / 1024**2:,.1f} MiB" if profile else "Choose a game installation")
        self.save_button.setEnabled(profile is not None)

    def filter_cards(self, *_):
        query = self.card_search.text().casefold().strip()
        for i in range(self.cards.count()):
            item = self.cards.item(i)
            item.setHidden(i != 0 and query not in item.text().casefold())
        current = self.cards.currentItem()
        if current and current.isHidden():
            self.cards.setCurrentRow(0)

    def base_rows(self):
        card = self.selected_card()
        return [(i, r) for i, r in enumerate(self.rows)
                if card is None or any(c["id"] == card for c in r.get("cards", []))]

    def refresh_filters(self, reset=False):
        candidates = [r for _, r in self.base_rows() if r["valid"]]
        for combo, first, values in (
            (self.category, "All categories", [c for c in L.CATEGORIES if any(r["category"] == c for r in candidates)]),
            (self.collection, "All collections", sorted({r["collection"] for r in candidates}, key=str.casefold))):
            previous = None if reset else combo.currentData()
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem(first, None)
                for value in values:
                    combo.addItem(value or "No collection", value)
                combo.setCurrentIndex(max(0, combo.findData(previous)))

    def card_changed(self, *_):
        self.refresh_filters(reset=True)
        self.render_editions()

    def render_editions(self, *_, preferred=None):
        if preferred is None:
            # Selection model may still refer to previous rows only within set_rows;
            # that method passes the saved paths explicitly.
            preferred = {str(r["path"]) for r in self.selected_rows()}
        query = self.search.text().casefold().strip()
        category, collection = self.category.currentData(), self.collection.currentData()
        card = self.selected_card()
        self.heading.setText("All editions" if card is None else self.cards.currentItem().text().split("\n", 1)[0] + f"  ·  P{card}")
        visible = [(i, r) for i, r in self.base_rows()
                   if query in r.get("title", r["path"].name).casefold()
                   and (category is None or r.get("category") == category)
                   and (collection is None or r.get("collection") == collection)]
        visible.sort(key=lambda pair: (not pair[1]["valid"], pair[1].get("title", pair[1]["path"].name).casefold()))
        from PySide6.QtGui import QColor
        colors = {"SFW": "#9bd9c1", "NSFW": "#e6a8bd", "Alternative": "#b9b7ef", "Experimental": "#e5c78f"}
        with QSignalBlocker(self.editions):
            self.editions.clearContents()
            self.editions.setRowCount(len(visible))
            self.editions.clearSelection()
            for row, (index, edition) in enumerate(visible):
                title = edition.get("title", edition["path"].name)
                tag = edition.get("category", "Unreadable")
                label = title + ("  ·  Pack" if len(edition.get("cards", [])) > 1 else "")
                item = QTableWidgetItem(label)
                item.setData(Qt.UserRole, index)
                item.setToolTip(edition["display"])
                self.editions.setItem(row, 0, item)
                cell = QTableWidgetItem(tag)
                if tag in colors:
                    cell.setForeground(QColor(colors[tag]))
                self.editions.setItem(row, 1, cell)
                self.editions.setItem(row, 2, QTableWidgetItem(f'{edition["size"]/1024**2:,.1f} MiB' if "size" in edition else "—"))
                if str(edition["path"]) in preferred:
                    from PySide6.QtCore import QItemSelectionModel
                    self.editions.selectionModel().select(self.editions.model().index(row, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
            if not self.editions.selectedItems() and visible:
                self.editions.selectRow(0)
        self.selection_changed()

    def selection_changed(self):
        picked = self.selected_rows()
        single = len(picked) == 1 and picked[0]["valid"]
        normal = single and not picked[0]["legacy"]
        for button in (self.preview, self.edit, self.verify, self.review):
            button.setEnabled(single)
        self.activate.setEnabled(normal)
        self.delete.setEnabled(normal)
        self.export.setEnabled(1 <= len(picked) <= 64 and all(r["valid"] for r in picked))
        if not picked:
            self.detail_title.setText("No matching editions")
            self.details.setText("Save an installed animation, choose another card or clear the filters.")
        elif single:
            row = picked[0]
            self.detail_title.setText(row["title"])
            card_text = ", ".join(f'P{c["id"]}' for c in row["cards"])
            state = "Matches recorded history (not live-verified)" if str(row["path"]) in self.recorded else "Use Verify installed to check live files"
            self.details.setText(f'{row["category"]}  ·  {row["collection"] or "No collection"}  ·  {card_text}\n{state}' + ("  ·  Legacy recovery" if row["legacy"] else ""))
        elif len(picked) == 1:
            self.detail_title.setText("Unreadable archive — retained")
            self.details.setText(picked[0]["path"].name)
        else:
            self.detail_title.setText(f"{len(picked)} editions selected")
            self.details.setText("Export selected editions together. Repeated card IDs are blocked by the exporter.")

    def act(self, action):
        picked = self.selected_rows()
        if not picked or not all(r["valid"] for r in picked):
            return
        if action != "export" and len(picked) != 1:
            return
        if action in ("quick", "delete") and picked[0]["legacy"]:
            return
        self.dispatch(action, picked, self.selected_card())

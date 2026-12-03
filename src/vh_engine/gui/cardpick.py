"""VH name and ID selection widget."""
from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import QCompleter, QLineEdit
from vh_engine.studio.selection import explicit_id, normalize
from vh_engine import pick
from vh_engine.errors import Ambiguous, VHError


class CardPicker(QLineEdit):
    def __init__(self, value=0, what='card', parent=None):
        super().__init__(parent)
        self.what, self.db = what, None
        self._model = QStringListModel(self)
        completer = QCompleter(self._model, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.setMaxVisibleItems(15)
        self.setCompleter(completer)
        self.setPlaceholderText(f'Search {what} by name or ID…')
        self.setMinimumWidth(320)
        if value:
            self.setValue(value)

    def _label(self, cid):
        name = self.db.name(cid) if self.db is not None else ''
        return f'{name}  · {cid}' if name else str(cid)

    def set_names(self, db, ids=None):
        selected = self.peek()
        self.db = db
        available = db.names if ids is None else ids
        ordered = sorted(set(available), key=lambda cid: (normalize(db.name(cid)), cid))
        self._model.setStringList([self._label(cid) for cid in ordered if db.name(cid)])
        if selected is not None:
            self.setValue(selected)

    def clear_names(self):
        selected = self.peek()
        self.db = None
        self._model.setStringList([])
        if selected is not None:
            self.setText(str(selected))

    def setValue(self, cid):
        self.setText(self._label(int(cid)))

    def peek(self):
        return explicit_id(self.text())

    def value(self):
        text = self.text().strip()
        direct = self.peek()
        if direct is not None:
            return direct
        if not text:
            raise VHError(f'pick a {self.what} first')
        try:
            cid = pick.card(self.db, text)
        except Ambiguous as exc:
            labels = ', '.join(self._label(cid) for cid in exc.candidates[:8])
            raise VHError(f'Choose an exact result for "{text}": {labels}') from exc
        self.setValue(cid)
        return cid

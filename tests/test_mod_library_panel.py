"""Qt library workflow contracts; no game files or archive writes."""
from pathlib import Path


def test_library_panel_card_first_and_manual_labels(qt_app):
    from PySide6.QtCore import QCoreApplication, QEvent
    from vh_engine.gui.mod_library_panel import LibraryPanel
    calls = []
    noop = lambda: None
    panel = LibraryPanel(lambda action, rows, card: calls.append((action, rows, card)),
                         noop, noop, noop, noop, noop, noop)
    def edition(name, category, card, legacy=False):
        return {"valid": True, "title": name, "category": category, "collection": "",
                "size": 1234, "path": Path(name+".vhmod.zip"), "legacy": legacy,
                "display": name, "cards": [{"id": card, "label": f"Card {card}", "record_id": "x"}]}
    a = edition("Alpha", "SFW", 1)
    b = edition("Beta", "NSFW", 1)
    c = edition("Alpha", "Unclassified", 2)
    c["path"] = Path("other.vhmod.zip")
    try:
        panel.set_rows([a,b,c], "profile")
        assert panel.cards.count() == 3
        panel.cards.setCurrentRow(1)
        assert panel.editions.rowCount() == 2
        assert panel.category.findText("Unclassified") == -1
        panel.category.setCurrentText("NSFW")
        assert panel.selected_rows() == [b]
        panel.activate.click()
        assert calls == [("quick", [b], 1)]
        panel.set_rows([a,b,c], "profile")
        assert panel.selected_rows() == [b]
        panel.cards.setCurrentRow(2)
        assert panel.editions.rowCount() == 1
        assert panel.selected_rows() == [c]
        assert panel.category.findText("NSFW") == -1
        panel.search.setText("no matching title")
        assert not panel.activate.isEnabled()
        assert panel.editions.rowCount() == 0
        panel.set_rows([], None)
        assert not panel.save_button.isEnabled()
    finally:
        panel.close()
        panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qt_app.processEvents()

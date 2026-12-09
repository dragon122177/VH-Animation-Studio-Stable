import pytest


@pytest.fixture
def app(qt_app):
    yield qt_app
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qt_app.processEvents()


def test_contextual_help_and_label(app):
    from PySide6 import QtWidgets
    from vh_engine.gui.help_ui import attach_workspace_help
    widget=QtWidgets.QWidget()
    layout=QtWidgets.QFormLayout(widget)
    widget.cv_entrance_time=QtWidgets.QDoubleSpinBox()
    layout.addRow("Entrance seconds",widget.cv_entrance_time)
    attach_workspace_help(widget)
    assert "duration" in widget.cv_entrance_time.toolTip()
    assert layout.labelForField(widget.cv_entrance_time).toolTip()==widget.cv_entrance_time.toolTip()
    assert widget.cv_entrance_time.accessibleDescription()


def test_combo_tooltip_tracks_selection(app):
    from PySide6 import QtWidgets
    from vh_engine.gui.help_ui import combo_help
    combo=QtWidgets.QComboBox()
    combo.addItem("RGBA32",True)
    combo.addItem("BC7",False)
    combo_help(combo,{True:"Uncompressed",False:"Compressed"})
    assert combo.toolTip()=="Uncompressed"
    combo.setCurrentIndex(1)
    assert combo.toolTip()=="Compressed"


def test_style_and_guide_entries(app):
    from vh_engine.gui.help_ui import FIELDS,ACTIONS,studio_stylesheet
    style=studio_stylesheet()
    assert "QCheckBox::indicator" in style and "22px" in style
    assert "image: url(" in style
    assert FIELDS["Render settings"]["cv_sd_format"][1]
    assert "without" in ACTIONS["Animated preview…"]


def test_live_guide_discovers_new_controls_and_all_options(app):
    from PySide6 import QtWidgets
    from vh_engine.gui.help_ui import guide_entries,tip,combo_help,attach_workspace_help
    window=QtWidgets.QWidget()
    form=QtWidgets.QFormLayout(window)
    new=QtWidgets.QSpinBox()
    tip(new,"A documented future setting.")
    form.addRow("Future setting",new)
    combo=QtWidgets.QComboBox()
    combo.addItem("First","a")
    combo.addItem("Second","b")
    combo_help(combo,{"a":"First choice description.","b":"Second choice description."})
    form.addRow("Future mode",combo)
    attach_workspace_help(window)
    entries=dict(dict(guide_entries(window))["Live workspace controls"])
    assert entries["Future setting"]=="A documented future setting."
    assert entries["Future mode / Second"]=="Second choice description."
    combo.setCurrentIndex(1)
    assert form.labelForField(combo).toolTip()=="Second choice description."


def test_live_guide_preserves_static_reference(app):
    from PySide6 import QtWidgets
    from vh_engine.gui.help_ui import guide_entries
    window=QtWidgets.QWidget()
    groups=dict(guide_entries(window))
    assert "Export Mod ZIP…" in dict(groups["Actions"])

"""Allow mocked bundle tests without UnityPy. Never substitute this in production."""
import sys
from types import SimpleNamespace, ModuleType

# Allow running these tests without UnityPy; actual bundle codecs are intentionally mocked.
try:
    import UnityPy
except ImportError:
    UnityPy = ModuleType('UnityPy')
    UnityPy.load = lambda _: None
    enums = ModuleType('UnityPy.enums')
    enums.TextureFormat = SimpleNamespace(BC7=1, RGBA32=2)
    sys.modules['UnityPy'] = UnityPy
    sys.modules['UnityPy.enums'] = enums



import pytest


@pytest.fixture(scope="session")
def qt_app():
    """One QApplication for all GUI tests; drain deferred deletes before exit."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    yield app
    # Close test windows while the application and Qt wrappers are still alive.
    for widget in app.topLevelWidgets():
        widget.close()
    QThreadPool.globalInstance().waitForDone()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def pytest_collection_modifyitems(items):
    """Partition by actual QApplication fixture dependency, including indirect use.

    Both complementary marker selections run in CI. A normal pytest invocation
    still executes the complete suite.
    """
    for item in items:
        if "qt_app" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.qt_runtime)

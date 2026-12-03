"""Direct graphical entry point with a safe startup diagnostic."""
import sys


def report_startup_error(error):
    message = f"VH could not start: {type(error).__name__}: {error}\nRun VCVH-Setup.bat if dependencies are missing."
    if sys.stderr is not None:
        print(message, file=sys.stderr)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "VH startup", 0x10)
        except (AttributeError, OSError):
            pass


def launch(entry=None):
    try:
        if entry is None:
            from vh_engine.gui.app import main
            entry = main
        return entry()
    except Exception as error:
        report_startup_error(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(launch())

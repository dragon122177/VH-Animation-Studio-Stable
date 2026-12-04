"""Apply approved updates before importing the workspace UI."""
import sys
from pathlib import Path
from vh_engine.bootstrap.updater import safe_path
from vh_engine.bootstrap.restart import launch_lock
from vh_engine.bootstrap.stable_update import apply_pending


def main(wait_for_restart=False):
    root=Path(__file__).resolve().parents[3]
    with launch_lock(root, wait=wait_for_restart):
        applied = 0
        try:
            applied = apply_pending(root)
        except Exception as exc:
            # Never start on a failed rollback. Keep staged data for diagnosis.
            if safe_path(root,'.vh_updates/active.json').exists():
                raise
            print('Update not applied: '+str(exc), file=sys.stderr)
            if sys.platform=='win32':
                import ctypes
                ctypes.windll.user32.MessageBoxW(None,'Update not applied. Existing files retained.\n'+str(exc),'VH',0x30)
        from vh_engine.bootstrap.storage import maintain
        reclaimed=maintain(root,updates=True)
        from vh_engine.gui.app import main as gui
        return gui(storage_locked=True,storage_reclaimed=reclaimed,update_applied=applied)


if __name__=='__main__':
    try:
        restarting = sys.argv[1:] == ['--restart']
        if restarting:
            sys.argv.pop()
        sys.exit(main(wait_for_restart=restarting))
    except Exception as exc:
        if sys.platform=='win32':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,str(exc),'VH startup',0x10)
        raise

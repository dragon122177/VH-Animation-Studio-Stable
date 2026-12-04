"""Apply approved updates before importing the workspace UI."""
import sys
from pathlib import Path
from vh_engine.bootstrap.updater import safe_path
from vh_engine.bootstrap.restart import launch_lock, spawn_restart
from vh_engine.bootstrap.stable_update import apply_pending


def main(wait_for_restart=False, update_applied=0):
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
        if applied:
            # This process imported VH before replacing its source. Start a fresh
            # interpreter rather than mixing cached modules with updated modules.
            spawn_restart(root, applied=applied)
            return 0
        from vh_engine.bootstrap.storage import maintain
        reclaimed=maintain(root,updates=True)
        from vh_engine.gui.app import main as gui
        return gui(storage_locked=True,storage_reclaimed=reclaimed,update_applied=update_applied)


if __name__=='__main__':
    try:
        args = sys.argv[1:]
        restarting = bool(args and args[0] == '--restart')
        applied = 0
        if restarting:
            if len(args) == 2 and args[1].startswith('--applied='):
                applied = int(args[1].split('=', 1)[1])
                if not 0 <= applied <= 600:
                    raise ValueError('Invalid update file count')
            elif len(args) != 1:
                raise ValueError('Invalid restart arguments')
            del sys.argv[1:]
        sys.exit(main(wait_for_restart=restarting, update_applied=applied))
    except Exception as exc:
        if sys.platform=='win32':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,str(exc),'VH startup',0x10)
        raise

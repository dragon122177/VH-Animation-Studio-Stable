"""Restart VH with the same interpreter; wait for its old launcher lock."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import subprocess
import sys
import time

from .updater import lock


def spawn_restart(root, applied=0):
    root = Path(root).resolve()
    if not sys.executable:
        raise RuntimeError('Python interpreter unavailable')
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root / 'src')
    env['PYTHONNOUSERSITE'] = '1'
    command = [sys.executable, '-m', 'vh_engine.bootstrap.launch', '--restart']
    if applied:
        command.append(f'--applied={applied}')
    return subprocess.Popen(
        command,
        cwd=str(root), env=env, close_fds=True,
    )


@contextmanager
def launch_lock(root, wait=False, timeout=30):
    """Retry only lock acquisition, never an exception from update or GUI code."""
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(lock(root))
                break
            except RuntimeError as exc:
                if not wait or str(exc) != 'VH is already running. Close all VH windows.' or time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)
        yield

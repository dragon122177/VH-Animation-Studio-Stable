"""Independent storage and notification primitives for an animation workspace."""
from collections.abc import Callable
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time


def replace_bytes(destination, content):
    """Durably stage bytes beside the destination, then replace it atomically."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=destination.parent, prefix='.vh-write-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        _replace(name, destination)
    finally:
        Path(name).unlink(missing_ok=True)


def _replace(source, destination):
    # Publish the intended digest before atomic replacement during game transactions.
    from vh_engine.history.crash_recovery import record_intent
    record_intent(destination,source)
    for attempt in range(6):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.1 * 2 ** attempt)


def replace_copy(source, destination):
    """Copy in bounded chunks, with atomic publication and preserved metadata."""
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=destination.parent, prefix='.vh-copy-')
    try:
        with os.fdopen(fd, 'wb') as target, source.open('rb') as stream:
            shutil.copyfileobj(stream, target, length=1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
        shutil.copystat(source, name)
        _replace(name, destination)
    finally:
        Path(name).unlink(missing_ok=True)


def backup_name(relative_path):
    """Stable, collision-resistant name for new backups; old names remain readable."""
    return hashlib.sha256(relative_path.encode('utf-8')).hexdigest() + '.bak'


class JsonList:
    """Atomic JSON list persistence. Readers see either the old or new list."""
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        try:
            content = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return []
        if not isinstance(content, list) or any(not isinstance(row, dict) for row in content):
            raise ValueError('Expected a JSON array of objects')
        return content

    def write(self, rows):
        content = json.dumps(list(rows), ensure_ascii=False, indent=2)
        replace_bytes(self.path, (content + '\n').encode('utf-8'))

    @contextmanager
    def exclusive(self):
        """Serialize cooperating writers across threads and processes."""
        guard = self.path.with_name(self.path.name + '.lock')
        guard.parent.mkdir(parents=True, exist_ok=True)
        with guard.open('a+b') as handle:
            if not guard.stat().st_size:
                handle.write(b'0')
                handle.flush()
            handle.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)


class EventBus:
    """Synchronous notification bus with independent, idempotent subscriptions."""
    def __init__(self, logger=None):
        self._guard = threading.RLock()
        self._subscribers = {}
        self._logger = logger or logging.getLogger(__name__)

    def subscribe(self, callback: Callable):
        if not callable(callback):
            raise TypeError('callback must be callable')
        token = object()
        with self._guard:
            self._subscribers[token] = callback

        def unsubscribe():
            with self._guard:
                self._subscribers.pop(token, None)
        return unsubscribe

    def publish(self, *event):
        with self._guard:
            listeners = tuple(self._subscribers.values())
        for callback in listeners:
            try:
                callback(*event)
            except Exception:
                self._logger.debug('Progress listener failed', exc_info=True)

"""VH incremental updater. Standard library only; no package installation."""
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import urllib.request

BASE = 'https://raw.githubusercontent.com/dragon122177/VH-Animation-Studio-Stable/main/'
WORKSPACE = 10
CHANNEL_MANIFEST = 'updates/channel-v1.json'
VERSION_FILE = '.vh_updates/channel-v1-version.json'
PENDING_FILE = '.vh_updates/channel-v1-pending.json'
MANAGED_COMPONENTS = frozenset({
    'src/vh_engine/imaging/motion.py',
    'src/vh_engine/imaging/preview.py',
})
MAX_FILE = 2_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _json(data):
    return json.dumps(data, indent=2, sort_keys=True).encode('utf-8') + b'\n'


def safe_path(root, name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise ValueError('Unsafe path')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or p.as_posix() != name:
        raise ValueError('Unsafe path: '+name)
    target = Path(root).resolve()
    for part in p.parts:
        target = target / part
        if target.is_symlink() or (target.exists() and getattr(target.lstat(), 'st_file_attributes', 0) & 1024):
            raise ValueError('Links/reparse points not allowed: '+name)
    return target


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.vh-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextlib.contextmanager
def lock(root):
    p = safe_path(root, '.vh_updates/lock')
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('a+b') as f:
        if p.stat().st_size == 0:
            f.write(b'0')
            f.flush()
        f.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise RuntimeError('VH is already running. Close all VH windows.') from e
        try:
            yield
        finally:
            f.seek(0)
            if os.name == 'nt':
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def recover(root):
    active = safe_path(root, '.vh_updates/active.json')
    if not active.exists():
        return False
    journal = json.loads(active.read_bytes())
    backup = safe_path(root, journal['backup'])
    for row in journal['files']:
        target = safe_path(root, row['path'])
        if row['old'] is None:
            if target.exists():
                target.unlink()
        else:
            data = safe_path(backup, row['path']).read_bytes()
            if digest(data) != row['old']:
                raise RuntimeError('Backup hash mismatch; manual recovery required')
            atomic(target, data)
    active.unlink()
    return True


def transaction(root, changes, label):
    """Caller holds lock. Back up each file before replacement or explicit deletion."""
    root = Path(root).resolve()
    recover(root)
    folder = safe_path(root, '.vh_updates/history')
    folder.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix=label+'-', dir=folder))
    rows=[]
    for name, data in changes.items():
        target = safe_path(root, name)
        old = target.read_bytes() if target.exists() else None
        if old == data:
            continue
        if old is not None:
            atomic(safe_path(backup, name), old)
        rows.append({'path':name, 'old':None if old is None else digest(old), 'new':None if data is None else digest(data)})
    if not rows:
        return 0
    journal={'backup':backup.relative_to(root).as_posix(), 'files':rows}
    atomic(backup/'journal.json', _json(journal))
    active = safe_path(root, '.vh_updates/active.json')
    atomic(active,_json(journal))
    try:
        for row in rows:
            target = safe_path(root, row['path'])
            data = changes[row['path']]
            if data is None:
                target.unlink(missing_ok=True)
            else:
                atomic(target, data)
        for row in rows:
            target = safe_path(root, row['path'])
            actual = digest(target.read_bytes()) if target.exists() else None
            if actual != row['new']:
                raise RuntimeError('Post-write verification failed')
        active.unlink()
    except BaseException:
        recover(root)
        raise
    # The marker is written only after successful verification and journal removal.
    # A crash before this marker conservatively retains the backup forever.
    try:
        from .storage import mark_completed
        mark_completed(backup)
    except (OSError,ValueError):
        pass
    return len(rows)


def fetch(name):
    if not re.fullmatch(r'[A-Za-z0-9_./-]+',name) or '..' in PurePosixPath(name).parts:
        raise ValueError('Invalid remote path')
    req=urllib.request.Request(BASE+name,headers={'User-Agent':'VH-updater/1','Cache-Control':'no-cache'})
    with urllib.request.urlopen(req,timeout=15) as resp:
        if not resp.geturl().startswith(BASE):
            raise ValueError('Unexpected redirect')
        data=resp.read(MAX_FILE+1)
    if len(data)>MAX_FILE:
        raise ValueError('Download too large')
    return data


def version(root):
    p=safe_path(root, VERSION_FILE)
    return int(json.loads(p.read_bytes())['version']) if p.exists() else 0


def validate(manifest):
    if manifest.get('schema') != 1 or manifest.get('workspace') != WORKSPACE:
        raise ValueError('Incompatible update channel')
    v=manifest.get('version')
    files=manifest.get('files')
    if type(v) is not int or v<1 or not isinstance(files,list) or not 1<=len(files)<=30:
        raise ValueError('Invalid manifest')
    seen=set()
    for row in files:
        name=row['path']
        source=row['source']
        h=row['sha256']
        # Only explicitly supported components may be replaced by this channel.
        if name not in MANAGED_COMPONENTS or name in seen:
            raise ValueError('Unmanaged path: '+name)
        if source != 'studio/' + name or not re.fullmatch(r'[0-9a-f]{64}',h):
            raise ValueError('Invalid update entry')
        if not isinstance(row.get('previous'),list) or not row['previous'] or any(x is not None and not re.fullmatch(r'[0-9a-f]{64}',x) for x in row['previous']):
            raise ValueError('Missing previous hash')
        seen.add(name)
    return manifest


def check(root, get=fetch):
    manifest=validate(json.loads(get(CHANNEL_MANIFEST)))
    if manifest['version']<=version(root):
        return None
    for row in manifest['files']:
        p=safe_path(root,row['path'])
        old=digest(p.read_bytes()) if p.exists() else None
        if old!=row['sha256'] and old not in row['previous']:
            raise ValueError('Local file differs from supported versions: '+row['path'])
    return manifest


def stage(root, manifest, get=fetch):
    manifest=validate(manifest)
    if manifest['version']<=version(root):
        raise ValueError('Update is not newer')
    # Download and verify before publishing the pending manifest; do not touch active code.
    for row in manifest['files']:
        data=get(row['source'])
        if digest(data)!=row['sha256']:
            raise ValueError('Download hash mismatch: '+row['path'])
        compile(data,row['path'],'exec')
        atomic(safe_path(root,'.vh_updates/cache/'+row['sha256']),data)
    atomic(safe_path(root, PENDING_FILE),_json(manifest))


def apply_pending(root):
    recover(root)
    pending=safe_path(root, PENDING_FILE)
    if not pending.exists():
        return 0
    m=validate(json.loads(pending.read_bytes()))
    if m['version']<=version(root):
        pending.unlink()
        return 0
    changes={}
    for row in m['files']:
        p=safe_path(root,row['path'])
        old=digest(p.read_bytes()) if p.exists() else None
        if old==row['sha256']:
            continue
        if old not in row['previous']:
            raise ValueError('Local file changed: '+row['path'])
        data=safe_path(root,'.vh_updates/cache/'+row['sha256']).read_bytes()
        if digest(data)!=row['sha256']:
            raise ValueError('Staged file hash mismatch')
        compile(data,row['path'],'exec')
        changes[row['path']]=data
    changes[VERSION_FILE]=_json({'version':m['version']})
    n=transaction(root,changes,'channel')
    pending.unlink()
    return n-1

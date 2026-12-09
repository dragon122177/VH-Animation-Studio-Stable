"""Conservative, local-only storage maintenance. No game or library deletion.

The launcher owns the updater lock for source-cache maintenance. Preview work
has separate OS leases for its GUI owner and processing child. Unknown legacy
files, failed update journals, models and private backups are never pruned.
"""
import contextlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time

from . import updater as U

log=logging.getLogger("vh_engine")
ROOT=Path(__file__).resolve().parents[3]
PREVIEW=".vh_updates/preview-cache"
MARKER="vh-preview.json"
STALE_SECONDS=3600
KEEP_UPDATES=5
HASH=re.compile(r"[a-f0-9]{64}")
PREVIEW_NAME=re.compile(r"preview-[a-zA-Z0-9_]+")
PREVIEW_FILE=re.compile(r"(?:vh-preview\.json|owner\.lock|worker\.lock|args\.json|result\.pkl|rgba-cache\.json(?:\.part)?|rgba-\d{4}\.bin)")
UPDATE_NAME=re.compile(r"(?:studio|channel)-[a-zA-Z0-9_]+")
COMPLETED="completed.json"


def plain(path, kind=None):
    try:
        st=Path(path).lstat()
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&1024:
        return False
    if kind=="file":
        return stat.S_ISREG(st.st_mode)
    if kind=="dir":
        return stat.S_ISDIR(st.st_mode)
    return stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)


def children(path):
    if not plain(path,"dir"):
        return []
    return list(Path(path).iterdir())


def tree_size(path):
    """Do not follow symlinks, junctions or other reparse points."""
    path=Path(path)
    if plain(path,"file"):
        return path.stat().st_size
    if not plain(path,"dir"):
        return 0
    total=0
    stack=[path]
    while stack:
        for p in children(stack.pop()):
            if plain(p,"file"):
                total+=p.stat().st_size
            elif plain(p,"dir"):
                stack.append(p)
    return total


@contextlib.contextmanager
def lease(path):
    path=Path(path)
    if not plain(path,"file"):
        raise ValueError("Missing or unsafe preview lease")
    with path.open("r+b") as f:
        f.seek(0)
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            yield
        finally:
            f.seek(0)
            if os.name=="nt":
                msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(f,fcntl.LOCK_UN)


def managed(folder,root=ROOT):
    folder=Path(folder)
    parent=U.safe_path(root,PREVIEW)
    if folder.parent.resolve()!=parent or not plain(folder,"dir") or not PREVIEW_NAME.fullmatch(folder.name):
        return False
    marker=folder/MARKER
    if not plain(marker,"file") or marker.stat().st_size>1024:
        return False
    try:
        return json.loads(marker.read_text(encoding="utf-8"))=={"schema":1,"kind":"vh-preview"}
    except (OSError,ValueError):
        return False


class PreviewWork:
    """Keep owner lease until the GUI discards this preview."""
    def __init__(self,root=ROOT):
        parent=U.safe_path(root,PREVIEW)
        parent.mkdir(parents=True,exist_ok=True)
        self.root=root
        folder=Path(tempfile.mkdtemp(prefix="preview-",dir=parent))
        self.name=str(folder)
        self._owner=None
        try:
            for name in ("owner.lock","worker.lock"):
                (folder/name).write_bytes(b"0")
            owner=lease(folder/"owner.lock")
            owner.__enter__()
            self._owner=owner
            (folder/MARKER).write_text(json.dumps({"schema":1,"kind":"vh-preview"}),encoding="utf-8")
        except BaseException:
            self.cleanup()
            raise

    def cleanup(self):
        if self._owner is not None:
            self._owner.__exit__(None,None,None)
            self._owner=None
        folder=Path(self.name)
        if folder.exists():
            try:
                discard_preview(folder,self.root)
            except (OSError,ValueError) as exc:
                log.info("Preview cleanup deferred: %s",exc)


def worker_lease(folder):
    """Legacy or standalone worker calls may still use a temporary folder."""
    if managed(folder):
        return lease(Path(folder)/"worker.lock")
    return contextlib.nullcontext()


def discard_preview(folder,root=ROOT,age=0,now=None):
    folder=Path(folder)
    if not managed(folder,root):
        return 0
    entries=children(folder)
    if any(not plain(p,"file") or not PREVIEW_FILE.fullmatch(p.name) for p in entries):
        return 0
    if age and (time.time() if now is None else now)-max(p.stat().st_mtime for p in entries)<age:
        return 0
    # Both leases must be free. Windows requires closing handles before unlink.
    # An active owner cannot launch a new child while we acquire its lease.
    with lease(folder/"owner.lock"),lease(folder/"worker.lock"):
        size=sum(p.stat().st_size for p in entries)
    shutil.rmtree(folder)
    return size


def cleanup_previews(root=ROOT,now=None):
    total=0
    parent=U.safe_path(root,PREVIEW)
    for p in children(parent):
        try:
            total+=discard_preview(p,root,STALE_SECONDS,now)
        except (OSError,ValueError) as exc:
            log.debug("Preview retained: %s",exc)
    return total


def pending(root):
    from .stable_update import PENDING
    return any(U.safe_path(root,name).exists() for name in
               (".vh_updates/active.json",PENDING,U.PENDING_FILE))


def mark_completed(backup):
    journal=Path(backup)/"journal.json"
    U.atomic(Path(backup)/COMPLETED,U._json({"schema":1,"journal":U.digest(journal.read_bytes())}))


def completed_backup(root,folder):
    """Require a commit marker, matching journal and exclusively managed paths."""
    from .stable_update import allowed
    folder=Path(folder)
    if not plain(folder,"dir") or not UPDATE_NAME.fullmatch(folder.name):
        return None
    try:
        jp,cp=folder/"journal.json",folder/COMPLETED
        if not plain(jp,"file") or not plain(cp,"file") or jp.stat().st_size>2_000_000 or cp.stat().st_size>1024:
            return None
        raw=jp.read_bytes()
        if json.loads(cp.read_bytes())!={"schema":1,"journal":U.digest(raw)}:
            return None
        journal=json.loads(raw)
        if journal["backup"]!=folder.relative_to(Path(root).resolve()).as_posix():
            return None
        expected={"journal.json",COMPLETED}
        dirs=set()
        for row in journal["files"]:
            name=row["path"]
            if not (allowed(name) or name==U.VERSION_FILE):
                return None
            if row["old"] is not None:
                path=U.safe_path(folder,name)
                if not plain(path,"file") or not HASH.fullmatch(row["old"]) or U.digest(path.read_bytes())!=row["old"]:
                    return None
                expected.add(name)
                dirs.update(p.as_posix() for p in Path(name).parents if p.as_posix()!=".")
        stack=[folder]
        while stack:
            for p in children(stack.pop()):
                rel=p.relative_to(folder).as_posix()
                if plain(p,"dir") and rel in dirs:
                    stack.append(p)
                elif not plain(p,"file") or rel not in expected:
                    return None
        return cp.stat().st_mtime
    except (OSError,ValueError,TypeError,KeyError):
        return None


def cleanup_updates(root=ROOT):
    """Call only with the updater's process-wide root lock held."""
    if pending(root):
        return 0
    total=0
    for p in children(U.safe_path(root,".vh_updates/cache")):
        if plain(p,"file") and HASH.fullmatch(p.name):
            size=p.stat().st_size
            p.unlink()
            total+=size
    history=U.safe_path(root,".vh_updates/history")
    successful=[]
    for p in children(history):
        stamp=completed_backup(root,p)
        if stamp is not None:
            successful.append((stamp,p))
    for _,p in sorted(successful,reverse=True)[KEEP_UPDATES:]:
        size=tree_size(p)
        shutil.rmtree(p)
        total+=size
    return total


def maintain(root=ROOT,updates=False):
    """Best effort: maintenance must never prevent the editor from starting."""
    total=0
    for fn in ([cleanup_previews,cleanup_updates] if updates else [cleanup_previews]):
        try:
            total+=fn(root)
        except (OSError,ValueError,RuntimeError) as exc:
            log.warning("Storage maintenance deferred: %s",exc)
    return total


def report(root=ROOT):
    from vh_engine.installation.settings import history_home
    categories={
        "Managed preview cache": U.safe_path(root,PREVIEW),
        "Update downloads": U.safe_path(root,".vh_updates/cache"),
        "Program update backups": U.safe_path(root,".vh_updates/history"),
        "Local AI models (protected)": Path(root)/"models",
        "Personal library / backups (protected)": history_home(),
    }
    rows=[]
    for name,path in categories.items():
        try:
            rows.append((name,tree_size(path),str(path)))
        except OSError:
            rows.append((name,None,str(path)))
    home = history_home()
    # These are breakdowns of the protected personal data total, not additional
    # storage. Only recognized profile folders and ordinary files are read.
    for profile in children(home):
        if not plain(profile, "dir") or not plain(profile / "journal.json", "file"):
            continue
        for label, sub in (("Saved mods", "mod-library"), ("Previous variants", "private-versions"),
                           ("Original backups", "backups"), ("Source media", "library"),
                           ("Import recovery", "import-recovery")):
            path = profile / sub
            try:
                rows.append((f"  {profile.name} / {label} (included above)", tree_size(path), str(path)))
            except OSError:
                rows.append((f"  {profile.name} / {label} (included above)", None, str(path)))
    legacy=0
    try:
        for p in children(Path(tempfile.gettempdir())):
            if p.name.startswith("vh-preview-") and plain(p,"dir"):
                legacy+=tree_size(p)
    except OSError:
        legacy=None
    rows.append(("Legacy temporary previews (unverified, retained)",legacy,str(tempfile.gettempdir())))
    return rows

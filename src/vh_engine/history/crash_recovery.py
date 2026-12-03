"""Durable undo intent log for staged game/history transactions.

An interrupted transaction blocks new writes. Explicit recovery is permitted
only for the same installation/profile and bytes matching old or intended
hashes. Unknown external changes are never silently overwritten.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from vh_engine.errors import VHError

ACTIVE=ContextVar("vh_active_recovery",default=None)
MARKER="intent.json"
PREFIX="vh-crash-tx-"
HEX=re.compile(r"[0-9a-f]{64}")


def digest(path):
    p=Path(path)
    if p.is_symlink() or (p.exists() and not p.is_file()):
        raise VHError("Unsafe recovery file: "+str(p))
    if not p.exists():
        return None
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def roots(ctx):
    return {"game":Path(ctx.game.root).resolve(),"history":Path(ctx.journal.folder).resolve()}


def safe(root,relative):
    from vh_engine.bootstrap.updater import safe_path
    try:
        return safe_path(root,relative)
    except ValueError as exc:
        raise VHError("Unsafe recovery target: "+str(relative)) from exc


def locate(ctx,path):
    p=Path(os.path.abspath(path))
    for kind,root in roots(ctx).items():
        try:
            rel=p.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel=="." or (kind=="history" and (rel.startswith(PREFIX) or rel=="vh-operation.lock")):
            break
        return kind,rel,safe(root,rel)
    raise VHError("Recovery target outside selected game/history: "+str(p))


def persist(folder,data):
    from vh_engine.studio.services import replace_bytes
    replace_bytes(folder/MARKER,(json.dumps(data,sort_keys=True,indent=2)+"\n").encode())


def pending(ctx):
    home=Path(ctx.journal.folder)
    if not home.is_dir():
        return []
    out=[]
    for folder in sorted(home.glob(PREFIX+"*")):
        if folder.is_symlink() or not folder.is_dir():
            raise VHError("Unexpected recovery folder: "+str(folder))
        marker=folder/MARKER
        if marker.is_symlink():
            raise VHError("Unsafe interrupted-operation marker")
        if not marker.exists():
            # No published intent means no game writes have started.
            continue
        try:
            data=json.loads(marker.read_text(encoding="utf-8"))
        except (OSError,ValueError) as exc:
            raise VHError("Unreadable interrupted-operation journal: "+str(marker)) from exc
        if data.get("state")!="done":
            out.append(folder)
    return out


def guard(ctx):
    active=ACTIVE.get()
    if active is not None and active[0].parent.resolve()==Path(ctx.journal.folder).resolve():
        return
    if pending(ctx):
        raise VHError("Interrupted VH operation detected. Use Recover interrupted operation before modifying game files.")


def record_intent(destination,staged=None):
    active=ACTIVE.get()
    if active is None:
        return
    folder,data,mapping=active
    key=Path(os.path.abspath(destination))
    row=mapping.get(key)
    if row is None:
        return
    value=digest(staged) if staged is not None else None
    current=digest(key)
    if current not in row["known"]:
        raise VHError("Target changed outside this transaction: "+str(key))
    if value not in row["known"]:
        row["known"].append(value)
        persist(folder,data)


def validated(ctx,folder,data):
    if data.get("schema")!=1 or data.get("state")!="active":
        raise VHError("Invalid interrupted-operation state.")
    if data.get("roots")!={k:str(v) for k,v in roots(ctx).items()}:
        raise VHError("The interrupted operation belongs to a different LocalData profile. Recovery blocked.")
    rows=data.get("rows")
    if not isinstance(rows,list) or len(rows)>20000:
        raise VHError("Invalid recovery targets.")
    output=[]
    seen=set()
    for i,row in enumerate(rows):
        if row["kind"] not in roots(ctx):
            raise VHError("Invalid recovery namespace.")
        path=safe(roots(ctx)[row["kind"]],row["relative"])
        kind,rel,path=locate(ctx,path)
        if kind!=row["kind"] or rel!=row["relative"] or path in seen:
            raise VHError("Ambiguous recovery target.")
        seen.add(path)
        before=row["before"]
        known=row["known"]
        if not isinstance(known,list) or before not in known or any(v is not None and (not isinstance(v,str) or not HEX.fullmatch(v)) for v in known):
            raise VHError("Invalid recovery checksums.")
        backup=safe(folder,f"{i}.bak") if before is not None else None
        if backup is not None and digest(backup)!=before:
            raise VHError("Recovery backup checksum mismatch: "+str(backup))
        current=digest(path)
        if current not in known:
            raise VHError("External or unknown change detected; no recovery files overwritten: "+str(path))
        output.append((path,backup,before,tuple(known)))
    return output


def restore(ctx,folder,data):
    from vh_engine.studio.services import replace_copy
    rows=validated(ctx,folder,data) # Verify every target before the first write.
    for path,backup,before,known in reversed(rows):
        current=digest(path)
        if current not in known:
            raise VHError("Resource changed during recovery: "+str(path))
        if current==before:
            continue
        if backup is None:
            path.unlink(missing_ok=True)
        else:
            replace_copy(backup,path)
        if digest(path)!=before:
            raise VHError("Recovery post-write verification failed: "+str(path))
    data["state"]="done"
    persist(folder,data)
    shutil.rmtree(folder,ignore_errors=True)


@contextmanager
def protected(ctx,targets):
    from vh_engine.studio.services import replace_copy
    guard(ctx)
    home=Path(ctx.journal.folder).resolve()
    home.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix=PREFIX,dir=home))
    data={"schema":1,"state":"active","roots":{k:str(v) for k,v in roots(ctx).items()},"rows":[]}
    mapping={}
    published=False
    try:
        for target in targets:
            kind,rel,path=locate(ctx,target)
            if path in mapping:
                continue
            before=digest(path)
            if before is not None:
                backup=folder/f"{len(mapping)}.bak"
                replace_copy(path,backup)
                if digest(backup)!=before or digest(path)!=before:
                    raise VHError("Resource changed while snapshotting: "+str(path))
            row={"kind":kind,"relative":rel,"before":before,"known":[before]}
            data["rows"].append(row)
            mapping[path]=row
        persist(folder,data)
        published=True
        token=ACTIVE.set((folder,data,mapping))
        try:
            yield
        except BaseException:
            ACTIVE.reset(token)
            restore(ctx,folder,data)
            raise
        else:
            ACTIVE.reset(token)
            # Verify all targets were changed only through recorded intents.
            validated(ctx,folder,data)
            data["state"]="done"
            persist(folder,data)
            shutil.rmtree(folder,ignore_errors=True)
    finally:
        if not published:
            shutil.rmtree(folder,ignore_errors=True)


def recover(ctx):
    """Explicitly roll back interrupted work; never run while the game is open."""
    from vh_engine.installation.settings import read_only
    from vh_engine.core.game import ensure_closed
    from vh_engine.studio.services import JsonList
    if ctx.dry_run or read_only():
        raise VHError("Disable dry-run/read-only before recovery.")
    ensure_closed()
    with JsonList(Path(ctx.journal.folder)/"vh-operation").exclusive():
        ensure_closed()
        folders=pending(ctx)
        if len(folders)>1:
            raise VHError("Multiple interrupted operations; manual review required.")
        if not folders:
            return 0
        folder=folders[0]
        data=json.loads((folder/MARKER).read_text(encoding="utf-8"))
        restore(ctx,folder,data)
        return 1

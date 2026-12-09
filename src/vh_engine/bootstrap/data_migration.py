"""Offline migration of existing VH personal data into its installation folder.

Never merge different trees, delete the legacy source, or switch on partial copy.
All VH instances/CLI jobs using the source must be stopped before running.
"""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

from vh_engine.bootstrap import storage
from vh_engine.bootstrap.updater import lock, safe_path, atomic
from vh_engine.errors import VHError
from vh_engine.installation import settings
from vh_engine.history.crash_recovery import PREFIX


def _snapshot(folder):
    folder = Path(folder)
    if not storage.plain(folder, "dir"):
        raise VHError("Data root missing or unsafe: " + str(folder))
    result = {}
    stack = [folder]
    while stack:
        parent = stack.pop()
        for path in sorted(parent.iterdir()):
            rel = path.relative_to(folder).as_posix()
            if path.name.startswith(PREFIX):
                raise VHError("Resolve interrupted operations before migration: " + rel)
            if storage.plain(path, "dir"):
                result[rel] = ("dir",)
                stack.append(path)
            elif storage.plain(path, "file"):
                h = hashlib.sha256()
                size = 0
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        h.update(block)
                        size += len(block)
                result[rel] = ("file", size, h.hexdigest())
            else:
                raise VHError("Unsafe link or special file: " + rel)
    return result


def _copy(source, target, manifest):
    for rel, info in sorted(manifest.items()):
        src = safe_path(source, rel)
        dst = safe_path(target, rel)
        if info[0] == "dir":
            dst.mkdir(parents=True, exist_ok=True)
        else:
            if not storage.plain(src, "file"):
                raise VHError("Source changed during migration: " + rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            with src.open("rb") as incoming, dst.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing, length=1024 * 1024)
                outgoing.flush()
                os.fsync(outgoing.fileno())


def migrate(root=None):
    """Run offline, under the installation launcher lock; retain legacy bytes."""
    root = Path(root or settings.installation_root()).resolve()
    with lock(root):
        if settings.read_only():
            raise VHError("Disable VH read-only mode before migration.")
        if settings.setting("VH_HOME"):
            raise VHError("Explicit VH_HOME is configured. Migration of custom roots requires manual review; no files changed.")
        source = settings.history_home().absolute()
        target = safe_path(root, "data")
        marker = safe_path(root, "VH-PORTABLE")
        if source == target:
            return {"status": "already-local", "source": str(source), "target": str(target), "bytes": 0}
        if source.resolve() != source or not storage.plain(source, "dir"):
            raise VHError("Source root is missing or linked.")
        if source.is_relative_to(target) or target.is_relative_to(source) or source.is_relative_to(root):
            raise VHError("Overlapping or unexpected migration roots.")
        if marker.exists():
            raise VHError("Portable marker already exists; review the selected data root.")
        original = _snapshot(source)
        size = sum(info[1] for info in original.values() if info[0] == "file")
        if target.exists():
            # A crash after publication but before the marker can be retried
            # only when every destination byte still equals the legacy tree.
            if _snapshot(target) != original:
                raise VHError("Local data already differs. No automatic merge or overwrite.")
        else:
            if shutil.disk_usage(root).free < size:
                raise VHError("Insufficient disk space for a verified copy.")
            stage = Path(tempfile.mkdtemp(prefix="migration-", dir=safe_path(root, ".vh_updates")))
            try:
                _copy(source, stage, original)
                if _snapshot(stage) != original or _snapshot(source) != original:
                    raise VHError("Migration verification failed; original retained.")
                if target.exists():
                    raise VHError("Local data appeared during migration; retry.")
                os.rename(stage, target)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        if _snapshot(target) != original or _snapshot(source) != original:
            raise VHError("Source or destination changed; portable mode not enabled.")
        atomic(marker, b"VH portable data\n")
        return {"status": "migrated", "source": str(source), "target": str(target), "bytes": size}


def main():
    import json
    import sys
    try:
        result = migrate()
    except (VHError, OSError, ValueError, RuntimeError) as exc:
        print("Migration blocked: " + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Legacy data retained. Verify VH before removing any old copy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

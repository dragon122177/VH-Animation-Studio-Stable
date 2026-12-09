"""Local archive library. Existing private archives remain the source of truth."""
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from vh_engine.bootstrap.storage import children, plain
from vh_engine.ops import private_archive as P
from vh_engine.errors import VHError


def destination(journal, create=False):
    folder = P._safe(journal.folder, "mod-library")
    if folder.exists() and not plain(folder, "dir"):
        raise VHError("Unsafe mod library folder.")
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def entries(journal):
    """Read bounded metadata only. Activation still performs full validation."""
    result = []
    for key, label in (("mod-library", "Saved"), ("private-versions", "Previous")):
        folder = P._safe(journal.folder, key)
        for path in sorted(children(folder)):
            if not path.name.endswith(P.SUFFIX) or not plain(path, "file"):
                continue
            try:
                with ZipFile(path) as z:
                    records, _, _ = P._load(z)
                    import json
                    doc = json.loads(z.read("private.json"))
                    labels = doc.get("labels", {})
                    if not isinstance(labels, dict):
                        raise ValueError("Invalid archive labels")
                    title = str(doc.get("name") or path.name)
                    cards = ", ".join(f'P{r.card} {str(labels.get(str(r.card), ""))[:120]}' for r in records)
                    result.append({"path": path, "valid": True,
                                   "display": f"{title[:100]} | {label} | {cards}"})
            except (VHError, OSError, ValueError, TypeError, KeyError, BadZipFile, RuntimeError):
                result.append({"path": path, "valid": False,
                               "display": f"{path.name} | Unreadable — retained"})
    return result

"""Local archive library. Existing private archives remain the source of truth."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from contextlib import nullcontext
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED

from vh_engine import progress
from vh_engine.ops import mod_export as E
from vh_engine.studio.services import replace_bytes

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


def entries(journal, include_legacy=False):
    """Browse explicitly saved editions; legacy automatic copies are opt-in."""
    result = []
    folders = [("mod-library", "Saved")]
    if include_legacy:
        folders.append(("private-versions", "Legacy recovery"))
    for key, label in folders:
        folder = P._safe(journal.folder, key)
        for path in sorted(children(folder)):
            if not path.name.endswith(P.SUFFIX) or not plain(path, "file"):
                continue
            try:
                with ZipFile(path) as z:
                    records, _, _ = P._load(z)
                    doc = json.loads(z.read("private.json"))
                    labels = doc.get("labels", {})
                    if not isinstance(labels, dict):
                        raise ValueError("Invalid archive labels")
                    title = str(doc.get("name") or path.name)
                    meta = _metadata(path)
                    title = meta.get("title", title)
                    category = meta.get("category", "Unclassified")
                    cards = ", ".join(f'P{r.card} {str(labels.get(str(r.card), ""))[:120]}' for r in records)
                    result.append({"path": path, "valid": True,
                                   "display": f"{title[:100]} | {category} | {label} | {cards}", "title": title, "category": category,
                                   "cards": [{"id": r.card, "label": str(labels.get(str(r.card), r.card))} for r in records]})
            except (VHError, OSError, ValueError, TypeError, KeyError, BadZipFile, RuntimeError):
                result.append({"path": path, "valid": False,
                               "display": f"{path.name} | Unreadable — retained"})
    return result


def save(ctx, record_ids, name, labels=None):
    """Use the established private archive writer and worker's dry-run context."""
    ctx.guard()
    folder = destination(ctx.journal, create=not ctx.dry_run)
    # The archive writer needs an existing directory even for a dry run.
    if ctx.dry_run and not folder.is_dir():
        folder = ctx.journal.folder
    return P.export_private(ctx, record_ids, folder, name, labels=labels)


CATEGORIES = ("Unclassified", "SFW", "NSFW", "Alternative", "Experimental")


def _member(journal, archive):
    path = Path(archive).absolute()
    allowed = [P._safe(journal.folder, name) for name in ("mod-library", "private-versions")]
    if (path.parent not in allowed or path.resolve() != path or
            not path.name.endswith(P.SUFFIX) or not plain(path, "file")):
        raise VHError("Select an existing local library archive.")
    return path


def _sidecar(path):
    return path.with_name(path.name + ".meta.json")


def _metadata(path):
    meta = _sidecar(path)
    if not meta.exists() and not meta.is_symlink():
        return {}
    if not plain(meta, "file") or meta.stat().st_size > 8192:
        raise VHError("Unsafe variant metadata.")
    data = json.loads(meta.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("category") not in CATEGORIES or
            not isinstance(data.get("title"), str) or E._name(data["title"]) != data["title"]):
        raise VHError("Invalid variant metadata.")
    return data


def edit(ctx, archive, title, category):
    """Change local display metadata without rewriting multi-GB archives."""
    ctx.guard()
    path = _member(ctx.journal, archive)
    title = E._name(title)
    if category not in CATEGORIES:
        raise VHError("Invalid variant category.")
    _metadata(path)
    with ZipFile(path) as z:
        P._load(z)
    if not ctx.dry_run:
        replace_bytes(_sidecar(path), json.dumps({"title": title, "category": category},
                      ensure_ascii=False).encode("utf-8"))
    return title


def installed_status(ctx, archive):
    """Explicit live verification, not a scan on every library refresh."""
    path = _member(ctx.journal, archive)
    history = ctx.journal.load()
    registered = E._registered(ctx)
    with ZipFile(path) as z:
        records, _, files = P._load(z)
        labels = json.loads(z.read("private.json")).get("labels", {})
        rows = []
        for record in records:
            matching = all(P._hashes(P._safe(ctx.game.root, rel))[1] == files["current/"+rel]["sha256"]
                           if plain(P._safe(ctx.game.root, rel), "file") else False
                           for rel in record.modified)
            owned = any(r.card == record.card and r.meta.get("sha") == record.meta.get("sha")
                        and r.meta.get("group") in (None, getattr(ctx.game, "group", None)) for r in history)
            state = ("Installed / registered" if owned else "Matching files / unregistered") if matching and record.card in registered else "Not active or incomplete"
            rows.append({"card": record.card, "label": str(labels.get(str(record.card), record.card)), "status": state})
        return rows


def export_saved(ctx, archive, out, name, message=None, include_manifest=False):
    """Produce the normal public ZIP from verified archive bytes; never install."""
    ctx.guard()
    path = _member(ctx.journal, archive)
    name = E._name(name)
    out = Path(out).resolve()
    if not out.is_dir() or out.is_relative_to(ctx.game.root.resolve()):
        raise VHError("Choose an existing export folder outside game resources.")
    dst = out / (name + ".zip")
    if dst.exists():
        raise VHError("Export already exists. Choose another name.")
    if type(include_manifest) is not bool:
        raise VHError("Invalid manifest option.")
    tmp = None
    reserved = False
    try:
        with ZipFile(path) as source:
            records, required, files = P._load(source)
            labels = json.loads(source.read("private.json")).get("labels", {})
            if not isinstance(labels, dict):
                raise VHError("Invalid archive labels.")
            manifest = {"format": "vh-direct-mod-1", "name": name,
                        "animations": [{"id": r.card, "name": str(labels.get(str(r.card), r.card))} for r in records], "files": []}
            instructions = E._installation_text(name, manifest["animations"], message, include_manifest)
            current = {"current/"+rel: (r.card, rel, old, r.meta["sha"][rel])
                       for r in records for rel, old in P._originals(r).items()}
            if not ctx.dry_run:
                with tempfile.NamedTemporaryFile(dir=out, prefix=".vh-export-", suffix=".tmp", delete=False) as f:
                    tmp = Path(f.name)
            with (ZipFile(tmp, "w", ZIP_DEFLATED, compresslevel=3) if tmp else nullcontext(None)) as target:
                for i, (member, (sha1, sha256)) in enumerate(sorted(required.items()), 1):
                    row = current.get(member)
                    h1, h2, size = hashlib.sha1(), hashlib.sha256(), 0
                    output = target.open("0000/"+row[1], "w", force_zip64=True) if target is not None and row else nullcontext(None)
                    with source.open(member) as incoming, output as outgoing:
                        for block in iter(lambda: incoming.read(1024*1024), b""):
                            size += len(block)
                            if size > files[member]["size"]:
                                raise VHError("Archive size mismatch: "+member)
                            h1.update(block)
                            h2.update(block)
                            if outgoing is not None:
                                outgoing.write(block)
                    digest = h2.hexdigest()
                    if (size != files[member]["size"] or digest != files[member]["sha256"] or
                            (sha1 and h1.hexdigest()[:16] != sha1) or (sha256 and digest != sha256)):
                        raise VHError("Archive checksum mismatch: "+member)
                    if row:
                        card, rel, old, new = row
                        manifest["files"].append({"path":"0000/"+rel, "animation_id":card,
                                                  "original_sha1_16":old, "modified_sha1_16":new, "sha256":digest})
                    progress.tick("Verifying saved archive", i, len(required))
                if target is not None:
                    if include_manifest:
                        target.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
                    target.writestr("Installation.txt", instructions.encode("utf-8"))
        ctx.guard()
        if ctx.dry_run:
            return None
        fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        reserved = True
        os.close(fd)
        os.replace(tmp, dst)
        reserved = False
        return dst
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        if reserved:
            dst.unlink(missing_ok=True)


def preview_saved(ctx, archive, card, quality="HighEnd_HD"):
    """Read verified archived bundles through the existing preview decoder.

    No game reads, extraction folders, thumbnails or saved preview cache.
    Only the requested animation is decoded; original and recipe bytes are
    not needed for playback.
    """
    from vh_engine.core.crc import get_crc
    from vh_engine.ops import cutin as C
    from vh_engine.ops.video.installed_preview import sequence_from_reader
    if quality not in C.QUALITIES:
        raise VHError("Unknown animation quality.")
    path = _member(ctx.journal, archive)
    with ZipFile(path) as z:
        records, _, files = P._load(z)
        record = next((r for r in records if r.card == int(card)), None)
        if record is None:
            raise VHError("Card is not in the selected archive.")
        mapping = {}
        for logical in record.meta["original_hashes"]:
            h = get_crc(logical)
            mapping[logical] = "current/"+h[:2]+"/"+h
        def read(logical):
            if logical not in mapping:
                raise VHError("Missing archived animation resource: "+logical)
            member = mapping[logical]
            entry = files[member]
            # Bound single-bundle allocation before UnityPy decoding.
            if entry["size"] > 1024**3:
                raise VHError("Bundle too large for in-memory preview.")
            data = z.read(member)
            rel = member[len("current/"):]
            if (len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"] or
                    hashlib.sha1(data).hexdigest()[:16] != record.meta["sha"][rel]):
                raise VHError("Archive checksum mismatch: "+member)
            return data
        result = sequence_from_reader(int(card), quality, mapping, read)
        result["source"] = "archive"
        result["note"] = "Saved archive preview. No game files changed. "+(result.get("note") or "Unity camera, shaders and bone motion are not simulated.")
        return result

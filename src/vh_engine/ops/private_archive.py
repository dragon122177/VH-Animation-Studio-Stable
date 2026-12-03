"""Personal native-animation archives; never part of public mod ZIPs."""
from dataclasses import asdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

from vh_engine import progress
from vh_engine.core.crc import get_crc
from vh_engine.core.journal import HistoryCodec
from vh_engine.errors import VHError
from vh_engine.history.transactions import execute, fingerprint
from vh_engine.ops import mod_export as E
from vh_engine.studio.services import backup_name

FORMAT = "vh-private-animation-1"
SUFFIX = ".vhmod.zip"
MAX_BYTES = 64 * 1024**3
MAX_MEMBER = 8 * 1024**3
MAX_MANIFEST = 16 * 1024**2
MAX_ENTRIES = 10000


def _hashes(path):
    a, b = hashlib.sha1(), hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            a.update(chunk)
            b.update(chunk)
    return a.hexdigest()[:16], b.hexdigest()


def _safe(root, rel):
    root = Path(root).resolve()
    p = root.joinpath(*rel.split("/"))
    if p.resolve() != p or not p.is_relative_to(root):
        raise VHError("Unsafe archive or installation path: " + rel)
    return p


def _originals(record):
    from vh_engine.ops.cutin import base
    if (record.op != "cutin.video" or not record.meta.get("native_video") or
        not record.modified or record.created or record.catalog or record.cutin_mrks or
        record.runfx_added or record.runfx_removed):
        raise VHError("Only independent native animation replacements are supported.")
    if not re.fullmatch(r"[0-9a-f]{12}", record.id) or record.card <= 0:
        raise VHError("Invalid operation identity.")
    originals = record.meta.get("original_hashes")
    modified = record.meta.get("sha")
    if not isinstance(originals, dict) or not isinstance(modified, dict):
        raise VHError("Missing resource checksums.")
    expected = {}
    for logical, digest in originals.items():
        if (not isinstance(logical, str) or not logical.startswith(base(record.card)+"/") or
            ".." in logical.split("/") or "\\" in logical or
            not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{16}",digest)):
            raise VHError("Invalid logical animation resource.")
        h = get_crc(logical)
        rel = f"{h[:2]}/{h}"
        if rel in expected:
            raise VHError("Duplicate logical resource.")
        expected[rel] = digest
    if set(expected) != set(record.modified) or set(expected) != set(modified):
        raise VHError("Incomplete native resource map.")
    for rel in expected:
        if (not isinstance(modified[rel],str) or not re.fullmatch(r"[0-9a-f]{16}",modified[rel])):
            raise VHError("Invalid modified checksum.")
    return expected


def _recipe_assets(record):
    recipe = record.meta.get("recipe")
    if recipe is None:
        return {}
    if not isinstance(recipe,dict) or not isinstance(recipe.get("settings"),dict):
        raise VHError("Invalid saved source recipe.")
    settings = recipe["settings"]
    allowed = {"n","cell","duration","size","mode","sharp","pop","offset_y","sd_scale","key_options","motion_options","lossless","sd_lossless","matte_options","reuse_exact_frames","reuse_static_regions"}
    if set(settings) - allowed:
        raise VHError("Unexpected saved source settings.")
    if type(settings.get("offset_y",0)) is not int or not -50<=settings.get("offset_y",0)<=50:
        raise VHError("Invalid saved vertical position.")
    if "sd_lossless" in settings and settings["sd_lossless"] is not None and type(settings["sd_lossless"]) is not bool:
        raise VHError("Invalid saved SD texture format.")
    if type(settings.get("reuse_static_regions",True)) is not bool:
        raise VHError("Invalid saved static region reuse option.")
    if type(settings.get("reuse_exact_frames",True)) is not bool:
        raise VHError("Invalid saved exact frame reuse option.")
    if settings.get("matte_options") is not None:
        from vh_engine.imaging.matting import validate
        validate(settings["matte_options"])
        if settings.get("mode") != "matte":
            raise VHError("Saved AI matte settings require Subject cut-out mode.")
    assets = {}
    def add(rel, digest):
        if (not isinstance(rel,str) or not isinstance(digest,str) or
            not re.fullmatch(r"[0-9a-f]{64}",digest) or
            not re.fullmatch(r"library/"+str(record.card)+r"/"+digest+r"\.[a-z0-9]{1,12}",rel)):
            raise VHError("Invalid saved source path or hash. Link the source again.")
        assets[rel] = digest
    add(recipe.get("source"), recipe.get("sha256"))
    motion = settings.get("motion_options")
    if motion is not None:
        if not isinstance(motion,dict):
            raise VHError("Invalid saved motion settings.")
        for key in ("overlay","backdrop"):
            if motion.get(key):
                add(motion[key],motion.get(key+"_sha256"))
    return assets


def _archive_record(record):
    r = deepcopy(record)
    # Store a portable, private history entry, not absolute local source/profile paths.
    r.meta.pop("source",None)
    r.meta.pop("group",None)
    r.meta.pop("private_archive_name",None)
    r.meta.pop("private_archive_label",None)
    r.modified = {rel: backup_name(rel) for rel in r.modified}
    return r


def export_private(ctx, record_ids, out, name, labels=None):
    """Archive selected installed animations with undo data and saved source recipes."""
    ctx.guard()
    name = E._name(name)
    history = ctx.journal.load()
    chosen, live = E._plan(ctx, record_ids, history)
    out = Path(out).resolve()
    if not out.is_dir() or out.is_relative_to(ctx.game.root.resolve()):
        raise VHError("Choose an existing folder outside game resources.")
    dst = out / (name + SUFFIX)
    if dst.exists():
        raise VHError("Private archive already exists. Choose another name.")
    records = [_archive_record(r) for r in chosen]
    entries = {}
    for original, r in zip(chosen, records):
        for rel, old in _originals(r).items():
            entries["current/"+rel] = (live[rel][0],r.meta["sha"][rel],None)
            backup = ctx.journal.backup_path(original,rel)
            if backup.resolve() != backup.absolute() or not backup.is_file():
                raise VHError(f"P{r.card}: original backup missing or unsafe.")
            entries["original/"+rel] = (backup,old,None)
        for rel,digest in _recipe_assets(r).items():
            entries[rel] = (_safe(ctx.journal.folder,rel),None,digest)
    if len(entries)+1 > MAX_ENTRIES:
        raise VHError("Too many archive entries.")
    manifest = {"format":FORMAT,"name":name,"records":HistoryCodec.encode(records),
                "labels":{str(r.card):str((labels or {}).get(r.card,r.card)) for r in records},
                "files":{}}
    tmp = None
    reserved = False
    total = 0
    try:
        if not ctx.dry_run:
            with tempfile.NamedTemporaryFile(dir=out, prefix=".vh-private-",delete=False) as stream:
                tmp = Path(stream.name)
        from contextlib import nullcontext
        with (ZipFile(tmp,"w",ZIP_DEFLATED,compresslevel=3) if tmp else nullcontext(None)) as z:
            for i,(member,(path,sha1,sha256)) in enumerate(sorted(entries.items()),1):
                if not path.is_file() or path.is_symlink():
                    raise VHError("Missing archive resource: "+member)
                h1,h2 = hashlib.sha1(),hashlib.sha256()
                size = 0
                with path.open("rb") as src, (z.open(member,"w",force_zip64=True) if z else nullcontext(None)) as dest:
                    for block in iter(lambda:src.read(1024*1024),b""):
                        size += len(block)
                        total += len(block)
                        if size > MAX_MEMBER or total > MAX_BYTES:
                            raise VHError("Private archive size limit exceeded.")
                        h1.update(block)
                        h2.update(block)
                        if dest is not None:
                            dest.write(block)
                digest = h2.hexdigest()
                if not size or (sha1 and h1.hexdigest()[:16]!=sha1) or (sha256 and digest!=sha256):
                    raise VHError("Resource integrity mismatch: "+member)
                manifest["files"][member] = {"size":size,"sha256":digest}
                progress.tick("Archiving private resources",i,len(entries))
            data = json.dumps(manifest,ensure_ascii=False,allow_nan=False,indent=2).encode("utf-8")
            if len(data)>MAX_MANIFEST:
                raise VHError("Private archive metadata too large.")
            if z:
                z.writestr("private.json",data)
        if ctx.journal.load()!=history:
            raise VHError("History changed during export. Retry.")
        ctx.guard()
        if ctx.dry_run:
            return None
        fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        reserved=True
        os.close(fd)
        os.replace(tmp,dst)
        reserved=False
        return dst
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        if reserved:
            dst.unlink(missing_ok=True)


def _load(z):
    infos = z.infolist()
    names = [i.filename for i in infos]
    if (len(names)>MAX_ENTRIES or len(set(names))!=len(names) or
        any(i.is_dir() or i.flag_bits & 1 or i.file_size>MAX_MEMBER for i in infos) or
        sum(i.file_size for i in infos)>MAX_BYTES):
        raise VHError("Invalid or oversized private archive.")
    if "private.json" not in names or z.getinfo("private.json").file_size>MAX_MANIFEST:
        raise VHError("This is not a VH private archive. Public Nexus ZIPs have no history.")
    doc=json.loads(z.read("private.json"))
    if not isinstance(doc,dict) or doc.get("format")!=FORMAT:
        raise VHError("Unsupported private archive version.")
    records=HistoryCodec.decode(doc["records"])
    if not records or len({r.card for r in records})!=len(records):
        raise VHError("Empty or duplicate animation selection.")
    required={}
    for r in records:
        for rel,old in _originals(r).items():
            if r.modified[rel]!=backup_name(rel):
                raise VHError("Unexpected backup identifier.")
            if "current/"+rel in required:
                raise VHError("Overlapping archived animations.")
            required["current/"+rel]=(r.meta["sha"][rel],None)
            required["original/"+rel]=(old,None)
        for rel,digest in _recipe_assets(r).items():
            required[rel]=(None,digest)
    files=doc["files"]
    if not isinstance(files,dict) or set(files)!=set(required) or set(names)!=set(required)|{"private.json"}:
        raise VHError("Archive entries do not match its history.")
    for member,entry in files.items():
        if (not isinstance(entry,dict) or type(entry.get("size")) is not int or
            not 0<entry["size"]==z.getinfo(member).file_size or
            not isinstance(entry.get("sha256"),str) or not re.fullmatch(r"[0-9a-f]{64}",entry["sha256"])):
            raise VHError("Invalid archive file metadata.")
    return records,required,files


def _review(ctx, z, history, records, files, registered):
    """Classify import conflicts without changing the game or journal."""
    doc = json.loads(z.read("private.json"))
    name = str(doc.get("name","Private archive"))[:100]
    labels = doc.get("labels") or {}
    if not isinstance(labels,dict):
        raise VHError("Invalid archive labels.")
    rows, observed, replacements = [], {}, {}
    for r in records:
        if r.card not in registered:
            raise VHError(f"P{r.card}: registration missing; import blocked.")
        same = next((x for x in history if x.id == r.id),None)
        others = [x for x in history if x.id != r.id and
                  (set(r.modified).intersection(set(x.modified)|set(x.created)) or
                   (x.card == r.card and x.op.startswith("cutin.")))]
        existing = same or (others[0] if len(others)==1 else None)
        if same is not None and (_archive_record(same)!=r or others):
            raise VHError(f"P{r.card}: existing operation ID or ownership conflicts.")
        if others:
            if (len(others)!=1 or existing.card!=r.card or
                _originals(existing)!=_originals(r) or
                existing.meta.get("group") not in (None,getattr(ctx.game,"group",None))):
                raise VHError(f"P{r.card}: incompatible registered resource layout; resolve in VH first.")
            for rel in r.modified:
                backup = ctx.journal.backup_path(existing,rel)
                if fingerprint(backup)!=files["original/"+rel]["sha256"]:
                    raise VHError(f"P{r.card}: registered original backup differs from archive.")
        modes=set()
        for rel in r.modified:
            target=_safe(ctx.game.root,rel)
            current=fingerprint(target)
            if current is None:
                raise VHError(f"P{r.card}: missing resource {rel}. Repair game files first.")
            observed[target]=current
            old=files["original/"+rel]["sha256"]
            new=files["current/"+rel]["sha256"]
            if old==new and current==old:
                continue
            if current==new:
                modes.add("incoming")
            elif current==old:
                modes.add("original")
            elif existing is not None and _hashes(target)[0]==existing.meta.get("sha",{}).get(rel):
                modes.add("registered")
            else:
                modes.add("unknown")
        if same is not None and modes.issubset({"incoming"}):
            action="already_registered"
        elif existing is not None:
            if "unknown" in modes:
                raise VHError(f"P{r.card}: live resources do not match the registered version. Resolve synchronization first.")
            action="replace_registered" if others else "reinstall_registered"
            if others:
                replacements[r.id]=existing
        elif "unknown" in modes or len(modes)>1:
            action="replace_unregistered"
        elif modes=={"incoming"}:
            action="adopt"
        else:
            action="install"
        rows.append({"card":r.card,"label":str(labels.get(str(r.card),r.card))[:160],
                     "action":action,"incoming":name,
                     "existing":str(existing.meta.get("private_archive_name") or
                                    existing.meta.get("source") or "Existing VH animation")[-180:] if existing else "",
                     "record":existing.id if existing else None,
                     "files":sorted(r.modified)})
    token=hashlib.sha256(json.dumps({
        "manifest":hashlib.sha256(z.read("private.json")).hexdigest(),
        "history":HistoryCodec.encode(history),"registered":sorted(registered),
        "observed":{str(k):v for k,v in observed.items()}},
        sort_keys=True,ensure_ascii=True,allow_nan=False).encode()).hexdigest()
    return {"name":name,"rows":rows,"token":token}, observed, replacements


def inspect_private(ctx, archive):
    """Read-only preview for an explicit import confirmation."""
    ctx.guard()
    history=ctx.journal.load()
    with ZipFile(archive) as z:
        records,_,files=_load(z)
        review,_,_=_review(ctx,z,history,records,files,E._registered(ctx))
        return review


def import_private(ctx, archive, approval=None):
    """Install, adopt or explicitly replace compatible native animation records."""
    ctx.guard()
    history=ctx.journal.load()
    registered=E._registered(ctx)
    with ZipFile(archive) as z, tempfile.TemporaryDirectory(prefix="vh-private-import-") as folder:
        records,required,files=_load(z)
        review, review_observed, replacements = _review(ctx,z,history,records,files,registered)
        actions={row["card"]:row for row in review["rows"]}
        needs_approval=any(row["action"] in ("replace_registered","reinstall_registered","replace_unregistered") for row in review["rows"])
        if (approval is not None and approval!=review["token"]) or (needs_approval and approval!=review["token"]):
            raise VHError("Import confirmation required or installation changed. Review the archive again.")
        root=Path(folder).resolve()
        staged={}
        for i,(member,(sha1,sha256)) in enumerate(sorted(required.items()),1):
            dest=root/str(i)
            h1,h2=hashlib.sha1(),hashlib.sha256()
            size=0
            with z.open(member) as src,dest.open("wb") as out:
                for block in iter(lambda:src.read(1024*1024),b""):
                    size+=len(block)
                    if size>files[member]["size"]:
                        raise VHError("Archive entry exceeds declared size.")
                    h1.update(block)
                    h2.update(block)
                    out.write(block)
            if (size!=files[member]["size"] or h2.hexdigest()!=files[member]["sha256"] or
                (sha1 and h1.hexdigest()[:16]!=sha1) or (sha256 and h2.hexdigest()!=sha256)):
                raise VHError("Archive checksum mismatch: "+member)
            staged[member]=dest
            progress.tick("Verifying private archive",i,len(required))

        additions=[]
        writes={}
        observed=dict(review_observed)
        skipped=0
        superseded=set()
        recovery=None
        recovery_paths=[]
        def watch(path):
            if path not in observed:
                observed[path]=fingerprint(path)
            return observed[path]
        def stage(dest,member):
            existing=watch(dest)
            wanted=files[member]["sha256"]
            if existing is not None and existing!=wanted:
                raise VHError("Existing private backup or source conflicts: "+dest.name)
            if existing!=wanted:
                writes[dest]=staged[member]

        for r in records:
            row=actions[r.card]
            action=row["action"]
            same=next((x for x in history if x.id==r.id),None)
            previous=replacements.get(r.id)
            if previous is not None:
                superseded.add(previous.id)
            if action in ("replace_registered","reinstall_registered","replace_unregistered"):
                if recovery is None:
                    recovery=_safe(ctx.journal.folder,"import-recovery/"+uuid.uuid4().hex)
                # Keep every displaced live resource separately from the archive's
                # original backups; unknown files must never be called originals.
                for rel in r.modified:
                    target=_safe(ctx.game.root,rel)
                    dest=_safe(recovery,f"P{r.card}/0000/"+rel)
                    if watch(dest) is not None:
                        raise VHError("Recovery destination already exists.")
                    writes[dest]=target
                    recovery_paths.append(dest)
                snapshot=root/("recovery-"+str(r.card)+".json")
                snapshot.write_text(json.dumps({"incoming":row["incoming"],"action":action,
                    "previous_record":asdict(previous or same) if previous or same else None,
                    "files":{rel:observed[_safe(ctx.game.root,rel)] for rel in r.modified}},
                    indent=2,ensure_ascii=False),encoding="utf-8")
                dest=_safe(recovery,f"P{r.card}/previous.json")
                watch(dest)
                writes[dest]=snapshot
            for rel in r.modified:
                target=_safe(ctx.game.root,rel)
                new=files["current/"+rel]["sha256"]
                if watch(target)!=new:
                    writes[target]=staged["current/"+rel]
                backup_name_here=same.modified[rel] if same is not None else r.modified[rel]
                backup=_safe(ctx.journal.folder,"backups/"+r.id+"/"+backup_name_here)
                stage(backup,"original/"+rel)
            for rel in _recipe_assets(r):
                stage(_safe(ctx.journal.folder,rel),rel)
            if action=="already_registered":
                skipped+=1
            else:
                if same is not None:
                    superseded.add(same.id)
                    r.modified=dict(same.modified)
                r.meta["group"]=getattr(ctx.game,"group",None)
                r.meta["private_archive_name"]=row["incoming"]
                r.meta["private_archive_label"]=row["label"]
                if r.meta.get("recipe"):
                    r.meta["source"]=r.meta["recipe"]["source"]
                additions.append(r)

        # Save all registered versions being replaced as normal importable
        # archives when their live bytes still match the recorded version.
        # Other displaced files are preserved in the transaction recovery folder.
        prior_archives=[]
        if not ctx.dry_run and replacements:
            for old in replacements.values():
                if all(_hashes(_safe(ctx.game.root,rel))[0]==old.meta["sha"][rel] for rel in old.modified):
                    dest=_safe(ctx.journal.folder,"private-versions")
                    dest.mkdir(parents=True,exist_ok=True)
                    archive_name=f"P{old.card}-{old.id}-{uuid.uuid4().hex[:8]}"
                    prior_archives.append(str(export_private(ctx,[old.id],dest,archive_name,
                                      labels={old.card:old.meta.get("private_archive_label",old.card)})))

        def validate():
            if ctx.journal.load()!=history or E._registered(ctx)!=registered:
                raise VHError("History or registration changed during import. Retry.")
            for path,digest in observed.items():
                if fingerprint(path)!=digest:
                    raise VHError("Resource changed during import: "+path.name)
        def copy():
            ordered=sorted(writes.items(),key=lambda pair: pair[0] not in recovery_paths)
            for i,(dest,src) in enumerate(ordered,1):
                ctx.copy(src,dest)
                progress.tick("Restoring archive resources",i,len(writes))
        def persist():
            if not ctx.dry_run and additions:
                with ctx.journal._store.exclusive():
                    if ctx.journal.load()!=history:
                        raise VHError("History changed during import.")
                    ctx.journal._save([*(r for r in history if r.id not in superseded),*additions])
        execute(ctx,[copy,persist],[*writes,ctx.journal.file],validate=validate)
        return {"imported":len(additions),"already_registered":skipped,"dry_run":ctx.dry_run,
                "replaced":len(superseded),"recovery":str(recovery) if recovery and not ctx.dry_run else None,
                "previous_archives":prior_archives}

"""Isolate native atlas decoding/rendering from the installed-preview worker.

Read-only temporary bundle snapshots and bounded PNG results, no pickle protocol.
Completed page thumbnails survive a native crash and are labeled as partial.
"""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PIL import Image
from vh_engine import progress
from vh_engine.errors import VHError

MAX_INPUT=512*1024**2
MAX_PIXELS=64*1024**2
MAX_FRAMES=36
RECOVERY_SECONDS=40
PAGE_SECONDS=15


def _save(path,image):
    temp=path.with_suffix(".tmp")
    image.save(temp,format="PNG")
    os.replace(temp,path)


def _thumbnail(path):
    with Image.open(path) as im:
        if im.format!="PNG" or not (1<=im.width<=480 and 1<=im.height<=480):
            raise VHError("Invalid isolated preview result.")
        return im.convert("RGBA")


def _result(root,names,status):
    meta=root/"result.json"
    if status==0 and meta.is_file():
        result=json.loads(meta.read_text(encoding="utf-8"))
        count=result["count"]
        times=result["times"]
        if (type(count) is not int or not 2<=count<=MAX_FRAMES or
            len(times)!=count or not all(isinstance(t,(int,float)) and math.isfinite(t) for t in times)
            or times[0]!=0 or any(b<=a for a,b in zip(times,times[1:])) or times[-1]>60):
            raise VHError("Invalid isolated animation timeline.")
        frames=[_thumbnail(root/f"frame-{i}.png") for i in range(count)]
        return frames,times,frames[0].size,True,"spine",(
            "Approximate Spine preview: bone transforms and common region/mesh attachments only. "
            "Constraints, deform, draw order, complex curves, tint and Unity effects may differ."),[]
    pages=[(name,_thumbnail(root/f"page-{i}.png")) for i,name in enumerate(names)
           if (root/f"page-{i}.png").is_file()]
    reason=""
    if status:
        reason=f"Isolated native preview stopped (code {status & 0xffffffff:#010x}). "
    error=root/"error.txt"
    if error.is_file():
        reason+=error.read_text(encoding="utf-8",errors="replace")[:500]+" "
    recovery=root/"recovery.txt"
    if recovery.is_file():
        reason+=recovery.read_text(encoding="utf-8",errors="replace")[:1200]+" "
    if not pages:
        raise VHError(reason+"No atlas pages could be safely decoded. Try the other quality (SD/HD). No game files changed.")
    missing=len(names)-len(pages)
    note="Texture pages only — "+reason
    if missing:
        note+=f"Partial preview: {len(pages)}/{len(names)} pages recovered; {missing} unavailable. "
    note+="Animation reconstruction unavailable. No game files changed."
    frames=[im for _,im in pages]
    return frames,[float(i) for i in range(len(frames))],frames[0].size,False,"atlas",note,[n for n,_ in pages]


def isolated(pages,doc,clip,read_bundle):
    """Copy exact, already verified bundle bytes; child can only read snapshots."""
    names=list(pages)
    with tempfile.TemporaryDirectory(prefix="vh-native-preview-") as directory:
        root=Path(directory)
        total=0
        for i,name in enumerate(names):
            progress.step("Snapshotting native atlas "+name)
            data=read_bundle(name)
            total+=len(data)
            if total>MAX_INPUT:
                raise VHError("Native preview bundle budget exceeded. Try SD. No game files changed.")
            (root/f"bundle-{i}.bin").write_bytes(data)
        (root/"input.json").write_text(json.dumps(
            {"pages":pages,"doc":doc,"clip":clip},ensure_ascii=True),encoding="utf-8")
        progress.step("Rendering native Spine in isolated read-only process")
        status=_run(root,120)
        if status:
            _recover_pages(root,names)
        return _result(root,names,status)


def _run(root,timeout,index=None):
    cmd=[sys.executable,"-m","vh_engine.spine.native_preview"]
    if index is not None:
        cmd.extend(["--page",str(index)])
    cmd.append(str(root))
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0
    try:
        completed=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                 timeout=timeout,creationflags=flags,check=False)
        return completed.returncode
    except subprocess.TimeoutExpired:
        return 124


def _recover_pages(root,names):
    """Never repeat a page identified as in-flight during the original crash."""
    marker=root/"phase.txt"
    phase=marker.read_text(encoding="utf-8",errors="replace")[:100] if marker.is_file() else ""
    failed=None
    if phase.startswith("page:"):
        try:
            i=int(phase[5:])
            if 0<=i<len(names):
                failed=i
        except ValueError:
            pass
    messages=[]
    if failed is not None:
        messages.append("Interrupted at "+names[failed]+".")
    elif phase=="render":
        messages.append("Interrupted during Spine pose reconstruction.")
    deadline=time.monotonic()+RECOVERY_SECONDS
    for i,name in enumerate(names):
        if (root/f"page-{i}.png").is_file():
            continue
        if i==failed:
            messages.append("Skipped interrupted page "+name+".")
            continue
        remaining=deadline-time.monotonic()
        if remaining<=0:
            messages.append("Page recovery time budget reached.")
            break
        progress.step("Recovering individual atlas page "+name)
        status=_run(root,min(PAGE_SECONDS,remaining),i)
        if status or not (root/f"page-{i}.png").is_file():
            messages.append(f"{name} unavailable (exit {status & 0xffffffff:#010x}).")
        else:
            messages.append("Recovered "+name+".")
    if messages:
        (root/"recovery.txt").write_text(" ".join(messages),encoding="utf-8")


def _child(root,only_page=None):
    import UnityPy
    from vh_engine.spine import catalog_preview as C
    request=json.loads((root/"input.json").read_text(encoding="utf-8"))
    pages=request["pages"]
    names=list(pages)
    index={name:i for i,name in enumerate(names)}

    def load(name):
        i=index[name]
        (root/"phase.txt").write_text(f"page:{i}",encoding="utf-8")
        # Reject oversized declarations before decoding native pixel buffers.
        declared=pages[name].get("size")
        if declared:
            w,h=C.ints(declared,2)
            if min(w,h)<=0 or w*h>MAX_PIXELS:
                raise VHError("Atlas page exceeds preview memory budget.")
        env=UnityPy.load((root/f"bundle-{i}.bin").read_bytes())
        matches=[obj.read() for obj in env.objects if obj.type.name=="Texture2D"]
        matches=[obj for obj in matches if obj.m_Name==name[:-4]]
        if len(matches)!=1:
            raise VHError("Missing or ambiguous native texture: "+name)
        obj=matches[0]
        w,h=int(obj.m_Width),int(obj.m_Height)
        if min(w,h)<=0 or w*h>MAX_PIXELS:
            raise VHError("Atlas page exceeds preview memory budget.")
        if declared and (w,h)!=C.ints(declared,2):
            raise VHError("Atlas texture dimensions differ from metadata.")
        return obj.image

    def checkpoint(name,thumb):
        _save(root/f"page-{index[name]}.png",thumb)

    if only_page is not None:
        if not 0<=only_page<len(names):
            raise VHError("Invalid isolated page index.")
        name=names[only_page]
        for page,thumb in C.page_thumbs({name:pages[name]},load):
            checkpoint(page,thumb)
        return

    try:
        if request["doc"] is None:
            raise VHError("No supported animation track.")
        regions,_=C.texture_regions(pages,load,checkpoint=checkpoint)
        (root/"phase.txt").write_text("render",encoding="utf-8")
        frames,times=C.animate(request["doc"],request["clip"],regions)
        if not 2<=len(frames)<=MAX_FRAMES or len(frames)!=len(times):
            raise VHError("Unsupported animation sample count.")
        for i,im in enumerate(frames):
            _save(root/f"frame-{i}.png",im)
        temp=root/"result.tmp"
        temp.write_text(json.dumps({"count":len(frames),"times":times}),encoding="utf-8")
        os.replace(temp,root/"result.json")
        return
    except Exception as exc:
        (root/"error.txt").write_text(str(exc)[:500],encoding="utf-8")
    # Ordinary Python errors can still yield remaining page thumbnails.
    # A native access violation is handled by the parent, which skips the
    # interrupted page and isolates each remaining missing page.
    for name in names:
        if (root/f"page-{index[name]}.png").exists():
            continue
        try:
            for page,thumb in C.page_thumbs({name:pages[name]},load):
                checkpoint(page,thumb)
        except Exception:
            continue


if __name__=="__main__":
    if len(sys.argv)==2:
        _child(Path(sys.argv[1]))
    elif len(sys.argv)==4 and sys.argv[1]=="--page":
        _child(Path(sys.argv[3]),only_page=int(sys.argv[2]))
    else:
        raise SystemExit("Invalid isolated preview arguments.")

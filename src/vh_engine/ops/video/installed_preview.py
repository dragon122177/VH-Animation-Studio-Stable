"""Read-only playback of installed VH flipbooks, without source media or rebuilding."""
import json
import math
import re
from pathlib import Path

from PIL import Image
from vh_engine.errors import VHError
from vh_engine import progress
from vh_engine.history.transactions import fingerprint


def parse_pages(text):
    """Read the bounds-based, unrotated PMA atlas format emitted by VH."""
    pages = {}
    current = None
    region = None
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.endswith(".png") and ":" not in line:
            if not re.fullmatch(r"[A-Za-z0-9_.-]+\.png",line) or line in pages:
                raise VHError("Invalid or duplicate atlas page.")
            current = {"size":None,"pma":False,"regions":{}}
            pages[line] = current
            region = None
        elif current is None:
            raise VHError("Invalid atlas header.")
        elif ":" not in line:
            if not re.fullmatch(r"frame_\d+",line) or line in current["regions"]:
                raise VHError("Not a supported VH frame atlas.")
            region = line
            current["regions"][region] = None
        else:
            key,value = (x.strip() for x in line.split(":",1))
            if key=="size" and region is None:
                current["size"] = tuple(map(int,value.split(",")))
            elif key=="pma" and region is None:
                current["pma"] = value.lower()=="true"
            elif key=="bounds" and region is not None:
                current["regions"][region] = tuple(map(int,value.split(",")))
            elif key=="rotate" and value.lower() not in ("0","false"):
                raise VHError("Rotated atlas regions are unsupported.")
            elif key not in ("filter","scale","format","repeat","rotate"):
                raise VHError("Unsupported atlas property: "+key)
    if not pages:
        raise VHError("Empty atlas.")
    seen=set()
    for page in pages.values():
        size=page["size"]
        if not size or len(size)!=2 or min(size)<=0 or max(size)>16384 or not page["regions"]:
            raise VHError("Invalid atlas dimensions or empty page.")
        for name,bounds in page["regions"].items():
            if name in seen or bounds is None or len(bounds)!=4:
                raise VHError("Missing or duplicated frame bounds.")
            seen.add(name)
            x,y,w,h=bounds
            if min(x,y)<0 or min(w,h)<=0 or x+w>size[0] or y+h>size[1]:
                raise VHError("Frame outside atlas.")
    return pages


def frame_track(doc, animation_name="animation"):
    """Accept only the simple attachment-swap timeline used by the VH builder."""
    try:
        animation=doc["animations"][animation_name]
        keys=animation["slots"]["frame"]["attachment"]
        if not 2<=len(keys)<=600:
            raise ValueError("Invalid frame count (supported: 2–600).")
        names=[key["name"] for key in keys]
        times=[float(key.get("time",0)) for key in keys]
        if (not all(isinstance(n,str) and re.fullmatch(r"frame_\d+",n) for n in names)
            or not all(math.isfinite(t) for t in times) or times[0]!=0
            or any(b<=a for a,b in zip(times,times[1:])) or times[-1]>60):
            raise ValueError("Unsupported attachment timing.")
        return names,times,bool(animation.get("bones"))
    except (KeyError,TypeError,ValueError) as exc:
        raise VHError("Installed animation is not a supported VH video flipbook: "+str(exc)) from exc


def frame_image(sheet,bounds,pma,limit=480):
    x,y,w,h=bounds
    image=sheet.crop((x,y,x+w,y+h)).convert("RGBA")
    # Atlas RGB is premultiplied. Undo exactly once before compositing;
    # downsample using Pillow's alpha-aware resize.
    if pma:
        image=Image.frombytes("RGBa",image.size,image.tobytes()).convert("RGBA")
    image.thumbnail((limit,limit),Image.Resampling.LANCZOS)
    return image


def decode_frames(pages,names,load_page,limit=480):
    located={}
    for name,page in pages.items():
        for region,bounds in page["regions"].items():
            located[region]=(name,bounds)
    if any(n not in located for n in names):
        raise VHError("Animation references a missing atlas region.")
    result=[None]*len(names)
    dimensions=None
    completed=0
    for page_name,page in pages.items():
        indices=[i for i,n in enumerate(names) if located[n][0]==page_name]
        if not indices:
            continue
        progress.step("Decoding installed atlas "+page_name)
        with load_page(page_name) as sheet:
            if sheet.size!=page["size"]:
                raise VHError("Installed atlas texture dimensions do not match its metadata.")
            for i in indices:
                bounds=located[names[i]][1]
                if dimensions is None:
                    dimensions=bounds[2:]
                elif dimensions!=bounds[2:]:
                    raise VHError("Inconsistent flipbook frame dimensions.")
                result[i]=frame_image(sheet,bounds,page["pma"],limit)
                completed+=1
                progress.tick("Reading installed frames",completed,len(names))
    return result,dimensions


def decode_installed(atlas_text,doc,clip,load_page,*,allow_native=False,native_decode=None):
    """Prefer exact VH reconstruction; use labeled native diagnostics when requested."""
    mode="flipbook"
    note=""
    page_names=[]
    try:
        if doc is None:
            raise VHError("No supported animation track.")
        from vh_engine.imaging import region_reuse as R
        pages=parse_pages(atlas_text)
        if R.is_regional(doc):
            frames,times,dimensions=R.decode(doc,clip,pages,load_page)
            has_motion=bool(doc["animations"][clip].get("bones"))
            note="Exact regional atlas samples reconstructed from installed textures. Unity camera and bone motion are not simulated."
        else:
            names,times,has_motion=frame_track(doc,clip)
            frames,dimensions=decode_frames(pages,names,load_page)
    except (VHError,ValueError,TypeError,KeyError,IndexError) as flip_error:
        if not allow_native:
            raise
        from vh_engine.spine import catalog_preview
        progress.step("Trying native Spine preview: "+str(flip_error))
        parsed=catalog_preview.parse(atlas_text.lstrip("\ufeff"))
        if native_decode is not None:
            return native_decode(parsed,doc,clip)
        try:
            if doc is None:
                raise VHError("No supported animation track.")
            regions,thumbs=catalog_preview.texture_regions(parsed,load_page)
            frames,times=catalog_preview.animate(doc,clip,regions)
            mode="spine"
            note="Approximate Spine preview: bone transforms and common region/mesh attachments only. Constraints, deform, draw order, complex curves, tint and Unity effects may differ."
        except (VHError,ValueError,KeyError,IndexError,TypeError,ArithmeticError) as exc:
            mode="atlas"
            note="Texture pages only — animation reconstruction unavailable: "+str(exc)
            thumbs=catalog_preview.page_thumbs(parsed,load_page)
            frames=[image for _,image in thumbs]
            page_names=[name for name,_ in thumbs]
            times=[float(i) for i in range(len(frames))]
        dimensions=frames[0].size
        has_motion=mode=="spine"

    return frames,times,dimensions,has_motion,mode,note,page_names


def sequence(ctx,card,quality="HighEnd_HD",allow_native=False):
    """Read live game bundles, never source recipes, journals or game writes."""
    from vh_engine.core.catalog import Catalog
    from vh_engine.core.gate import CutinGate
    from vh_engine.ops import cutin as C

    card=int(card)
    if quality not in C.QUALITIES:
        raise VHError("Unknown animation quality.")
    if card not in CutinGate(ctx.game).mrks():
        raise VHError(f"P{card}: no active animation registration. Select a card with an active cut-in in Catalog. No game files changed.")
    catalog=Catalog(ctx.game)
    closure=C.closure(catalog,card)
    observed={}
    def read(logical):
        if logical not in closure:
            raise VHError("Unregistered animation resource: "+logical)
        path=ctx.game.find_logical(logical)
        if path is None or not Path(path).is_file():
            raise VHError("Missing installed resource: "+logical)
        if not Path(path).resolve().is_relative_to(ctx.game.root.resolve()):
            raise VHError("Unsafe animation resource path.")
        expected=fingerprint(path)
        data=Path(path).read_bytes()
        import hashlib
        if hashlib.sha256(data).hexdigest()!=expected:
            raise VHError("Resource changed while being read. Retry.")
        observed[path]=expected
        return data
    result=sequence_from_reader(card,quality,closure,read,allow_native=allow_native)
    if any(fingerprint(path)!=digest for path,digest in observed.items()):
        raise VHError("Installed resources changed during preview. Retry.")
    return result


def sequence_from_reader(card,quality,closure,read,allow_native=False):
    """Shared decoder for live and archived animation resources."""
    import UnityPy
    from vh_engine.ops import cutin as C
    from vh_engine.formats.timeline import animation_name
    from vh_engine.spine.bundle_reader import text_asset
    if quality not in C.QUALITIES:
        raise VHError("Unknown animation quality.")
    prefix=f"{C.base(card)}/{quality}/"
    atlases=[p for p in closure if p.startswith(prefix) and p.endswith(f"/P{card}.atlas")]
    if len(atlases)!=1:
        raise VHError(f"P{card}: cannot identify a unique {quality} atlas.")
    atlas=atlases[0]
    folder=atlas.rsplit("/",1)[0]
    def text(logical):
        objs=[obj for obj in UnityPy.load(read(logical)).objects if obj.type.name=="TextAsset"]
        if len(objs)!=1:
            raise VHError("Expected one installed text asset: "+logical)
        return text_asset(objs[0].read())

    atlas_text=text(atlas)
    doc=None
    clip="unknown"
    try:
        doc=json.loads(text(prefix+f"P{card}JS"))
        clip=animation_name(read(f"{C.base(card)}/P{card}Timeline"),UnityPy.load)
    except (VHError,ValueError,TypeError,KeyError) as exc:
        if not allow_native:
            raise
        # Do not guess an animation clip. Texture fallback is still useful.
        doc=None
    def load_page(page):
        stem=page[:-4]
        objects=[obj.read() for obj in UnityPy.load(read(folder+"/"+stem)).objects if obj.type.name=="Texture2D"]
        matches=[obj for obj in objects if obj.m_Name==stem]
        if len(matches)!=1:
            raise VHError("Missing or ambiguous installed texture: "+stem)
        # UnityPy's image accessor decodes the stored RGBA32/BC7 texture.
        return matches[0].image
    def isolated_native(pages,doc,clip):
        from vh_engine.spine.native_preview import isolated
        return isolated(pages,doc,clip,lambda page:read(folder+"/"+page[:-4]))
    frames,times,dimensions,has_motion,mode,note,page_names=decode_installed(
        atlas_text,doc,clip,load_page,allow_native=allow_native,native_decode=isolated_native)
    return {"frames":frames,"times":times,"dimensions":dimensions,"quality":quality,
            "card":card,"clip":clip,"has_motion":has_motion,"mode":mode,"note":note,"page_names":page_names}

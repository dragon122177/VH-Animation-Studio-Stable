"""Build video-based cut-ins by preparing a frame atlas, a compatible skeleton and game-local resources."""
import hashlib
import json
import logging
from time import perf_counter

from vh_engine.core.bundle import replace_textasset, replace_texture
from vh_engine.core.crc import get_crc
from vh_engine.errors import VHError
from vh_engine.ops import cutin as C
from vh_engine.ops.tx import Tx, sha_of
from vh_engine.ops.video import frames as F
from vh_engine.progress import step

log = logging.getLogger("vh_engine")



MAX_DURATION = 15.0
FULL_SIZE = 4800


def stretch_timeline(data: bytes, seconds: float, name="animation") -> bytes:
    import UnityPy
    from vh_engine.formats.timeline import extend
    return extend(data, seconds, UnityPy.load, name=name)


from vh_engine.formats.serialization import atlas_text, skeleton_text

def gen_atlas(page, size, regions):
    return atlas_text(page, size, regions)

def gen_skeleton(w, h, names, duration, pop=True, animation_name="animation", *, offset_y=0):
    source = skeleton_text(w, h, names, duration, pop, allow_reuse=True,offset_y=offset_y)
    if animation_name == "animation":
        return source
    data = json.loads(source)
    data["animations"][animation_name] = data["animations"]["animation"]
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def stretch_native_timeline(data, seconds, name):
    if name == "animation":
        return stretch_timeline(data, seconds)
    return stretch_timeline(data, seconds, name=name)


def make_frames(source, n=48, cell=768, mode="full", crop_pad=1.04, sharp=False, key_options=None, raw_frames=None, duration=8.0, motion_options=None, matte_options=None):
    """Render source frames in the selected background and composition mode."""
    start = perf_counter()
    raw = F.sample(source, n) if raw_frames is None else raw_frames
    decoded = perf_counter()
    if not raw:
        raise VHError(f"no frames read from {source}")
    from vh_engine.imaging.memory_budget import render_budget
    render_budget(raw,cell)
    if mode == "matte":
        fr = F.fit(F.matte(raw, crop_pad) if matte_options is None else F.matte(raw, crop_pad, matte_options), cell)
    elif mode == "white":
        fr = F.white_frames(raw, cell, key_options=key_options)
    elif mode in ("full", "square"):
        fr = F.opaque(raw, cell, full=(mode == "full"))
    else:
        raise VHError(f"unknown video mode: {mode}")
    keyed = perf_counter()
    fr = F.enhance_frames(fr, cell, sharp)
    enhanced = perf_counter()
    if motion_options:
        from vh_engine.imaging.motion import apply_motion
        fr = apply_motion(fr, duration, motion_options)
    log.info("Frame processing: decode %.2fs | background/resize %.2fs | enhancement %.2fs | motion %.2fs | total %.2fs",
             decoded-start, keyed-decoded, enhanced-keyed, perf_counter()-enhanced, perf_counter()-start)
    return fr


def _page_grid(n, fw, fh):
    """Choose a valid grid within the GPU limit, including portrait or wide video."""
    import math
    mx, my = F.MAX_TEX // fw, F.MAX_TEX // fh
    if not mx or not my or n > mx * my:
        raise VHError(f"{n} frames of {fw}x{fh} cannot fit in one atlas page. Reduce frames or px/frame.")
    lo = math.ceil(n / my)
    return min(range(lo, min(mx, n) + 1), key=lambda c: (max(c*fw, math.ceil(n/c)*fh), c*math.ceil(n/c)))


def _apply_native_pages(ctx, card, source, frames, plan, cell, duration, size, pop, sd_scale, preview_dir, recipe=None, lossless=False, mapping=None):
    """Reuse all native texture/material slots; never create assets or edit catalog/gate."""
    from PIL import Image
    import numpy as np
    from pathlib import Path
    from vh_engine.ops.video.native import commit
    from vh_engine.imaging.frame_reuse import attachment_names, verify
    n = len(frames)
    mapping = list(range(n)) if mapping is None else mapping
    names = attachment_names(mapping)
    stored_names = attachment_names(range(n))
    fh, fw = frames[0].shape[:2]
    clip_name = plan.get("animation_name", "animation")
    skel = gen_skeleton(float(size), float(size)*fh/fw, names, duration, pop, animation_name=clip_name)
    # Validate capacity of every page before allocating textures or staging backups.
    layouts = {}
    for q, pages in plan["pages"].items():
        if n < len(pages):
            raise VHError(f"Need at least {len(pages)} frames for {q}'s existing atlas pages.")
        factor = sd_scale if q == C.SD else 1
        pw = max(4, int(fw * factor) // 4 * 4) if factor != 1 else fw
        ph = max(4, int(fh * factor) // 4 * 4) if factor != 1 else fh
        cuts = [(i*n//len(pages), (i+1)*n//len(pages)) for i in range(len(pages))]
        layouts[q] = [(page, a, b, pw, ph, _page_grid(b-a, pw, ph)) for page,(a,b) in zip(pages,cuts)]
        for _, start, end, width, height, columns in layouts[q]:
            check_texture_budget(end-start, width, height, lossless, columns)
    tx = Tx(ctx, "cutin.video", card)
    def stage(lp, transform):
        path = ctx.game.find_logical(lp)
        if not path:
            raise VHError(f"missing {lp}")
        old = path.read_bytes()
        if sha_of(old) != plan["hashes"][lp]:
            raise VHError(f"{lp} changed during processing; no game files were written")
        tx.put_existing(path, transform(old))
    sheets = {}
    for q in sorted(layouts, key=lambda q: q != C.SD):
        b = f"{C.base(card)}/{q}"
        folder = f"{b}/{plan['dirs'][q]}"
        atlas_parts = []
        all_regions = []
        sheets[q] = []
        for page, start, end, pw, ph, cols in layouts[q]:
            chunk = frames[start:end]
            if (pw,ph) != (fw,fh):
                chunk = [np.array(Image.fromarray(f).resize((pw,ph), Image.LANCZOS)) for f in chunk]
            sheet, _, _, regions = F.pack(chunk, premultiply=True, cols=cols)
            regions = [(stored_names[start+i], x,y,w,h) for i,(_,x,y,w,h) in enumerate(regions)]
            all_regions.extend(regions)
            atlas_parts.append(gen_atlas(page, sheet.size, regions))
            sheets[q].append(list(sheet.size))
            if preview_dir:
                sheet.save(Path(preview_dir) / f"{q}_{page}")
            stage(f"{folder}/{page[:-4]}", lambda d: encode_video_texture(d, sheet, page[:-4], lossless))
            sheet.close()
            if q != C.SD:  # HD is processed last; release source frames page by page.
                frames[start:end] = [None]*(end-start)
        verify(skel,clip_name,all_regions,names,duration)
        stage(f"{folder}/P{card}.atlas", lambda d: replace_textasset(d, "\n".join(atlas_parts)))
        stage(f"{b}/P{card}JS", lambda d: replace_textasset(d, skel))
    stage(f"{C.base(card)}/P{card}Timeline", lambda d: stretch_native_timeline(d, round(duration+0.1,3), clip_name))
    tx.rec.meta = {"source": str(source), "frames": len(names), "atlas_frames": n, "cell": cell, "duration": duration,
                   "sheets": sheets, "size": size, "pop": pop, "native_video": True,
                   "frame_pixels": [fw, fh], "lossless": lossless, "sd_scale": sd_scale,
                   "original_hashes": plan["hashes"], "recipe": recipe, "group": getattr(ctx.game, "group", None)}
    return commit(tx, plan)


def _standard_layout(n,w,h,pages,lossless):
    """Select a valid native grid per page, minimizing empty pixels first."""
    import math
    if n<len(pages):
        raise VHError(f"Need at least {len(pages)} stored images for the existing native pages.")
    layouts=[]
    for i,page in enumerate(pages):
        a,b=i*n//len(pages),(i+1)*n//len(pages)
        count=b-a
        mx,my=F.MAX_TEX//w,F.MAX_TEX//h
        if not mx or not my or count>mx*my:
            raise VHError(f"{count} images of {w}x{h} exceed the native atlas dimension limit.")
        choices=[]
        for cols in range(math.ceil(count/my),min(mx,count)+1):
            rows=math.ceil(count/cols)
            area=cols*w*rows*h
            if not lossless or area*4<=512*1024**2:
                choices.append((area,max(cols*w,rows*h),cols,rows))
        if not choices:
            cols=_page_grid(count,w,h)
            check_texture_budget(count,w,h,lossless,cols)
            raise VHError("No valid native atlas layout.")
        _,_,cols,rows=min(choices)
        layouts.append(dict(name=page,start=a,end=b,cols=cols,size=(cols*w,rows*h)))
    return layouts


def _quality_plans(frames,plan,sd_scale,lossless,reuse_exact_frames,reuse_static_regions,sd_lossless=None):
    """Select independently for each native quality, and preflight both before staging."""
    from vh_engine.imaging import region_reuse as R
    from vh_engine.imaging.frame_reuse import plan as exact
    from vh_engine.imaging.memory_budget import check
    from PIL import Image
    import numpy as np
    fh,fw=frames[0].shape[:2]
    results={}
    errors=[]
    for q in sorted(plan["pages"],key=lambda value:value==C.SD):
        pages=plan["pages"][q]
        quality_lossless=lossless if q!=C.SD or sd_lossless is None else sd_lossless
        fmt="RGBA32" if quality_lossless else "BC7"
        factor=sd_scale if q==C.SD else 1.0
        source=frames
        if factor!=1:
            pw=max(4,int(fw*factor)//4*4)
            ph=max(4,int(fh*factor)//4*4)
            check(len(frames)*pw*ph*4+64*1024**2,"SD atlas analysis")
            source=[np.asarray(Image.fromarray(f).resize((pw,ph),Image.Resampling.LANCZOS)).copy() for f in frames]
        source,mapping=exact(source,reuse_exact_frames,len(pages))
        h,w=source[0].shape[:2]
        step("Atlas analysis: %s | %s | %d pages | %dx%d | %d timeline samples, %d stored images",q,fmt,len(pages),w,h,len(mapping),len(source))
        standard_error=None
        try:
            standard=_standard_layout(len(source),w,h,pages,quality_lossless)
            baseline=sum(p["size"][0]*p["size"][1] for p in standard)
        except VHError as exc:
            standard=None
            baseline=None
            standard_error=str(exc)
            step("%s standard atlas cannot fit: %s",q,standard_error)
        regional=None
        if reuse_static_regions and quality_lossless:
            regional=R.choose(source,mapping,page_count=len(pages),
                              minimum_bytes=0 if standard is None else 64*1024**2,
                              min_saving=0.0 if standard is None else R.MIN_SAVING,
                              baseline_area=baseline)
        if regional is not None:
            strategy="regional"
            step("%s selected: regional atlas | %d slots | %d patches | %.1f MiB | %.1f%% fewer atlas pixels",q,len(regional["rects"]),len(regional["entries"]),regional["area"]*4/1024**2,100*(1-regional["area"]/regional["baseline"]))
        elif standard is not None:
            strategy="exact" if len(source)<len(mapping) else "traditional"
            stored=sum(texture_bytes(p["size"],quality_lossless) for p in standard)
            step("%s selected: %s atlas | %s | %.1f MiB texture data | %.1f MiB uncompressed canvas",q,strategy,fmt,stored/1024**2,baseline*4/1024**2)
        else:
            errors.append(f"{q} ({fmt}): {standard_error}. No valid atlas fits the current settings.")
            step("%s has no valid atlas strategy at the selected resolution/format",q)
            continue
        results[q]=dict(source=source,mapping=mapping,strategy=strategy,regional=regional,standard=standard,lossless=quality_lossless,strict_format=sd_lossless is not None)
    if errors:
        raise VHError("Native atlas planning failed; no game resources changed. "+" | ".join(errors))
    return results


def _apply_quality_plans(ctx,card,source,frames,plan,quality_plans,cell,duration,size,pop,preview_dir,recipe,sd_scale,lossless,offset_y=0):
    """Stage a mixed native atlas transaction; never alter page/material registrations."""
    from pathlib import Path
    from vh_engine.imaging import region_reuse as R
    from vh_engine.imaging.frame_reuse import attachment_names,verify
    from vh_engine.imaging.render_plan import stage_resources,save_preview
    from vh_engine.ops.video.installed_preview import parse_pages
    from vh_engine.ops.video.native import commit
    clip=plan["animation_name"]
    tx=Tx(ctx,"cutin.video",card)
    sheets={}
    strategies={}
    formats={}
    # The reference world geometry is constant across native qualities.
    fh,fw=frames[0].shape[:2]
    for quality in sorted(quality_plans,key=lambda q:q!=C.SD):
        item=quality_plans[quality]
        quality_frames=item["source"]
        mapping=item["mapping"]
        regional=item["regional"]
        native_pages=plan["pages"][quality]
        base=f"{C.base(card)}/{quality}"
        folder=f"{base}/{plan['dirs'][quality]}"
        strategies[quality]=item["strategy"]
        quality_lossless=item["lossless"]
        formats[quality]="RGBA32" if quality_lossless else "BC7"
        sheets[quality]=[]
        def texture(page,sheet):
            sheets[quality].append(list(sheet.size))
            if preview_dir:
                sheet.save(Path(preview_dir)/f"{quality}_{page}")
                if quality==C.HD and len(native_pages)==1:
                    save_preview(sheet,preview_dir,premultiplied=True,composite=F.preview_dark)
            # A legacy BC7 request must also fail closed if RGBA32 fallback would exceed the cap.
            strict=item["strict_format"] or (not quality_lossless and texture_bytes(sheet.size,True)>512*1024**2)
            def encode(d):
                if strict:
                    return encode_video_texture(d,sheet,page[:-4],quality_lossless,strict_format=True)
                return encode_video_texture(d,sheet,page[:-4],quality_lossless)
            stage_resources(tx,[(f"{folder}/{page[:-4]}",encode)],expected=plan["hashes"],checksum=sha_of)
        if regional is not None:
            skel=R.skeleton(regional,float(size),duration,pop,clip,world_height=float(size)*fh/fw,offset_y=offset_y)
            atlas="\n".join(gen_atlas(name,p["size"],p["regions"]) for name,p in zip(native_pages,regional["pages"]))
            R.verify(json.loads(skel),clip,parse_pages(atlas),regional,duration)
            for i,name in enumerate(native_pages):
                with R.pack(quality_frames,regional,i) as sheet:
                    texture(name,sheet)
        else:
            names=attachment_names(mapping)
            skel=gen_skeleton(float(size),float(size)*fh/fw,names,duration,pop,animation_name=clip,offset_y=offset_y)
            parts=[]
            all_regions=[]
            for p in item["standard"]:
                a,b=p["start"],p["end"]
                from vh_engine.imaging.memory_budget import check
                check(texture_bytes(p["size"],True)*3+64*1024**2,f"{quality} atlas encoding")
                sheet,_,_,regions=F.pack(quality_frames[a:b],premultiply=True,cols=p["cols"])
                with sheet:
                    if sheet.size!=p["size"]:
                        raise VHError("Native atlas differs from validated plan.")
                    regions=[(f"frame_{a+i}",x,y,w,h) for i,(_,x,y,w,h) in enumerate(regions)]
                    from vh_engine.imaging.render_plan import texture_canvas
                    with texture_canvas(sheet,quality_lossless) as canvas:
                        parts.append(gen_atlas(p["name"],canvas.size,regions))
                        all_regions.extend(regions)
                        texture(p["name"],canvas)
            atlas="\n".join(parts)
            verify(skel,clip,all_regions,names,duration)
            parse_pages(atlas)
        stage_resources(tx,[(f"{base}/P{card}JS",lambda d:replace_textasset(d,skel)),
                            (f"{folder}/P{card}.atlas",lambda d:replace_textasset(d,atlas))],
                        expected=plan["hashes"],checksum=sha_of)
        item["source"]=None
    stage_resources(tx,[(f"{C.base(card)}/P{card}Timeline",
                         lambda d:stretch_native_timeline(d,round(duration+.1,3),clip))],
                    expected=plan["hashes"],checksum=sha_of)
    hd=quality_plans[C.HD]
    full=hd["regional"]
    tx.rec.meta={"source":str(source),"frames":len(hd["mapping"]),"cell":cell,
                 "duration":duration,"size":size,"pop":pop,"offset_y":offset_y,"native_video":True,
                 "frame_pixels":[fw,fh],"sheets":sheets,"quality_strategies":strategies,
                 "lossless":lossless,"sd_lossless":quality_plans[C.SD]["lossless"],"quality_formats":formats,"sd_scale":sd_scale,
                 "regional_atlas":any(v=="regional" for v in strategies.values()),
                 "atlas_frames":len(set(hd["mapping"])),
                 "original_hashes":plan["hashes"],"recipe":recipe,"group":getattr(ctx.game,"group",None)}
    if len(sheets[C.HD])==1:
        tx.rec.meta["sheet"]=sheets[C.HD][0]
    if full is not None:
        tx.rec.meta.update(atlas_regions=len(full["entries"]),region_slots=len(full["rects"]))
    return commit(tx,plan)


def check_texture_budget(n, width, height, lossless=False, columns=None):
    cols, rows = F.grid(n, width, height, columns)
    if lossless and cols * width * rows * height * 4 > 512 * 1024 * 1024:
        raise VHError(f"RGBA32 atlas {cols*width}x{rows*height} ({cols*width*rows*height*4/1024**2:.1f} MiB) exceeds 512 MiB per page. Choose fewer frames, a lower resolution or BC7 compression; VH will not reduce quality automatically.")
    return cols, rows


def texture_bytes(size,lossless):
    w,h=size
    return w*h*4 if lossless else ((w+3)//4)*((h+3)//4)*16


def encode_video_texture(data, image, name, lossless, *, strict_format=False):
    if strict_format:
        return replace_texture(data,image,name=name,bc7=not lossless,strict_format=True)
    if lossless:
        return replace_texture(data, image, name=name, bc7=False)
    return replace_texture(data, image, name=name)


def scaled_size(base, percent):
    """Convert a relative display size to skeleton width, without resampling."""
    from math import isfinite
    if not isfinite(base) or base <= 0 or not isfinite(percent) or not 25 <= percent <= 200:
        raise VHError("Animation size must be between 25% and 200% of a positive base width")
    return round(base * percent / 100)


def resolve_pop(mode, pop, motion_options=None):
    """Explicit runtime zoom must not be overridden by a custom entrance."""
    if pop is not None:
        return bool(pop)
    return mode not in ('full','white') and (motion_options or {}).get('entrance','none') == 'none'


def apply(ctx, card: int, source, n=120, cell=1080, duration=4.8, size=None, mode="full",
          sharp=False, pop=None, donor=C.DEFAULT_DONOR, sd_scale=0.5, preview_dir=None,
          replace_existing=False, key_options=None, motion_options=None, lossless=False, matte_options=None, preview_cache=None, reuse_exact_frames=True, reuse_static_regions=True, sd_lossless=None, offset_y=0, save_source=False):
    """Prepare the requested cut-in. Full-frame and subject modes use different default widths; explicit zoom settings take precedence."""
    if type(offset_y) is not int or not -50<=offset_y<=50:
        raise VHError("Vertical position must be between -50 and 50 percent.")
    if type(lossless) is not bool or (sd_lossless is not None and type(sd_lossless) is not bool):
        raise VHError("Invalid HD/SD texture format.")
    if type(reuse_static_regions) is not bool:
        raise VHError("Invalid static region reuse option.")
    if type(reuse_exact_frames) is not bool:
        raise VHError("Invalid exact frame reuse option.")
    if matte_options is not None:
        from vh_engine.imaging.matting import validate
        matte_options = validate(matte_options)
        if mode != "matte":
            raise VHError("AI matte settings require Subject cut-out mode.")
    if preview_dir:
        from pathlib import Path
        Path(preview_dir).mkdir(parents=True, exist_ok=True)
    ctx.guard()
    if not 0 < duration <= MAX_DURATION:
        raise VHError(f"duration must be between 0 and {MAX_DURATION}s")
    if n < 2 or (cell != 0 and cell < 4) or not 0 < sd_scale <= 1:
        raise VHError("invalid frame count, cell size or SD scale")
    size = size or (FULL_SIZE if mode == "full" else 2750)
    if motion_options:
        from vh_engine.imaging.motion import validate
        motion_options = validate(motion_options)
    pop = resolve_pop(mode, pop, motion_options)
    cloned = C.is_cloned(ctx, card)
    native = bool(replace_existing)
    native_plan = None
    if native:
        from vh_engine.ops.video.native import plan
        native_plan = plan(ctx, card)
        log.info("Replacing P%s's own cut-in in place; no donor, no gate or manifest change", card)
    elif not cloned:
        if C._ours(ctx, card):
            raise VHError(f"{card} already has a cut-in from this tool. Remove it first or use its editable clone.")
        from vh_engine.core.gate import CutinGate
        if card in CutinGate(ctx.game).mrks():
            raise VHError(f"{card} already has a game cut-in. Select Replace existing cut-in (no donor). "
                               "For a template-based replacement, Clone a DIFFERENT donor with the replace checkbox first.")
        if card == donor:
            raise VHError("target and donor are the same card; use Replace existing cut-in for an existing animation")



    if type(save_source) is not bool:
        raise VHError("Invalid save source option.")
    recipe = None
    if native and save_source:
        from vh_engine.ops.autosync import save_recipe, resolve_settings
        recipe = save_recipe(ctx, card, source, dict(n=n, cell=cell, duration=duration, size=size,
                              mode=mode, sharp=sharp, pop=pop, offset_y=offset_y, sd_scale=sd_scale, key_options=key_options, motion_options=motion_options, lossless=lossless, sd_lossless=sd_lossless, reuse_exact_frames=reuse_exact_frames, reuse_static_regions=reuse_static_regions, **({"matte_options": matte_options} if matte_options is not None else {})))
    frame_source = ctx.journal.folder / recipe["source"] if recipe else source
    if recipe:
        motion_options = resolve_settings(ctx, recipe).get("motion_options")
    frame_kwargs = {"key_options": key_options} if key_options is not None else {}
    if matte_options is not None:
        frame_kwargs["matte_options"] = matte_options
    if motion_options:
        frame_kwargs.update(duration=duration,motion_options=motion_options)
    frames=None
    if preview_cache:
        from vh_engine.ops.video import preview_cache as cached
        try:
            inputs=cached.input_signature(frame_source,n,cell,mode,sharp,key_options,duration,motion_options,matte_options)
            frames=cached.load(preview_cache,inputs)
        except (OSError,ValueError,TypeError) as exc:
            log.info("Preview cache unavailable: %s",exc)
        if frames is None:
            step("No valid preview cache; processing original source")
    if frames is None:
        frames = make_frames(frame_source, n, cell, mode, sharp=sharp, **frame_kwargs)
    if native:
        step("Native atlas layout: %s | HD=%s | SD=%s | SD scale=%.2f",", ".join(f"{q}: {len(p)} page(s)" for q,p in native_plan["pages"].items()),"RGBA32" if lossless else "BC7","RGBA32" if (lossless if sd_lossless is None else sd_lossless) else "BC7",sd_scale)
        quality_plans=_quality_plans(frames,native_plan,sd_scale,lossless,reuse_exact_frames,reuse_static_regions,sd_lossless)
        return _apply_quality_plans(ctx,card,source,frames,native_plan,quality_plans,cell,duration,size,pop,preview_dir,recipe,sd_scale,lossless,offset_y)
    from vh_engine.imaging.frame_reuse import plan as reuse_plan, attachment_names, verify
    frames,mapping=reuse_plan(frames,reuse_exact_frames,1)
    names=attachment_names(mapping)
    stored_count=len(frames)
    step("Atlas exact reuse: %d timeline samples, %d stored images, %d redundant cells avoided",len(names),stored_count,len(names)-stored_count)
    from vh_engine.imaging.render_plan import save_preview, scaled_atlas, stage_resources
    height, width = frames[0].shape[:2]
    cols,rows=check_texture_budget(len(frames), width, height, lossless)
    effective_sd=lossless if sd_lossless is None else sd_lossless
    sd_size=(cols*width,rows*height) if sd_scale==1 else tuple(max(4,int(x*sd_scale)//4*4) for x in (cols*width,rows*height))
    if effective_sd and texture_bytes(sd_size,True)>512*1024**2:
        raise VHError(f"SD RGBA32 atlas exceeds 512 MiB ({texture_bytes(sd_size,True)/1024**2:.1f} MiB). Choose SD BC7 or a smaller resolution.")
    from vh_engine.imaging.memory_budget import check
    check(cols*width*rows*height*12+64*1024**2,"Atlas encoding")
    sheet, _, _, regions = F.pack(frames, premultiply=True,cols=cols)
    save_preview(sheet, preview_dir, premultiplied=True, composite=F.preview_dark)
    clip_name = native_plan.get("animation_name", "animation") if native else "animation"
    skel = gen_skeleton(float(size), float(size) * height / width, names, duration, pop, animation_name=clip_name,offset_y=offset_y)
    verify(skel,clip_name,regions,names,duration)
    page = f"P{card}.png"

    if not cloned and not native:
        log.info("cloning %s from %s first", card, donor)
        C.clone(ctx, card, donor)
        if ctx.dry_run:

            log.info("[dry-run] then: replace skeleton + atlas + texture of P%s (%d frames)", card, len(names))
            return None
    tx = Tx(ctx, "cutin.video", card)
    dirs = native_plan["dirs"] if native else C.scale_dirs(tx.catalog, card)
    if not dirs:
        raise VHError(f"P{card}: can't find its scale folders in the manifest")
    step("packing the cut-in textures for P%s (texture compression, can take a minute)", card)
    import gc
    gc.collect()
    expected = native_plan['hashes'] if native else None
    prefix = C.base(card)
    try:
        for quality in sorted(dirs, key=lambda value: value != C.SD):
            base = '/'.join((prefix, quality))
            stem = f"{base}/{dirs[quality]}/P{card}"
            factor = sd_scale if quality == C.SD else 1
            from vh_engine.imaging.render_plan import texture_canvas
            q_lossless=effective_sd if quality==C.SD else lossless
            with scaled_atlas(sheet, regions, factor) as (texture, coordinates), texture_canvas(texture,q_lossless) as canvas:
                verify(skel,clip_name,coordinates,names,duration)
                atlas = gen_atlas(page, canvas.size, coordinates)
                strict=sd_lossless is not None or (not q_lossless and texture_bytes(canvas.size,True)>512*1024**2)
                def encode(data):
                    if strict:
                        return encode_video_texture(data,canvas,f'P{card}',q_lossless,strict_format=True)
                    return encode_video_texture(data,canvas,f'P{card}',q_lossless)
                operations = (
                    (f"{base}/P{card}JS", lambda data: replace_textasset(data, skel)),
                    (stem + '.atlas', lambda data: replace_textasset(data, atlas)),
                    (stem, encode),
                )
                stage_resources(tx, operations, expected=expected, checksum=sha_of)
        timeline = f"{prefix}/P{card}Timeline"
        stage_resources(tx, [(timeline, lambda data: stretch_native_timeline(data, round(duration + .1, 3), clip_name))],
                        expected=expected, checksum=sha_of)
    finally:
        dimensions = list(sheet.size)
        sheet.close()
    tx.rec.meta = {"source": str(source), "frames": len(names), "atlas_frames": stored_count, "cell": cell, "duration": duration,
                   "sheet": dimensions, "size": size, "pop": pop, "offset_y":offset_y, "frame_pixels": [width, height],
                   "lossless": lossless, "sd_lossless":effective_sd, "sd_scale": sd_scale}
    if native:
        from vh_engine.ops.video.native import commit
        tx.rec.meta.update({"native_video": True, "original_hashes": native_plan["hashes"], "recipe": recipe, "group": getattr(ctx.game, "group", None)})
        return commit(tx, native_plan)
    return tx.commit()

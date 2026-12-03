"""Experimental exact regional flipbook packing using native Spine region slots.

No fuzzy matching. A region's surrounding pixels are included in its identity
and stored as a guard for filtering. Limited to RGBA32; preserves every
existing native material/page, including separate SD and HD plans.
"""
import hashlib
import json
import math
import re
import numpy as np
from PIL import Image
from vh_engine.errors import VHError

GUARD=4
MAX_SIDE=16384
MAX_AREA=512*1024**2//4
MAX_TOTAL_AREA=2*MAX_AREA
MAX_PAGES=16
MAX_SLOTS=256
MAX_REGIONS=8192
MIN_SAVING=.25
SLOT=re.compile(r"vh_tile_(\d+)_(\d+)_(\d+)_(\d+)")


def patch(frame,rect):
    x,y,w,h=rect
    fh,fw=frame.shape[:2]
    g=GUARD
    view=frame[max(0,y-g):min(fh,y+h+g),max(0,x-g):min(fw,x+w+g)]
    pads=((max(0,g-y),max(0,y+h+g-fh)),(max(0,g-x),max(0,x+w+g-fw)),(0,0))
    return np.pad(view,pads,mode="edge") if any(v for pair in pads for v in pair) else np.ascontiguousarray(view)


def aligned(n):
    return (n+3)//4*4


def layout(entries,budget):
    sizes=[(aligned(r[2]+2*GUARD),aligned(r[3]+2*GUARD)) for _,r in entries]
    total=sum(w*h for w,h in sizes)
    if total>budget or not sizes:
        return None
    order=sorted(range(len(sizes)),key=lambda i:(-sizes[i][1],-sizes[i][0],i))
    widest=max(w for w,h in sizes)
    ideal=aligned(math.isqrt(total))
    widths={aligned(max(widest,int(ideal*k))) for k in (.75,1,1.25,1.5,2)}
    widths.update((2048,4096,8192,12288,16384))
    best=None
    for width in sorted(widths):
        if width<widest or width>MAX_SIDE:
            continue
        x=y=row=used=0
        points=[None]*len(entries)
        for i in order:
            w,h=sizes[i]
            if x+w>width:
                y+=row
                x=row=0
            points[i]=(x,y)
            x+=w
            used=max(used,x)
            row=max(row,h)
        height=y+row
        area=used*height
        if height<=MAX_SIDE and area<=budget and (best is None or area<best[0]):
            best=(area,used,height,points)
    return best


def page_layout(entries,budget,page_count):
    if not 1<=page_count<=MAX_PAGES or len(entries)<page_count:
        return None
    groups=[[] for _ in range(page_count)]
    areas=[0]*page_count
    order=sorted(range(len(entries)),key=lambda i:-(aligned(entries[i][1][2]+2*GUARD)*aligned(entries[i][1][3]+2*GUARD)))
    for i in order:
        q=min(range(page_count),key=lambda j:(areas[j],j))
        r=entries[i][1]
        groups[q].append(i)
        areas[q]+=aligned(r[2]+2*GUARD)*aligned(r[3]+2*GUARD)
    if max(areas)>MAX_AREA:
        return None
    result=[]
    total=0
    for group in groups:
        packed=layout([entries[i] for i in group],min(MAX_AREA,budget-total))
        if packed is None:
            return None
        area,aw,ah,points=packed
        total+=area
        regions=[(f"frame_{i}",x+GUARD,y+GUARD,entries[i][1][2],entries[i][1][3])
                 for i,(x,y) in zip(group,points)]
        result.append(dict(indices=group,points=points,size=(aw,ah),area=area,regions=regions))
    return result


def candidate(frames,mapping,tile,budget,page_count=1):
    h,w=frames[0].shape[:2]
    rects=[(x,y,min(tile,w-x),min(tile,h-y)) for y in range(0,h,tile) for x in range(0,w,tile)]
    if not 2<=len(rects)<=MAX_SLOTS:
        return None
    entries=[]
    tracks=[]
    buckets={}
    area=0
    for rect in rects:
        local=[]
        for i,frame in enumerate(frames):
            pixels=patch(frame,rect)
            key=(pixels.shape,hashlib.sha256(memoryview(pixels)).digest())
            matches=buckets.setdefault(key,[])
            index=next((j for j in matches if np.array_equal(pixels,patch(frames[entries[j][0]],entries[j][1]))),None)
            if index is None:
                index=len(entries)
                entries.append((i,rect))
                matches.append(index)
                area+=aligned(rect[2]+2*GUARD)*aligned(rect[3]+2*GUARD)
                if area>budget or len(entries)>MAX_REGIONS:
                    return None
            local.append(index)
        tracks.append([local[i] for i in mapping])
    pages=page_layout(entries,budget,page_count)
    if pages is None:
        return None
    area=sum(p["area"] for p in pages)
    regions=[r for p in pages for r in p["regions"]]
    return dict(rects=rects,entries=entries,tracks=tracks,regions=regions,
                pages=pages,points=pages[0]["points"],size=pages[0]["size"],
                area=area,frame_size=(w,h))


def choose(frames,mapping,minimum_bytes=64*1024**2,page_count=1,*,min_saving=MIN_SAVING,baseline_area=None):
    """Require meaningful savings versus the ordinary atlas for this quality."""
    from vh_engine.imaging.media import grid_layout
    h,w=frames[0].shape[:2]
    if not 1<=page_count<=MAX_PAGES or len(frames)<page_count:
        return None
    baseline=0
    for i in range(page_count):
        n=(i+1)*len(frames)//page_count-i*len(frames)//page_count
        try:
            cols,rows=grid_layout(n,w,h)
            baseline+=cols*rows*w*h
        except ValueError:
            baseline+=n*w*h
    if baseline_area is not None:
        baseline=baseline_area
    if baseline*4<minimum_bytes or len(frames)<2:
        return None
    if not 0<=min_saving<1:
        raise VHError("Invalid regional savings threshold.")
    budget=min(MAX_TOTAL_AREA,page_count*MAX_AREA,int(baseline*(1-min_saving)))
    best=None
    for tile in (512,384,320,256,224,192,160,128):
        result=candidate(frames,mapping,tile,budget,page_count)
        if result is not None and (best is None or result["area"]<best["area"]):
            best=result
            budget=min(budget,result["area"]-1)
    if best is not None:
        best["baseline"]=baseline
    return best


def pack(frames,plan,page_index=0):
    from vh_engine.imaging.memory_budget import check
    page=plan["pages"][page_index]
    check(page["area"]*4+64*1024**2,"Regional atlas")
    image=Image.new("RGBA",page["size"])
    try:
        for index,(x,y) in zip(page["indices"],page["points"]):
            i,rect=plan["entries"][index]
            pixels=patch(frames[i],rect).copy()
            pixels[...,:3]=(pixels[...,:3].astype(np.uint16)*pixels[...,3:4].astype(np.uint16)//255).astype(np.uint8)
            image.paste(Image.fromarray(pixels),(x,y))
        return image
    except BaseException:
        image.close()
        raise


def skeleton(plan,width,duration,pop,clip,*,world_height=None,offset_y=0):
    from vh_engine.formats.serialization import skeleton_text
    fw,fh=plan["frame_size"]
    scale=width/fw
    height=fh*scale if world_height is None else world_height
    sy=height/fh
    count=len(plan["tracks"][0])
    doc=json.loads(skeleton_text(width,height,[f"frame_{i}" for i in range(count)],duration,pop,offset_y=offset_y))
    animation=doc["animations"]["animation"]
    animation["slots"]={}
    doc["slots"]=[]
    attachments={}
    for rect,track in zip(plan["rects"],plan["tracks"]):
        x,y,w,h=rect
        slot=f"vh_tile_{x}_{y}_{w}_{h}"
        names=[f"frame_{i}" for i in track]
        geometry=dict(x=(x+w/2-fw/2)*scale,y=(fh/2-y-h/2)*sy,width=w*scale,height=h*sy)
        doc["slots"].append(dict(name=slot,bone="Body",attachment=names[0]))
        attachments[slot]={name:dict(geometry) for name in dict.fromkeys(names)}
        animation["slots"][slot]={"attachment":[dict(time=round(i*duration/max(1,count-1),4),name=name) for i,name in enumerate(names)]}
    doc["skins"][0]["attachments"]=attachments
    if clip!="animation":
        doc["animations"][clip]=animation
    # A distinct native skeleton hash avoids reuse of the old single-slot data.
    doc["skeleton"]["hash"]=hashlib.sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest()[:11]
    return json.dumps(doc,separators=(",",":"),allow_nan=False)


def is_regional(doc):
    return isinstance(doc,dict) and bool(doc.get("slots")) and all(SLOT.fullmatch(s.get("name","")) for s in doc["slots"])


def read_tracks(doc,clip,pages):
    """Validate complete disjoint native tiles and synchronized attachment keys."""
    if not is_regional(doc) or len(doc["slots"])>MAX_SLOTS:
        raise VHError("Not a supported regional VH skeleton.")
    located={name:(page,bounds) for page,p in pages.items() for name,bounds in p["regions"].items()}
    slots=doc["animations"][clip]["slots"]
    skin=doc["skins"][0]["attachments"]
    rects=[]
    tracks=[]
    times=None
    used=set()
    for s in doc["slots"]:
        name=s["name"]
        rect=tuple(map(int,SLOT.fullmatch(name).groups()))
        x,y,w,h=rect
        if min(w,h)<1:
            raise VHError("Invalid regional geometry.")
        keys=slots[name]["attachment"]
        tt=[float(k["time"]) for k in keys]
        if not 2<=len(tt)<=600 or not all(math.isfinite(t) for t in tt) or tt[0]!=0 or tt[-1]>60 or any(b<=a for a,b in zip(tt,tt[1:])):
            raise VHError("Invalid regional timing.")
        if times is None:
            times=tt
        elif times!=tt:
            raise VHError("Unsynchronized regional tracks.")
        track=[k["name"] for k in keys]
        if s["attachment"]!=track[0] or set(skin[name])!=set(track):
            raise VHError("Invalid regional skin.")
        for region in set(track):
            if region not in located or located[region][1][2:]!=(w,h):
                raise VHError("Missing or incorrectly sized regional attachment.")
        used.update(track)
        rects.append(rect)
        tracks.append(track)
    fw=max(x+w for x,y,w,h in rects)
    fh=max(y+h for x,y,w,h in rects)
    if fw>MAX_SIDE or fh>MAX_SIDE or fw*fh>64*1024**2 or sum(w*h for x,y,w,h in rects)!=fw*fh or used!=set(located):
        raise VHError("Invalid regional coverage.")
    for i,(x,y,w,h) in enumerate(rects):
        if any(x<X+W and X<x+w and y<Y+H and Y<y+h for X,Y,W,H in rects[:i]):
            raise VHError("Overlapping regional tiles.")
    return rects,tracks,times,(fw,fh),located


def verify(doc,clip,pages,plan,duration):
    rects,tracks,times,size,_=read_tracks(doc,clip,pages)
    count=len(plan["tracks"][0])
    if (rects!=plan["rects"] or tracks!=[[f"frame_{i}" for i in track] for track in plan["tracks"]]
            or size!=plan["frame_size"] or times!=[round(i*duration/(count-1),4) for i in range(count)]):
        raise VHError("Regional atlas validation failed. No game files written.")


def decode(doc,clip,pages,load,limit=480):
    """Diagnostic playback of every actual stored temporal sample."""
    rects,tracks,times,size,located=read_tracks(doc,clip,pages)
    from contextlib import ExitStack
    from vh_engine.imaging.memory_budget import check
    if len(pages)>MAX_PAGES or sum(p["size"][0]*p["size"][1] for p in pages.values())>MAX_TOTAL_AREA:
        raise VHError("Regional preview exceeds atlas budget.")
    if len({p["pma"] for p in pages.values()})!=1:
        raise VHError("Inconsistent regional alpha mode.")
    check(sum(p["size"][0]*p["size"][1]*4 for p in pages.values())+size[0]*size[1]*12+len(times)*limit*limit*4,"Regional preview")
    output=[]
    with ExitStack() as stack:
        sheets={name:stack.enter_context(load(name)) for name in pages}
        if any(sheet.size!=pages[name]["size"] for name,sheet in sheets.items()):
            raise VHError("Regional texture dimensions changed.")
        for i in range(len(times)):
            canvas=Image.new("RGBA",size)
            for (x,y,w,h),track in zip(rects,tracks):
                page,(u,v,tw,th)=located[track[i]]
                with sheets[page].crop((u,v,u+tw,v+th)) as region:
                    canvas.paste(region,(x,y))
            if next(iter(pages.values()))["pma"]:
                canvas=Image.frombytes("RGBa",canvas.size,canvas.tobytes()).convert("RGBA")
            canvas.thumbnail((limit,limit),Image.Resampling.LANCZOS)
            output.append(canvas)
    return output,times,size

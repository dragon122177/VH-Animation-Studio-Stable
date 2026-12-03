"""Calibratable diagnostic viewport, using emitted Spine transforms.

Not a Unity camera emulator. All adjustments are skeleton-only; no atlas pixels
are resampled for export. Bounds use full-resolution alpha data from the worker.
"""
import json
from functools import lru_cache
from PIL import Image,ImageDraw
from vh_engine.formats.serialization import skeleton_text


@lru_cache(maxsize=32)
def _keys(width,height,duration,pop,offset_y):
    doc=json.loads(skeleton_text(width,height,["frame_0","frame_1"],duration,pop,offset_y=offset_y))
    bones=doc["animations"]["animation"].get("bones",{})
    return (bones.get("root",{}).get("scale",[]),
            bones.get("Body",{}).get("translate",[]),doc["bones"][1].get("y",0))


def _bezier(t,a,b,c,d):
    u=1-t
    return u*u*u*a+3*u*u*t*b+3*u*t*t*c+t*t*t*d


def _scale(keys,t):
    if not keys:
        return 1.
    if t<=keys[0]["time"]:
        return keys[0]["x"]
    for a,b in zip(keys,keys[1:]):
        if t<=b["time"]:
            curve=a.get("curve")
            if curve:
                lo,hi=0.,1.
                for _ in range(25):
                    mid=(lo+hi)/2
                    if _bezier(mid,a["time"],curve[0],curve[2],b["time"])<t:
                        lo=mid
                    else:
                        hi=mid
                return _bezier((lo+hi)/2,a["x"],curve[1],curve[3],b["x"])
            fraction=(t-a["time"])/(b["time"]-a["time"])
            return a["x"]+(b["x"]-a["x"])*fraction
    return keys[-1]["x"]


def pose(width,height,duration,pop,offset_y,t):
    """Root uniform scale and Body displacement (positive Y = up)."""
    scale,drift,setup=_keys(width,height,duration,pop,offset_y)
    t=max(0.,min(duration,t))
    y=setup
    if drift:
        a,b=drift
        fraction=min(1.,max(0.,t/b["time"])) if b["time"] else 0.
        y+=a["y"]+(b["y"]-a["y"])*fraction
    return _scale(scale,t),y


def time_at(i,count,duration):
    return round(i*duration/max(1,count-1),4)


def bounds(stats,width,duration,pop,offset_y,i,count,hold=False):
    """World rectangle in screen-oriented coordinates (positive Y = down).

    During each attachment hold interval the monotone scale and vertical
    translation are bounded independently, conservatively covering intermediate
    poses even when the product has an interior extremum.
    """
    a=stats[i]
    if a["bbox"] is None:
        return None
    fw,fh=a["width"],a["height"]
    height=width*fh/fw
    l,t,r,b=a["bbox"]
    x1,x2=(l/fw-.5)*width,(r/fw-.5)*width
    y1,y2=(t/fh-.5)*height,(b/fh-.5)*height
    p=pose(width,height,duration,pop,offset_y,time_at(i,count,duration))
    q=pose(width,height,duration,pop,offset_y,time_at(min(count-1,i+1),count,duration)) if hold else p
    scales=(p[0],q[0])
    shifts=(p[1],q[1])
    xs=[x*s for x in (x1,x2) for s in scales]
    ys=[(y-d)*s for y in (y1,y2) for d in shifts for s in scales]
    return min(xs),min(ys),max(xs),max(ys)


def clipped_frames(stats,width,duration,pop,offset_y,viewport,margin=0):
    vw,vh,cy=viewport
    left,right=-vw*(.5-margin),vw*(.5-margin)
    top,bottom=cy-vh*(.5-margin),cy+vh*(.5-margin)
    result=[]
    for i in range(len(stats)):
        box=bounds(stats,width,duration,pop,offset_y,i,len(stats),hold=True)
        if box and (box[0]<left or box[1]<top or box[2]>right or box[3]>bottom):
            result.append(i)
    return result


def fit_percent(stats,base,duration,pop,offset_y,viewport,current,margin=.05):
    """Find largest safe integer percentage up to current; never auto-enlarge."""
    for percent in range(int(current),24,-1):
        if not clipped_frames(stats,round(base*percent/100),duration,pop,offset_y,viewport,margin):
            return percent
    return None


def render(image,stat,width,duration,pop,offset_y,t,viewport,safe=True,limit=460):
    """Bounded diagnostic raster, preserving source pixels outside the viewport."""
    vw,vh,cy=viewport
    ratio=limit/max(vw,vh)
    w,h=max(1,round(vw*ratio)),max(1,round(vh*ratio))
    world_h=width*stat["height"]/stat["width"]
    s,y=pose(width,world_h,duration,pop,offset_y,t)
    # Map output pixel centers back into the source thumbnail. No giant
    # intermediate image, even when the user intentionally zooms far in.
    sx=w/vw
    sy=h/vh
    dw=width*s*sx
    dh=world_h*s*sy
    left=(w-dw)/2
    top=(h-dh)/2-(y*s+cy)*sy
    result=image.transform((w,h),Image.Transform.AFFINE,
        (image.width/dw,0,-left*image.width/dw,0,image.height/dh,-top*image.height/dh),
        resample=Image.Resampling.BICUBIC,fillcolor=(0,0,0,0))
    return result


def draw_guides(image,margin=.05,clipped=False):
    draw=ImageDraw.Draw(image)
    w,h=image.size
    x,y=round(w*margin),round(h*margin)
    color="#8ee3d3"
    draw.rectangle((x,y,w-1-x,h-1-y),outline=color,width=1)
    draw.rectangle((0,0,w-1,h-1),outline="#ff7070" if clipped else "#b0c4de",width=2)
    return image

"""Read-only diagnostic 2D Spine preview, not the Spine/Unity runtime.

Supports common region/mesh attachments and basic animated bone transforms.
Unsupported constraints, deform, draw-order, tint and shaders are not simulated.
A texture-page fallback is explicit, never presented as animation.
"""
import math
import numpy as np
from PIL import Image
from vh_engine.errors import VHError
from vh_engine import progress

MAX_REGIONS=1024
MAX_TEXTURE_PIXELS=64*1024**2
MAX_REGION_BYTES=256*1024**2


def parse(text):
    pages={}
    page=region=None
    for raw in text.splitlines():
        line=raw.strip()
        if not line:
            continue
        if ":" not in line:
            if line.lower().endswith(".png"):
                if "/" in line or "\\" in line or line in pages:
                    raise VHError("Invalid atlas page name.")
                page={"regions":{},"pma":False}
                pages[line]=page
                region=None
            elif page is not None:
                if line in page["regions"]:
                    raise VHError("Duplicate atlas region.")
                region={}
                page["regions"][line]=region
            else:
                raise VHError("Invalid atlas header.")
        elif page is not None:
            key,value=(v.strip() for v in line.split(":",1))
            target=page if region is None else region
            target[key]=value
    if not pages or len(pages)>16 or sum(len(p["regions"]) for p in pages.values())>MAX_REGIONS:
        raise VHError("Unsupported atlas size.")
    return pages


def ints(value,count):
    out=tuple(int(x.strip()) for x in value.split(","))
    if len(out)!=count:
        raise ValueError("Invalid atlas coordinates.")
    return out


def page_thumbs(pages,load):
    """Show actual texture pages even when attachment metadata is unsupported."""
    out=[]
    for name,page in pages.items():
        with load(name) as source:
            if source.width*source.height>MAX_TEXTURE_PIXELS:
                raise VHError("Atlas page exceeds preview memory budget.")
            image=source.convert("RGBA")
            if str(page.get("pma")).lower()=="true":
                image=Image.frombytes("RGBa",image.size,image.tobytes()).convert("RGBA")
            image.thumbnail((480,480),Image.Resampling.LANCZOS)
            out.append((name,image))
    return out


def texture_regions(pages,load,checkpoint=None):
    regions={}
    thumbs=[]
    total=region_bytes=0
    for name,page in pages.items():
        progress.step("Reading atlas "+name)
        with load(name) as source:
            sheet=source.convert("RGBA")
            total+=sheet.width*sheet.height
            if total>MAX_TEXTURE_PIXELS:
                raise VHError("Atlas preview exceeds texture memory budget.")
            pma=str(page.get("pma")).lower()=="true"
            if pma:
                sheet=Image.frombytes("RGBa",sheet.size,sheet.tobytes()).convert("RGBA")
            thumb=sheet.copy()
            thumb.thumbnail((480,480),Image.Resampling.LANCZOS)
            thumbs.append((name,thumb))
            if checkpoint is not None:
                checkpoint(name,thumb)
            for key,meta in page["regions"].items():
                if key in regions:
                    raise VHError("Ambiguous atlas region: "+key)
                if "bounds" in meta:
                    x,y,w,h=ints(meta["bounds"],4)
                else:
                    x,y=ints(meta["xy"],2)
                    w,h=ints(meta["size"],2)
                rotation={"false":0,"true":90}.get(meta.get("rotate","false"))
                if rotation is None:
                    rotation=int(meta["rotate"])
                if rotation not in (0,90,180,270):
                    continue
                pw,ph=(h,w) if rotation in (90,270) else (w,h)
                if min(x,y)<0 or min(w,h)<=0 or x+pw>sheet.width or y+ph>sheet.height:
                    raise VHError("Atlas region outside texture.")
                image=sheet.crop((x,y,x+pw,y+ph))
                if rotation:
                    image=image.rotate(-rotation,expand=True)
                if "offsets" in meta:
                    ox,oy,ow,oh=ints(meta["offsets"],4)
                else:
                    ox,oy=ints(meta.get("offset","0,0"),2)
                    ow,oh=ints(meta.get("orig",f"{w},{h}"),2)
                if min(ow,oh)<=0 or max(ow,oh)>8192 or min(ox,oy)<0 or ox+w>ow or oy+h>oh:
                    continue
                # Bound decoded region memory even for heavily trimmed atlases.
                if ow*oh>8*1024**2:
                    continue
                canvas=Image.new("RGBA",(ow,oh))
                canvas.paste(image,(ox,oh-oy-h))
                canvas.thumbnail((1024,1024),Image.Resampling.LANCZOS)
                region_bytes+=canvas.width*canvas.height*4
                if region_bytes>MAX_REGION_BYTES:
                    raise VHError("Reconstructed atlas regions exceed preview memory budget.")
                regions[key]=np.asarray(canvas).copy()
    return regions,thumbs


def sample(keys,t,fields,default):
    if not keys or t<float(keys[0].get("time",0)):
        return np.array(default,dtype=float)
    prev=keys[0]
    for nxt in keys[1:]:
        end=float(nxt.get("time",0))
        if t<end:
            start=float(prev.get("time",0))
            f=0 if prev.get("curve")=="stepped" else max(0,min(1,(t-start)/max(1e-9,end-start)))
            a=np.array([prev.get(k,d) for k,d in zip(fields,default)],float)
            b=np.array([nxt.get(k,d) for k,d in zip(fields,default)],float)
            return a+(b-a)*f
        prev=nxt
    return np.array([prev.get(k,d) for k,d in zip(fields,default)],float)


def matrix(x,y,rotation,sx=1,sy=1,shearx=0,sheary=0):
    r=math.radians(rotation+shearx)
    q=math.radians(rotation+90+sheary)
    return np.array([[math.cos(r)*sx,math.cos(q)*sy,x],
                     [math.sin(r)*sx,math.sin(q)*sy,y],[0,0,1]],float)


def world_bones(bones,tracks,t):
    result={}
    for bone in bones:
        name=bone["name"]
        tr=tracks.get(name,{})
        xy=sample(tr.get("translate"),t,("x","y"),(0,0))
        scale=sample(tr.get("scale"),t,("x","y"),(1,1))
        shear=sample(tr.get("shear"),t,("x","y"),(0,0))
        keys=tr.get("rotate",[])
        field="value" if keys and "value" in keys[0] else "angle"
        angle=sample(keys,t,(field,),(0,))[0]
        local=matrix(bone.get("x",0)+xy[0],bone.get("y",0)+xy[1],
                     bone.get("rotation",0)+angle,bone.get("scaleX",1)*scale[0],
                     bone.get("scaleY",1)*scale[1],bone.get("shearX",0)+shear[0],
                     bone.get("shearY",0)+shear[1])
        parent=bone.get("parent")
        result[name]=result[parent]@local if parent else local
    return result


def skin_attachments(doc):
    skins=doc.get("skins",{})
    if isinstance(skins,list):
        return next((s.get("attachments",{}) for s in skins if s.get("name")=="default"),{})
    return skins.get("default",{})


def points(mat,xy):
    arr=np.asarray(xy,float).reshape(-1,2)
    return (arr@mat[:2,:2].T)+mat[:2,2]


def mesh_vertices(att,mat,world,bones):
    uv=np.asarray(att["uvs"],float).reshape(-1,2)
    raw=att["vertices"]
    if len(raw)==2*len(uv):
        return uv,points(mat,raw)
    result=[]
    i=0
    for _ in uv:
        count=int(raw[i]);i+=1
        if not 1<=count<=32:
            raise ValueError("Invalid mesh weights.")
        xy=np.zeros(2)
        for _ in range(count):
            idx,x,y,w=raw[i:i+4];i+=4
            xy+=points(world[bones[int(idx)]["name"]],[[x,y]])[0]*w
        result.append(xy)
    if i!=len(raw):
        raise ValueError("Invalid mesh vertex data.")
    return uv,np.asarray(result)


def slot_name(slot,animation,t):
    name=slot.get("attachment")
    for key in animation.get("slots",{}).get(slot["name"],{}).get("attachment",[]):
        if float(key.get("time",0))>t:
            break
        name=key.get("name")
    return name


def drawables(doc,anim,regions,t):
    bones=doc.get("bones",[])
    world=world_bones(bones,anim.get("bones",{}),t)
    skins=skin_attachments(doc)
    output=[]
    for slot in doc.get("slots",[]):
        name=slot_name(slot,anim,t)
        att=skins.get(slot["name"],{}).get(name)
        if not isinstance(att,dict):
            continue
        image=regions.get(att.get("path",name))
        if image is None:
            continue
        mat=world[slot["bone"]]
        kind=att.get("type","region")
        if kind=="region":
            w,h=float(att.get("width",image.shape[1])),float(att.get("height",image.shape[0]))
            mat=mat@matrix(att.get("x",0),att.get("y",0),att.get("rotation",0),
                           att.get("scaleX",1),att.get("scaleY",1))
            xy=points(mat,[[-w/2,h/2],[w/2,h/2],[w/2,-h/2],[-w/2,-h/2]])
            uv=np.array([[0,0],[1,0],[1,1],[0,1]],float)
            triangles=[0,1,2,0,2,3]
        elif kind in ("mesh","skinnedmesh","weightedmesh"):
            uv,xy=mesh_vertices(att,mat,world,bones)
            triangles=att["triangles"]
        else:
            continue
        if len(triangles)%3 or len(triangles)>9000 or len(xy)>4096 or not np.isfinite(xy).all() or not np.isfinite(uv).all():
            continue
        color=slot.get("color","ffffffff")
        opacity=int(color[6:8],16)/255 if len(color)==8 else 1
        output.append((image,uv,xy,triangles,opacity))
    return output


def max_time(value):
    if isinstance(value,dict):
        return max([float(value.get("time",0))]+[max_time(v) for v in value.values()])
    if isinstance(value,list):
        return max([0]+[max_time(v) for v in value])
    return 0


def render_drawables(items,bounds,size=480):
    import cv2
    xmin,ymin,xmax,ymax=bounds
    scale=(size-12)/max(1,xmax-xmin,ymax-ymin)
    center=np.array([(xmin+xmax)/2,(ymin+ymax)/2])
    output=Image.new("RGBA",(size,size))
    for texture,uv,xy,triangles,opacity in items:
        dst=(xy-center)*np.array([scale,-scale])+size/2
        src=uv*np.array([texture.shape[1]-1,texture.shape[0]-1])
        # Composite a slot only once so shared triangle edges do not darken.
        layer=np.zeros((size,size,4),np.uint8)
        for j in range(0,len(triangles),3):
            ids=np.asarray(triangles[j:j+3],int)
            if min(ids)<0 or max(ids)>=len(src):
                continue
            a=src[ids].astype(np.float32)
            b=dst[ids].astype(np.float32)
            if abs(cv2.contourArea(a))<1e-5 or abs(cv2.contourArea(b))<1e-5:
                continue
            x0,y0=np.maximum(0,np.floor(b.min(axis=0)).astype(int))
            x1,y1=np.minimum(size,np.ceil(b.max(axis=0)).astype(int)+1)
            if x1<=x0 or y1<=y0:
                continue
            local=b-np.array([x0,y0],np.float32)
            transform=cv2.getAffineTransform(a,local)
            patch=cv2.warpAffine(texture,transform,(int(x1-x0),int(y1-y0)),flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
            mask=np.zeros(patch.shape[:2],np.uint8)
            cv2.fillConvexPoly(mask,np.rint(local*16).astype(np.int32),255,shift=4)
            visible=mask>0
            layer[y0:y1,x0:x1][visible]=patch[visible]
        if opacity<1:
            layer[...,3]=np.rint(layer[...,3]*opacity).astype(np.uint8)
        output.alpha_composite(Image.fromarray(layer))
    return output


def animate(doc,clip,regions):
    if clip not in doc.get("animations",{}):
        raise VHError("Timeline clip missing from skeleton.")
    if not 1<=len(doc.get("bones",[]))<=256 or len(doc.get("slots",[]))>256:
        raise VHError("Unsupported skeleton size.")
    anim=doc["animations"][clip]
    duration=max_time(anim)
    if not math.isfinite(duration) or duration<0 or duration>60:
        raise VHError("Unsupported clip duration.")
    count=max(2,min(36,math.ceil(duration*12)+1))
    times=np.linspace(0,max(duration,0.1),count).tolist()
    poses=[]
    triangles_total=0
    for t in times:
        pose=drawables(doc,anim,regions,t)
        triangles_total+=sum(len(item[3])//3 for item in pose)
        if triangles_total>100000:
            raise VHError("Mesh preview exceeds rendering budget.")
        poses.append(pose)
    vertices=[item[2] for pose in poses for item in pose]
    if not vertices:
        raise VHError("No supported visible attachments.")
    if sum(len(item[3])//3 for pose in poses for item in pose)>100000:
        raise VHError("Mesh preview exceeds rendering budget.")
    all_xy=np.concatenate(vertices,axis=0)
    bounds=(*all_xy.min(axis=0),*all_xy.max(axis=0))
    frames=[]
    for i,pose in enumerate(poses):
        frames.append(render_drawables(pose,bounds))
        progress.tick("Rendering approximate Spine pose",i+1,len(poses))
    if not any(f.getbbox() for f in frames):
        raise VHError("No visible reconstructed pose.")
    return frames,times

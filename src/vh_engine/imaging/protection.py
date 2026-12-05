"""Source-space manual protection shared by chroma and AI matte."""
import math
import numpy as np
from PIL import Image, ImageDraw
from vh_engine.errors import VHError

def validate_polygons(polygons):
    if not isinstance(polygons,(list,tuple)) or len(polygons)>32:
        raise VHError("At most 32 protect polygons are allowed.")
    result=[]
    for poly in polygons:
        if not isinstance(poly,(list,tuple)) or not 3<=len(poly)<=128:
            raise VHError("A protect polygon requires 3–128 points.")
        if any(not isinstance(p,(list,tuple)) or len(p)!=2 or
               any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in p) for p in poly):
            raise VHError("Invalid normalized protect coordinates.")
        points=[list(p) for p in poly]
        if len(set(map(tuple,points)))<3 or abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(points,points[1:]+points[:1])))<1e-8:
            raise VHError("Protect polygon has no area.")
        result.append(points)
    return result

def rasterize(shape, polygons):
    h,w=shape
    mask=Image.new("L",(w,h))
    draw=ImageDraw.Draw(mask)
    for poly in polygons:
        draw.polygon([(round(x*(w-1)),round(y*(h-1))) for x,y in poly],fill=255)
    return np.asarray(mask)!=0

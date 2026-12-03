"""Exact final RGBA storage reuse, without temporal decimation."""
import hashlib
import json
import numpy as np
from vh_engine.errors import VHError


def plan(frames,enabled=True,min_pages=1):
    if type(enabled) is not bool:
        raise VHError("Invalid exact frame reuse option.")
    if len(frames)<2:
        raise VHError("At least two animation samples are required.")
    shape=frames[0].shape
    if len(shape)!=3 or shape[2]!=4 or any(f.shape!=shape or f.dtype!=np.uint8 for f in frames):
        raise VHError("Expected equal-size final RGBA8 frames.")
    original=list(range(len(frames)))
    if not enabled:
        return list(frames),original
    unique=[]
    mapping=[]
    buckets={}
    for frame in frames:
        key=hashlib.sha256(memoryview(np.ascontiguousarray(frame))).digest()
        matches=buckets.setdefault(key,[])
        index=next((i for i in matches if np.array_equal(frame,unique[i])),None)
        if index is None:
            index=len(unique)
            unique.append(frame)
            matches.append(index)
        mapping.append(index)
    # Never remove or leave an empty mandatory native material/texture page.
    if len(unique)<min_pages:
        return list(frames),original
    return unique,mapping


def attachment_names(mapping):
    return [f"frame_{i}" for i in mapping]


def verify(skeleton,clip,regions,names,duration):
    doc=json.loads(skeleton)
    keys=doc["animations"][clip]["slots"]["frame"]["attachment"]
    expected=[(round(i*duration/max(1,len(names)-1),4),name) for i,name in enumerate(names)]
    actual=[(k["time"],k["name"]) for k in keys]
    atlas_names=[r[0] for r in regions]
    skin=doc["skins"][0]["attachments"]["frame"]
    if (actual!=expected or len(set(atlas_names))!=len(atlas_names)
            or set(atlas_names)!=set(names) or set(skin)!=set(names)):
        raise VHError("Atlas/timeline reference or timing validation failed. No game files written.")

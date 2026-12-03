import json
import numpy as np
from PIL import Image
from vh_engine.imaging import region_reuse as R
from vh_engine.formats.serialization import atlas_text
from vh_engine.ops.video.installed_preview import parse_pages


def test_exact_regional_roundtrip():
    rng=np.random.default_rng(42)
    base=rng.integers(0,256,(384,512,4),dtype=np.uint8)
    base[...,3]=255
    frames=[]
    for i in range(10):
        frame=base.copy()
        frame[15:40,20:60,0]=i
        frames.append(frame)
    mapping=list(range(10))+[2,2,0]
    plan=R.choose(frames,mapping,minimum_bytes=0)
    assert plan and plan["area"]<=plan["baseline"]*.75
    doc=json.loads(R.skeleton(plan,4800,2.3,True,"animation5"))
    atlas=parse_pages(atlas_text("P1.png",plan["size"],plan["regions"]))
    R.verify(doc,"animation5",atlas,plan,2.3)
    with R.pack(frames,plan) as sheet:
        decoded,times,size=R.decode(doc,"animation5",atlas,lambda _:sheet.copy(),limit=512)
    assert size==(512,384) and len(decoded)==len(mapping) and times[-1]==2.3
    assert all(np.array_equal(np.asarray(im),frames[i]) for im,i in zip(decoded,mapping))


def test_global_change_uses_standard():
    rng=np.random.default_rng(43)
    frames=[rng.integers(0,256,(256,384,4),dtype=np.uint8) for _ in range(8)]
    assert R.choose(frames,list(range(8)),minimum_bytes=0) is None


def test_guard_prevents_false_reuse_at_boundary():
    a=np.zeros((16,32,4),np.uint8)
    b=a.copy()
    b[3,16]=255
    assert np.array_equal(a[:,:16],b[:,:16])
    assert not np.array_equal(R.patch(a,(0,0,16,16)),R.patch(b,(0,0,16,16)))

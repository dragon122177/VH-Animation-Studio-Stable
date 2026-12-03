import json
import numpy as np
from vh_engine.imaging import region_reuse as R
from vh_engine.formats.serialization import atlas_text
from vh_engine.ops.video.installed_preview import parse_pages


def test_existing_page_count_and_exact_samples():
    rng=np.random.default_rng(37)
    base=rng.integers(0,256,(384,512,4),dtype=np.uint8)
    base[...,3]=255
    frames=[]
    for i in range(12):
        f=base.copy()
        f[20:42,20:42,0]=i
        frames.append(f)
    mapping=list(range(12))+[2,2,0]
    plan=R.choose(frames,mapping,minimum_bytes=0,page_count=3)
    assert plan is not None and len(plan["pages"])==3
    names=[f"P{i}.png" for i in range(3)]
    pages=parse_pages("\n".join(atlas_text(name,p["size"],p["regions"]) for name,p in zip(names,plan["pages"])))
    doc=json.loads(R.skeleton(plan,4800,2.3,True,"animation5"))
    R.verify(doc,"animation5",pages,plan,2.3)
    images={name:R.pack(frames,plan,i) for i,name in enumerate(names)}
    try:
        decoded,times,size=R.decode(doc,"animation5",pages,lambda n:images[n].copy(),limit=512)
        assert size==(512,384) and len(decoded)==len(mapping) and times[-1]==2.3
        assert all(np.array_equal(np.asarray(im),frames[i]) for im,i in zip(decoded,mapping))
    finally:
        for im in images.values():
            im.close()


def test_motion_fallback():
    rng=np.random.default_rng(38)
    frames=[rng.integers(0,256,(384,512,4),dtype=np.uint8) for _ in range(12)]
    assert R.choose(frames,list(range(12)),minimum_bytes=0,page_count=2) is None

import json
import numpy as np
import pytest
from vh_engine.imaging.frame_reuse import plan,attachment_names,verify
from vh_engine.formats.serialization import skeleton_text,atlas_text
from vh_engine.ops.video.installed_preview import parse_pages,frame_track,decode_frames
from vh_engine.imaging.media import assemble
from vh_engine.errors import VHError


def test_43_samples_exact_timing_and_pixels():
    a=np.full((8,8,4),255,np.uint8)
    b=a.copy();b[2,3,1]=254
    c=a.copy();c[0,0,3]=254
    original=[a,b,c,a,b]*8+[a,b,a]
    unique,mapping=plan(original)
    assert len(original)==len(mapping)==43 and len(unique)==3
    assert all(np.array_equal(unique[i],f) for f,i in zip(original,mapping))
    names=attachment_names(mapping)
    skeleton=skeleton_text(8,8,names,2.3,False,allow_reuse=True)
    legacy=skeleton_text(8,8,attachment_names(range(43)),2.3,False)
    def keys(s):return json.loads(s)["animations"]["animation"]["slots"]["frame"]["attachment"]
    assert [k["time"] for k in keys(skeleton)]==[k["time"] for k in keys(legacy)]
    assert keys(skeleton)[-1]["time"]==2.3
    sheet,_,_,regions=assemble(list(unique),False)
    verify(skeleton,"animation",regions,names,2.3)
    with pytest.raises(VHError,match="validation"):
        verify(skeleton,"animation",regions[:-1],names,2.3)
    pages=parse_pages(atlas_text("P1.png",sheet.size,regions).replace("pma:true","pma:false"))
    track,times,_=frame_track(json.loads(skeleton))
    decoded,_=decode_frames(pages,track,lambda _:sheet.copy())
    assert len(decoded)==43
    assert all(np.array_equal(np.asarray(im),f) for im,f in zip(decoded,original))


def test_all_identical_and_native_page_fallback():
    frame=np.zeros((8,8,4),np.uint8)
    frames=[frame.copy() for _ in range(43)]
    unique,mapping=plan(frames)
    assert len(unique)==1 and mapping==[0]*43
    for kwargs in ({"min_pages":2},{"enabled":False}):
        unique,mapping=plan(frames,**kwargs)
        assert len(unique)==43 and mapping==list(range(43))

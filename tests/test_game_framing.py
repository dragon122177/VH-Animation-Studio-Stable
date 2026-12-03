import json
import pytest
from PIL import Image
from vh_engine.imaging import framing as F
from vh_engine.formats.serialization import skeleton_text
from vh_engine.imaging import region_reuse as R


def test_zoom_and_offset_share_exported_keys():
    doc=json.loads(skeleton_text(2750,1948,["a","b"],4.8,True,offset_y=-10))
    bones=doc["animations"]["animation"]["bones"]
    assert [k["x"] for k in bones["root"]["scale"]]==[.7,.95,1.1]
    assert doc["bones"][1]["y"]==-194.8
    assert F.pose(2750,1948,4.8,True,-10,0)==(.7,-194.8-46.41)
    scale,y=F.pose(2750,1948,4.8,True,-10,4.8)
    assert scale==pytest.approx(1.1) and y==pytest.approx(-194.8+33.75)
    assert F.pose(2750,1948,4.8,False,0,2)==(1,0)
    with pytest.raises(ValueError):
        skeleton_text(100,100,["a","b"],1,True,offset_y=51)


def test_fit_checks_full_timeline_and_keeps_source():
    stats=[dict(width=100,height=100,bbox=(0,0,100,100))]*4
    vp=(4800,2700,0)
    assert F.clipped_frames(stats,2750,2.3,True,0,vp)
    percent=F.fit_percent(stats,2750,2.3,True,0,vp,100)
    assert percent is not None and percent<100
    assert not F.clipped_frames(stats,round(2750*percent/100),2.3,True,0,vp,.05)
    image=Image.new("RGBA",(100,100),(100,20,30,255))
    before=image.tobytes()
    out=F.render(image,stats[0],2750,2.3,True,0,2.3,vp)
    assert out.size==(460,259) and image.tobytes()==before
    assert F.clipped_frames([dict(width=100,height=100,bbox=None)]*2,2750,2.3,True,0,vp)==[]


def test_regional_offset_is_native_setup_translation():
    plan=dict(frame_size=(100,100),tracks=[[0,0]],rects=[(0,0,100,100)])
    doc=json.loads(R.skeleton(plan,2750,2.3,True,"animation",offset_y=-10))
    assert doc["bones"][1]["y"]==-275
    assert doc["animations"]["animation"]["bones"]["root"]["scale"][-1]["x"]==1.1

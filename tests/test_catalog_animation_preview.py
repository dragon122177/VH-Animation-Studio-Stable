import numpy as np
from PIL import Image
from vh_engine.spine.catalog_preview import parse,texture_regions,animate,world_bones


def test_region_motion():
    doc={"bones":[{"name":"root"}],"slots":[{"name":"slot","bone":"root","attachment":"image"}],
         "skins":[{"name":"default","attachments":{"slot":{"image":{"width":10,"height":10}}}}],
         "animations":{"animation":{"bones":{"root":{"translate":[{"x":0},{"time":1,"x":20}]}}}}}
    tex=np.full((10,10,4),255,np.uint8)
    frames,times=animate(doc,"animation",{"image":tex})
    assert len(frames)==len(times)>2
    assert frames[0].getbbox()[0]<frames[-1].getbbox()[0]
    assert times[-1]==1


def test_atlas_trim():
    pages=parse("P1.png\nsize: 4,4\npma: false\npart\nbounds: 0,0,2,2\noffsets: 1,1,4,4\n")
    regions,thumbs=texture_regions(pages,lambda _:Image.new("RGBA",(4,4),(200,20,10,255)))
    assert regions["part"].shape==(4,4,4)
    assert regions["part"][0,0,3]==0
    assert regions["part"][1,1].tolist()==[200,20,10,255]
    assert thumbs[0][0]=="P1.png"


def test_parent_transform():
    bones=[{"name":"root","x":5},{"name":"child","parent":"root","x":2}]
    assert world_bones(bones,{},0)["child"][0,2]==7

"""Synthetic tests for installed flipbook preview: page order, timing and PMA."""
import json
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.formats.serialization import atlas_text,skeleton_text
from vh_engine.ops.video.installed_preview import parse_pages,frame_track,frame_image,decode_frames


def test_multipage_track_order():
    atlas="\n".join([atlas_text("P1.png",(2,1),[("frame_0",0,0,1,1),("frame_2",1,0,1,1)]),
                     atlas_text("P1_2.png",(1,1),[("frame_1",0,0,1,1)])])
    pages=parse_pages(atlas)
    doc=json.loads(skeleton_text(10,10,["frame_0","frame_1","frame_2"],2,False))
    names,times,motion=frame_track(doc)
    def load(page):
        image=Image.new("RGBA",pages[page]["size"],(0,0,255,255))
        if page=="P1.png":
            image.putpixel((0,0),(255,0,0,255))
            image.putpixel((1,0),(0,255,0,255))
        return image
    frames,size=decode_frames(pages,names,load)
    assert times==[0,1,2] and not motion and size==(1,1)
    assert [f.getpixel((0,0)) for f in frames]==[(255,0,0,255),(0,0,255,255),(0,255,0,255)]


def test_pma_restores_edge_color():
    image=Image.new("RGBA",(1,1),(64,32,16,128))
    r,g,b,a=frame_image(image,(0,0,1,1),True).getpixel((0,0))
    assert a==128 and abs(r-128)<=1 and abs(g-64)<=1 and abs(b-32)<=1


def test_bounds_and_nonflipbook_rejected():
    with pytest.raises(VHError):
        parse_pages("P1.png\nsize:1,1\npma:true\nframe_0\nbounds:0,0,2,1")
    with pytest.raises(VHError,match="not a supported"):
        frame_track({"animations":{"animation":{"bones":{}}}})


def test_missing_frame_rejected():
    pages=parse_pages(atlas_text("P1.png",(1,1),[("frame_0",0,0,1,1)]))
    with pytest.raises(VHError,match="missing atlas region"):
        decode_frames(pages,["frame_0","frame_1"],lambda _:None)

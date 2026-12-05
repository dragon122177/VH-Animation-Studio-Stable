import numpy as np
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.imaging.protection import validate_polygons,rasterize
from vh_engine.ops.video.keying import ColorKey
from vh_engine.imaging.ai import segment_sequence

POLYGONS=[[[.2,.2],[.7,.2],[.7,.7],[.2,.7]]]

def test_native_protected_pixels():
    rgb=np.full((20,20,3),255,np.uint8)
    rgb[8:10,8:10]=[200,240,240]
    mask=rasterize(rgb.shape[:2],POLYGONS)
    result=ColorKey(dict(protect_masks=POLYGONS,despill=100,shrink=3,feather=3)).apply(rgb)
    assert np.array_equal(result[mask,:3],rgb[mask])
    assert np.all(result[mask,3]==255)
    assert result[0,0,3]==0

def test_ai_protected_pixels_repeated_frames():
    rgb=np.full((20,20,3),128,np.uint8)
    mask=rasterize(rgb.shape[:2],POLYGONS)
    def remove(image,session):
        return Image.new("RGBA",image.size)
    out=segment_sequence([rgb.copy(),rgb.copy()],remove,None,options=dict(keep_framing=True,protect_masks=POLYGONS))
    for frame in out:
        assert np.all(frame[mask,3]==255)
        assert np.array_equal(frame[mask,:3],rgb[mask])
        assert np.all(frame[~mask,3]==0)

@pytest.mark.parametrize("invalid",[[[[0,0],[1,1],[float("nan"),0]]],[[[0,0],[1,1],[2,0]]],[[[0,0],[.5,.5],[1,1]]]])
def test_invalid_polygons(invalid):
    with pytest.raises(VHError):
        validate_polygons(invalid)

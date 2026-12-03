import numpy as np
import pytest
from vh_engine.imaging.raster import dimensions, pad_rgb, resize_rgba
from vh_engine.ops.video import frames as F

@pytest.mark.parametrize('width,height,cell,expected',[(20,10,32,(32,16)),(10,20,32,(16,32)),(10,10,32,(32,32))])
def test_dimensions(width,height,cell,expected):
    assert dimensions(width,height,cell)==expected

def test_full_vs_square_geometry():
    f=np.zeros((10,20,3),np.uint8); f[:,5:15]=[20,60,90]
    square=F.opaque([f],16,False)[0]; full=F.opaque([f],16,True)[0]
    assert square.shape==(16,16,4) and np.all(square[...,:3]==[20,60,90])
    assert full.shape==(16,32,4) and np.all(full[...,3]==255)

def test_padding_ignores_hidden_colors_and_preserves_alpha():
    f=np.zeros((5,5,4),np.uint8); f[...,:3]=[255,255,255]; f[2,2]=[18,90,130,128]
    old=f.copy(); out=pad_rgb(f,2)
    assert tuple(out[2,0])==(18,90,130,0)
    assert tuple(out[0,0])==(255,255,255,0)
    assert np.array_equal(out[...,3],f[...,3]) and np.array_equal(f,old)
    assert np.array_equal(out[2,2],f[2,2])

def test_padding_does_not_mix_channels():
    f=np.zeros((1,3,4),np.uint8); f[0,0]=[200,0,0,255]; f[0,2]=[0,200,0,255]
    assert tuple(pad_rgb(f,1)[0,1]) in ((200,0,0,0),(0,200,0,0))

def test_bad_frames():
    with pytest.raises(ValueError): resize_rgba(np.zeros((0,2,4),np.uint8),12)
    with pytest.raises(ValueError): pad_rgb(np.zeros((2,2,4),np.uint8),-1)

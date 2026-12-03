from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest
from PIL import Image
from vh_engine.ops.video import frames as F
from vh_engine.errors import VHError


def source():
    f = np.full((80, 120, 3), 252, dtype=np.uint8)
    f[15:65, 30:90] = (40, 65, 95)
    f[25:55, 45:75] = (255, 255, 255)  # enclosed white clothing / hair
    f[14, 30:90] = 210  # antialiased boundary
    return f


def test_white_matte_preserves_white_inside():
    f=source(); a=F.white_matte(f)
    assert a.shape == (80,120,4)
    assert a[0,0,3] == 0 and a[40,60,3] == 255
    assert tuple(a[40,60,:3]) == (255,255,255)
    assert tuple(a[20,35]) == (40,65,95,255)
    assert 0 < a[14,45,3] < 255


def test_no_crop_and_no_rembg():
    from vh_engine.ops.video import cutin_flip as V
    f=source()
    with patch.object(F,'sample',return_value=[f.copy(),f.copy()]), patch.object(F,'_rembg',side_effect=AssertionError('AI must not be used')):
        a=V.make_frames('fake',2,80,mode='white',sharp=True)
    assert len(a)==2 and a[0].shape==(80,120,4)
    assert a[0][0,0,3]==0 and a[0][40,60,3]==255


@pytest.mark.parametrize('value, message', [(20,'No border-connected white'),(255,'no foreground')])
def test_invalid_white_source(value,message):
    with pytest.raises(VHError, match=message):
        F.white_frames([np.full((16,16,3),value,np.uint8)],16)


def test_native_sharpen_changes_rgb_but_not_alpha():
    f=np.full((64,96,4),255,np.uint8)
    f[:,:,:3]=100; f[:,48:,:3]=150; f[:,:4,3]=0
    f[:,4:6,3]=128
    a=F.sharpen([f.copy()],64)[0]
    assert np.array_equal(a[...,3],f[...,3])
    assert np.any(a[..., :3] != f[..., :3])
    assert np.array_equal(a[:,:7],f[:,:7])
    assert a.shape == f.shape
    assert F.sharpen_available()


def test_native_mp4_to_transparent_atlas(tmp_path):
    import cv2
    from vh_engine.ops.video import cutin_flip as V
    path=str(tmp_path/'test.mp4')
    writer=cv2.VideoWriter(path,cv2.VideoWriter_fourcc(*'mp4v'),8,(120,80))
    assert writer.isOpened()
    for _ in range(8): writer.write(cv2.cvtColor(source(),cv2.COLOR_RGB2BGR))
    writer.release()
    frames=V.make_frames(path,4,80,mode='white',sharp=True)
    assert len(frames)==4
    assert frames[0][0,0,3]==0 and frames[0][40,60,3]==255
    sheet,cols,rows,regions=F.pack(frames,premultiply=True)
    assert len(regions)==4 and sheet.getpixel((0,0))[3]==0


def test_full_sharpen_keeps_aspect_and_height():
    from vh_engine.ops.video import cutin_flip as V
    with patch.object(F,'sample',return_value=[source()]):
        a=V.make_frames('fake',1,80,mode='full',sharp=True)[0]
    assert a.shape == (80,120,4) and np.all(a[...,3]==255)

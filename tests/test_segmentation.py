import numpy as np
from PIL import Image
import pytest
from vh_engine.imaging.ai import segment_sequence, SegmentationError
from vh_engine.ops.video import frames as F


def image(x):
    a = np.zeros((8, 8, 3), np.uint8)
    a[2:4,x:x+2] = (5, 220, 15)
    return a


def fake(im, session):
    a = np.asarray(im)
    mask = np.where(a[...,1] > 0,255,0).astype(np.uint8)
    return Image.fromarray(np.dstack((a,mask)))


def test_shared_crop_and_green():
    frames = [image(1), image(5)]
    out = segment_sequence(frames, fake, None, 1)
    assert out[0].shape == out[1].shape == (6,6,4)
    assert np.array_equal(out[0][out[0][...,3]>0,:3], [[5,220,15]]*4)
    assert np.nonzero(out[0][...,3])[1].min() == 0
    assert np.nonzero(out[1][...,3])[1].min() == 4
    assert frames == [None,None]


def test_single_pixel():
    a = np.zeros((3,3,3),np.uint8);a[0,0] = (5,220,15)
    out = segment_sequence([a],fake,None,1)
    assert out[0].shape == (1,1,4) and out[0][0,0,3]==255


def test_no_foreground():
    with pytest.raises(SegmentationError,match='no character'):
        segment_sequence([np.zeros((3,3,3),np.uint8)],fake,None)


@pytest.mark.parametrize('pad',[0,float('nan'),5])
def test_invalid_pad(pad):
    with pytest.raises(SegmentationError): segment_sequence([image(1)],fake,None,pad)


def test_model_wrong_output():
    with pytest.raises(SegmentationError,match='frame 1'):
        segment_sequence([image(1)], lambda im,session: im,None)


def test_adapter(monkeypatch):
    monkeypatch.setattr(F,'_rembg',lambda:(fake,None))
    assert len(F.matte([image(1),image(3)]))==2

import numpy as np
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.imaging.ai import segment_sequence
from vh_engine.imaging.matting import validate,stabilize,refine_tiles,trimap


def test_exact_reuse_preserves_frames_and_rgb():
    frame=np.full((6,10,3),[200,30,80],np.uint8)
    changed=frame.copy()
    changed[1,1,0]+=1
    calls=[]
    def remove(im,session):
        rgb=np.asarray(im)
        calls.append(1)
        alpha=np.zeros(rgb.shape[:2],np.uint8)
        alpha[1:5,2:8]=127
        return Image.fromarray(np.dstack([rgb,alpha]))
    source=[frame,frame.copy(),changed]
    result=segment_sequence(source,remove,None,options={"keep_framing":True,"temporal":True})
    assert calls==[1,1]
    assert source==[None]*3
    assert len(result)==3 and result[0].shape==(6,10,4)
    assert result[0][2,3].tolist()==[200,30,80,127]
    result[0][2,3]=0
    assert result[1][2,3].tolist()==[200,30,80,127]


def test_temporal_only_stable_partial():
    rgb=np.zeros((1,5,3),np.uint8)
    old=rgb.copy()
    old[0,3]=255
    current=np.array([[0,255,120,120,120]],np.uint8)
    previous=np.array([[10,245,100,100,5]],np.uint8)
    assert stabilize(current,previous,rgb,old).tolist()==[[0,255,120,120,120]]


def test_refiner_only_unknown_tiles_and_keeps_known_alpha():
    rgb=np.zeros((32,32,3),np.uint8)
    alpha=np.zeros((32,32),np.uint8)
    alpha[10:14,10:14]=128
    calls=[]
    def predict(patch,guide):
        calls.append(patch.shape)
        return np.full(guide.shape,200,np.uint8)
    output=refine_tiles(rgb,alpha,predict,1,tile=8,context=2)
    unknown=trimap(alpha,1)==128
    assert 1<=len(calls)<16
    assert np.all(output[unknown]==200)
    np.testing.assert_array_equal(output[~unknown],alpha[~unknown])


def test_validate_defaults_and_bad_values():
    assert validate()["model"]=="isnet-anime"
    for options in ({"model":"remote"},{"edge":"arbitrary"},{"temporal":1},{"typo":True}):
        with pytest.raises(VHError):
            validate(options)


def test_weak_alpha_survives_refinement():
    rgb=np.zeros((12,12,3),np.uint8)
    alpha=np.zeros((12,12),np.uint8)
    alpha[4:8,4:8]=12
    output=refine_tiles(rgb,alpha,lambda r,g:np.zeros(g.shape,np.uint8),1,tile=4,context=2)
    np.testing.assert_array_equal(output,alpha)


def test_static_partial_smoothing():
    rgb=np.zeros((3,3,3),np.uint8)
    a=np.full((3,3),120,np.uint8)
    b=np.full((3,3),100,np.uint8)
    assert np.all(stabilize(a,b,rgb,rgb)==115)

import numpy as np
import pytest
from vh_engine.ops.video.keying import ColorKey, settings
from vh_engine.ops.video import frames as F
from vh_engine.ops.video.cutin_flip import make_frames
from vh_engine.ops.video.preview import sequence
from vh_engine.errors import VHError


def frame(dx=0, background=(255,255,255)):
    f=np.full((80,120,3),background,dtype=np.uint8)
    f[10:70,15:105]=(40,50,70)
    f[25:45,30+dx:50+dx]=background
    f[25:45,70:90]=background
    return f


def test_default_preserves_both():
    a=ColorKey().apply(frame())
    assert a[0,0,3]==0 and a[30,40,3]==255 and a[30,80,3]==255


def test_enclosed_removes_both():
    a=ColorKey({'enclosed':True}).apply(frame())
    assert a[30,40,3]==0 and a[30,80,3]==0


def test_remove_selected_hole_tracks_movement():
    key=ColorKey({'seeds':[['remove',40/119,30/79]]})
    for dx in (0,5,10):
        a=key.apply(frame(dx))
        assert a[30,40+dx,3]==0 and a[30,80,3]==255
    assert key.warnings==0


def test_protect_selected_region():
    key=ColorKey({'enclosed':True,'seeds':[['protect',80/119,30/79]]})
    a=key.apply(frame()); assert a[30,40,3]==0 and a[30,80,3]==255


def test_lost_region_does_not_switch_to_unrelated_white():
    key=ColorKey({'seeds':[['remove',40/119,30/79]]})
    key.apply(frame()); f=frame(); f[25:45,30:50]=40
    a=key.apply(f); assert a[30,80,3]==255 and key.warnings==1


def test_color_key_and_tolerance():
    f=frame(background=(0,255,0)); f[0,0]=(10,247,10)
    a=ColorKey({'color':[0,255,0],'tolerance':12}).apply(f)
    assert a[0,0,3]==0 and a[30,40,3]==255


def test_edges_optional():
    f=frame(); f[9,15:105]=210
    assert ColorKey({'edge':0}).apply(f)[9,30,3]==255
    assert 0<ColorKey({'edge':1}).apply(f)[9,30,3]<255


@pytest.mark.parametrize('opts',[{'edge':4},{'tolerance':101},{'color':[255,255]},{'seeds':[['remove',1.2,0]]}])
def test_validation(opts):
    with pytest.raises(VHError): settings(opts)


def test_preview_matches_build_and_does_not_write(monkeypatch,tmp_path):
    monkeypatch.setattr(F,'sample',lambda *a:[frame(i) for i in range(4)])
    opts={'seeds':[['remove',40/119,30/79]]}
    before,after,stats=sequence('unused',4,80,'white',True,opts)
    build=make_frames('unused',4,80,'white',sharp=True,key_options=opts)
    assert len(before)==len(after)==len(stats)==4
    for im,f in zip(after,build): assert np.array_equal(np.asarray(im),f)
    assert list(tmp_path.iterdir())==[]


def test_real_mp4_preview(tmp_path):
    import cv2
    p=tmp_path/'motion.mp4'; writer=cv2.VideoWriter(str(p),cv2.VideoWriter_fourcc(*'mp4v'),8,(120,80))
    assert writer.isOpened()
    for dx in range(8): writer.write(cv2.cvtColor(frame(dx),cv2.COLOR_RGB2BGR))
    writer.release(); before=p.read_bytes()
    original,processed,stats=sequence(p,8,80,'white',key_options={'seeds':[['remove',40/119,30/79]]})
    assert len(processed)==8 and all(im.getpixel((40+i,30))[3]==0 for i,im in enumerate(processed))
    assert all(im.getpixel((80,30))[3]==255 for im in processed)
    assert p.read_bytes()==before


@pytest.mark.parametrize('color,spill,art', [
    ((0,255,0),(65,200,65),(30,160,225)),
    ((255,0,255),(200,65,200),(40,180,70)),
    ((0,0,255),(65,65,200),(200,70,40)),
    ((255,0,0),(200,65,65),(30,160,225)),
    ((255,255,0),(200,200,65),(30,160,225)),
    ((255,255,255),(200,200,200),(30,160,225)),
])
def test_sampled_hue_refinement(color, spill, art):
    import cv2
    from vh_engine.ops.video.keying import refine
    a = np.zeros((24,24,4), np.uint8)
    a[:,:,:3] = color
    a[4:20,4:20] = (*art,255)
    a[4,4:20] = (*spill,255)
    bg = a[:,:,3] == 0
    protected = np.zeros_like(bg)
    protected[4,8] = True
    result = refine(a.copy(), bg, protected, color, dict(despill=100,feather=0,shrink=0,edge=1), cv2)
    assert np.array_equal(result[12,12],a[12,12])
    assert np.array_equal(result[4,8],a[4,8])
    assert np.array_equal(result[:,:,3],a[:,:,3])
    assert np.array_equal(result[5,10],a[5,10])
    if color != (255,255,255):
        assert np.ptp(result[4,10,:3]) < np.ptp(a[4,10,:3])
    else:
        assert np.array_equal(result,a)
    result = refine(a.copy(), bg, protected, color, dict(despill=0,feather=1,shrink=1,edge=1), cv2)
    assert result[0,0,3] == 0 and result[4,8,3] == 255
    assert result[4,10,3] == 0 and result[12,12,3] == 255
    assert np.array_equal(result[:,:,:3],a[:,:,:3])


@pytest.mark.parametrize('opts',[{'despill':101},{'despill':-1},{'feather':4},{'shrink':-1},{'shrink':True}])
def test_refinement_validation(opts):
    with pytest.raises(VHError): settings(opts)


def test_refinement_legacy_defaults_and_pipeline(monkeypatch):
    f=frame(background=(0,255,0))
    f[10,15:105]=(65,200,65)
    opts=dict(color=[0,255,0],tolerance=20,edge=0)
    assert np.array_equal(ColorKey(opts).apply(f),ColorKey(dict(opts,despill=0,feather=0,shrink=0)).apply(f))
    cleaned=ColorKey(dict(opts,despill=100)).apply(f)
    assert np.ptp(cleaned[10,50,:3]) < np.ptp(f[10,50])
    assert cleaned[10,50,3] == 255
    assert np.array_equal(cleaned[20,50,:3],f[20,50])
    monkeypatch.setattr(F,'sample',lambda *a:[f.copy() for _ in range(4)])
    refined=dict(opts,despill=80,feather=1,shrink=1)
    _,after,_=sequence('unused',4,80,'white',False,refined)
    built=make_frames('unused',4,80,'white',key_options=refined)
    assert all(np.array_equal(np.asarray(im),fr) for im,fr in zip(after,built))

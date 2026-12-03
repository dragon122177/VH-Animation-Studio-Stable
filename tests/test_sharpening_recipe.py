import json
import numpy as np
import pytest
from PIL import Image
from vh_engine.ops.video import frames as F, cutin_flip as V
from vh_engine.ops.video.preview import sequence
from vh_engine.errors import VHError
from vh_engine.imaging.motion import ENTRANCES, preview_game_zoom


def test_ai_sharpen_routes_and_keeps_alpha_and_dimensions(monkeypatch):
    frame=np.full((12,20,4),255,np.uint8)
    frame[:,:,:3]=(30,60,90); frame[:,0,3]=0; frame[:,1,3]=120
    class Engine:
        def enhance(self,bgr,outscale):
            assert tuple(bgr[5,5])==(90,60,30) and outscale==4
            result=np.repeat(np.repeat(bgr,4,axis=0),4,axis=1)
            result[:]=[100,70,40]
            return result,None
    monkeypatch.setattr(F,'_esrgan_engine',lambda:Engine())
    result=F.enhance_frames([frame.copy()],12,'esrgan')[0]
    assert result.shape==frame.shape and np.array_equal(result[...,3],frame[...,3])
    assert np.array_equal(result[:,:2],frame[:,:2])
    assert tuple(result[5,5])==(40,70,100,255)


def test_no_silent_fallback(monkeypatch):
    from vh_engine.bootstrap import setup as vh_setup
    monkeypatch.setattr(F,'esrgan_weights',lambda:None)
    def fail(*args):
        raise OSError('offline')
    monkeypatch.setattr(vh_setup,'download_weights',fail)
    with pytest.raises(VHError,match='weights missing'):
        F.enhance_frames([np.zeros((4,4,4),np.uint8)],4,'esrgan')


def test_recipe_sharp_backward_compatibility(monkeypatch):
    monkeypatch.setattr(F,'sharpen',lambda f,c:'native')
    monkeypatch.setattr(F,'sharpen_esrgan',lambda f,c,intensity=100:'ai')
    assert F.enhance_frames([],4,True)=='native'
    assert F.enhance_frames([],4,'esrgan')=='ai'
    assert F.enhance_frames([],4,False)==[]


@pytest.mark.parametrize('mode',ENTRANCES)
def test_custom_entrance_reaches_build_and_preview(tmp_path,mode):
    source=tmp_path/'frames';source.mkdir()
    for i in range(4): Image.new('RGB',(32,32),(120,70,30)).save(source/f'{i}.png')
    opts={'entrance':mode,'seconds':.5}
    built=V.make_frames(source,4,32,'full',duration=2,motion_options=opts)
    _,shown,_=sequence(source,4,32,'full',duration=2,motion_options=opts)
    assert all(np.array_equal(a,np.asarray(b)) for a,b in zip(built,shown))
    if mode!='none':
        assert not built[0][...,3].any() and built[-1][...,3].all()


def test_legacy_game_zoom_curve_and_preview():
    sk=json.loads(V.gen_skeleton(2750,1948,['frame_0','frame_1'],4.8,True))
    bones=sk['animations']['animation']['bones']
    scale=bones['root']['scale']
    assert [k['x'] for k in scale]==[.7,.95,1.1]
    assert scale[1]['time']==round(4.8*.229375,4)
    assert scale[0]['curve']==[.24,.816,.528,.931]*2
    assert bones['Body']['translate'][0]['y']==-46.41
    assert 'bones' not in json.loads(V.gen_skeleton(2750,1948,['a'],4.8,False))['animations']['animation']
    im=Image.new('RGBA',(100,100),(200,20,50,255))
    assert preview_game_zoom(im,0).getchannel('A').getbbox()[2]-preview_game_zoom(im,0).getchannel('A').getbbox()[0]==70
    assert preview_game_zoom(im,1).getchannel('A').getbbox()==(0,0,100,100)


def test_preview_zoom_never_bakes_into_frames(tmp_path):
    src=tmp_path/'frames';src.mkdir()
    for i in range(3): Image.new('RGB',(80,80),'red').save(src/f'{i}.png')
    _,normal,_=sequence(src,3,80,'full',pop=False)
    _,zoom,_=sequence(src,3,80,'full',pop=True)
    assert np.asarray(normal[0])[...,3].all()
    assert np.count_nonzero(np.asarray(zoom[0])[...,3]) < 80*80
    assert V.make_frames(src,3,80,'full')[0][...,3].all()


def test_enhancement_intensity_and_alpha(monkeypatch):
    frame=np.full((8,8,4),255,np.uint8)
    frame[:,:,:3]=40
    frame[:,0,3]=0
    def sharpen(frames, cell):
        out=frames[0].copy()
        out[:,1:,:3]=100
        frames[0]=None
        return [out]
    monkeypatch.setattr(F,'sharpen',sharpen)
    result=F.enhance_frames([frame.copy()],8,{'model':'native','intensity':50})[0]
    assert np.all(result[:,1:,:3]==70)
    assert np.array_equal(result[:,0],frame[:,0])
    assert np.array_equal(result[...,3],frame[...,3])
    assert F.enhance_frames([frame],8,{'model':'apisr2','intensity':0})[0] is frame


def test_new_model_routing_and_verified_cache(monkeypatch,tmp_path):
    import hashlib
    from io import BytesIO
    from vh_engine.imaging import enhancement as E
    blob=b'fixture weights'
    monkeypatch.setattr(E,'ROOT',tmp_path)
    monkeypatch.setitem(E.MODELS,'animevideo',('https://example.invalid/model.pth',hashlib.sha256(blob).hexdigest(),100,4))
    calls=[]
    def fetch(req,timeout):
        calls.append(req.full_url)
        return BytesIO(blob)
    p=E.ensure_weights('animevideo',fetch)
    assert p.read_bytes()==blob
    assert E.ensure_weights('animevideo',fetch)==p and len(calls)==1
    p.write_bytes(b'bad')
    with pytest.raises(VHError,match='Invalid cached'):
        E.ensure_weights('animevideo',fetch)
    monkeypatch.setattr(E,'enhance',lambda f,m,i:(m,i))
    assert F.enhance_frames([],8,{'model':'animevideo','intensity':65})==('animevideo',65)


def test_new_model_preserves_geometry(monkeypatch):
    from vh_engine.imaging import enhancement as E
    frame=np.full((8,12,4),255,np.uint8)
    frame[:,:,:3]=40
    frame[:,0,3]=90
    monkeypatch.setattr(E,'engine',lambda mode:object())
    monkeypatch.setattr(E,'restore_rgb',lambda rgb, runtime, **kwargs:np.full_like(rgb,100))
    result=F.enhance_frames([frame.copy()],8,{'model':'apisr2','intensity':50})[0]
    assert result.shape==frame.shape
    assert np.array_equal(result[:,0],frame[:,0])
    assert np.all(result[:,1:,:3]==70)
    assert np.array_equal(result[...,3],frame[...,3])


@pytest.mark.parametrize('options',[{'model':'apisr2','intensity':101},{'model':'apisr2','intensity':True},
                                    {'model':'unknown','intensity':50},{'model':'apisr2'}])
def test_bad_enhancement_options(options):
    with pytest.raises(VHError): F.enhance_frames([],8,options)

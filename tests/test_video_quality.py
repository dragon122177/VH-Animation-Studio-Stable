import numpy as np
import pytest
from vh_engine.imaging.raster import opaque_rgba, resize_rgba
from vh_engine.ops.video import cutin_flip as video
from vh_engine.errors import VHError


def test_original_full_and_square_are_pixel_exact():
    rgb = np.random.default_rng(9).integers(0, 256, (9, 17, 3), dtype=np.uint8)
    def no_resize(*args):
        pytest.fail('Original resolution must not resample')
    full = opaque_rgba(rgb, 0, full=True, resize=no_resize)
    square = opaque_rgba(rgb, 0, full=False, resize=no_resize)
    np.testing.assert_array_equal(full[..., :3], rgb)
    np.testing.assert_array_equal(square[..., :3], rgb[:, 4:13])
    assert full.shape == (9, 17, 4) and np.all(full[..., 3] == 255)
    assert resize_rgba(full, 0, height_only=True) is full


@pytest.mark.parametrize('mode,shape', [('full',(9,17,4)),('square',(9,9,4))])
def test_converter_preserves_original_size(mode,shape):
    rgb = np.random.default_rng(9).integers(0,256,(9,17,3),dtype=np.uint8)
    out = video.make_frames('unused', 1, 0, mode, raw_frames=[rgb])
    assert out[0].shape == shape


def test_lossless_encoder_and_compatibility(monkeypatch):
    calls=[]
    monkeypatch.setattr(video,'replace_texture',lambda *a,**kw: calls.append(kw))
    video.encode_video_texture(b'',object(),'P1',True)
    video.encode_video_texture(b'',object(),'P1',False)
    assert calls == [dict(name='P1',bc7=False),dict(name='P1')]


def test_explicit_atlas_limits():
    assert video.check_texture_budget(48,1920,1080,True)
    with pytest.raises(VHError,match='512 MiB'):
        video.check_texture_budget(120,1920,1080,True)
    assert video.check_texture_budget(120,1920,1080,False)
    with pytest.raises(VHError,match='atlas limit'):
        video.check_texture_budget(48,3840,2160,False)


def test_effect_lossless_writer(monkeypatch):
    from vh_engine.ops.video import runfx_flip as effect
    from vh_engine.effects import builder as vh_effect_builder
    calls=[]
    monkeypatch.setattr(effect,'set_image',lambda *a,**kw: calls.append(kw))
    def build(*args,writer,**kwargs):
        writer(object(),object())
        return b'bundle'
    monkeypatch.setattr(vh_effect_builder,'build',build)
    assert effect.build_bundle(b'',object(),1,1,1,1,90001,1,lossless=True)==b'bundle'
    assert calls==[dict(bc7=False)]

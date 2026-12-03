import numpy as np
import pytest
from PIL import Image
from vh_engine.imaging.motion import ENTRANCES, apply_motion, entrance, overlay_rgba, OverlayReader

@pytest.mark.parametrize('mode', ENTRANCES)
def test_entrance(mode):
    image=Image.new('RGBA',(32,24),(10,20,30,255))
    assert entrance(image,mode,1).tobytes()==image.tobytes()
    assert entrance(image,mode,.5).size==image.size
    if mode!='none':
        assert not entrance(image,mode,0).getchannel('A').getbbox()
        assert 0<int(np.asarray(entrance(image,mode,.5).getchannel('A')).sum())<32*24*255

def test_key_and_opacity():
    im=Image.new('RGB',(2,1)); im.putdata([(0,0,0),(128,0,0)])
    assert np.asarray(overlay_rgba(im,'black',.5)).reshape(-1, 4).tolist()==[[0,0,0,0],[255,0,0,64]]
    im.putdata([(255,255,255),(127,255,255)])
    assert np.asarray(overlay_rgba(im,'white',1)).reshape(-1, 4).tolist()==[[0,0,0,0],[0,255,255,128]]

def test_transparent_overlay(tmp_path):
    p=tmp_path/'effect.png'; Image.new('RGBA',(10,10),(255,0,0,128)).save(p)
    frames=[np.zeros((20,40,4),np.uint8) for _ in range(4)]
    result=apply_motion(frames,8,{'overlay':str(p),'opacity':.5})
    assert len(result)==4 and result[0].shape==(20,40,4)
    assert tuple(result[0][10,20])==(255,0,0,64) and result[0][10,0,3]==0

def test_animated_overlay_loops(tmp_path):
    p=tmp_path/'effect.gif'; a=Image.new('RGB',(16,16),'red'); b=Image.new('RGB',(16,16),'blue')
    a.save(p,save_all=True,append_images=[b],duration=[1000,1000],loop=0)
    r=OverlayReader(p)
    try: assert [r.read(t).getpixel((0,0))[:3] for t in (0,1,2)]==[(255,0,0),(0,0,255),(255,0,0)]
    finally: r.close()

def test_overlay_mp4_and_preview(tmp_path):
    import cv2
    from vh_engine.ops.video.preview import sequence
    from vh_engine.ops.video.cutin_flip import make_frames
    p=tmp_path/'effect.mp4'; writer=cv2.VideoWriter(str(p),cv2.VideoWriter_fourcc(*'mp4v'),2,(32,32))
    if not writer.isOpened(): pytest.skip('MP4 encoder unavailable')
    for color in [(0,0,255),(0,255,0)]: writer.write(np.full((32,32,3),color,np.uint8))
    writer.release()
    src=tmp_path/'main'; src.mkdir()
    for i in range(4): Image.new('RGB',(32,32),'blue').save(src/f'{i}.png')
    opts={'overlay':str(p),'blend':'black','opacity':.5,'entrance':'fade','seconds':.5}
    _,after,stats=sequence(src,4,32,'full',duration=2,motion_options=opts)
    frames=make_frames(src,4,32,'full',duration=2,motion_options=opts)
    assert all(np.array_equal(np.array(a),b) for a,b in zip(after,frames))
    assert stats[0]['clear']==32*32 and stats[1]['opaque']==32*32
    assert not np.array_equal(frames[1],frames[2])

def test_save_overlay_recipe(tmp_path):
    from vh_engine.ops.autosync import save_recipe,resolve_settings
    from types import SimpleNamespace
    src=tmp_path/'main.mp4'; src.write_bytes(b'main'); overlay=tmp_path/'layer.gif'; overlay.write_bytes(b'layer')
    ctx=SimpleNamespace(dry_run=False,journal=SimpleNamespace(folder=tmp_path/'journal'))
    recipe=save_recipe(ctx,123,src,{'motion_options':{'overlay':str(overlay),'entrance':'fade'}})
    overlay.unlink()
    path=resolve_settings(ctx,recipe)['motion_options']['overlay']
    from pathlib import Path
    assert Path(path).read_bytes()==b'layer'
    Path(path).write_bytes(b'tampered')
    with pytest.raises(Exception,match='Saved overlay changed'): resolve_settings(ctx,recipe)

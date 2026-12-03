import numpy as np
from vh_engine.ops.video import preview_cache as C


def signature(source, **overrides):
    options=dict(n=2,cell=0,mode="full",sharp=False,key_options=None,
                 duration=2,motion_options=None,matte_options=None)
    options.update(overrides)
    return C.input_signature(source,**options)


def test_exact_rgba_reuse_and_corruption(tmp_path,monkeypatch):
    source=tmp_path/"source.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr(C,"model_signature",lambda _:{"weights":"test"})
    frames=[np.full((4,6,4),n,np.uint8) for n in (40,90)]
    inputs=signature(source)
    assert C.write(tmp_path,frames,inputs,C.model_signature(inputs))
    result=C.load(tmp_path,inputs)
    for expected,actual in zip(frames,result):
        np.testing.assert_array_equal(expected,actual)
    result[0][0,0]=0
    assert result[1][0,0,0]==90
    (tmp_path/"rgba-0000.bin").write_bytes(b"x"*96)
    assert C.load(tmp_path,inputs) is None


def test_source_settings_models_invalidate(tmp_path,monkeypatch):
    source=tmp_path/"source.mp4"
    source.write_bytes(b"video")
    model={"weights":"one"}
    monkeypatch.setattr(C,"model_signature",lambda _:dict(model))
    inputs=signature(source)
    frames=[np.zeros((2,2,4),np.uint8) for _ in range(2)]
    assert C.write(tmp_path,frames,inputs,dict(model))
    assert C.load(tmp_path,signature(source,duration=3)) is None
    source.write_bytes(b"other")
    assert C.load(tmp_path,signature(source)) is None
    source.write_bytes(b"video")
    model["weights"]="two"
    assert C.load(tmp_path,inputs) is None


def test_cache_budget(tmp_path,monkeypatch):
    monkeypatch.setattr(C,"MAX_BYTES",1)
    assert not C.write(tmp_path,[np.zeros((2,2,4),np.uint8)],{}, {})
    assert not (tmp_path/C.MANIFEST).exists()


def test_identical_recipe_copy_matches(tmp_path):
    a=tmp_path/"source.mp4"
    b=tmp_path/"copied.mp4"
    a.write_bytes(b"video")
    b.write_bytes(a.read_bytes())
    assert signature(a)==signature(b)

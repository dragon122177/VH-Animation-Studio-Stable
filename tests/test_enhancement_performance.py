"""Optimization contracts: do not lose frames, alpha, or visible pixel precision."""
import numpy as np
from vh_engine.imaging.enhancement import restore_sequence


def test_repeated_frames_and_empty_mask_keep_timing_and_edges():
    first = np.full((4, 4, 4), 100, dtype=np.uint8)
    first[0, :, 3] = 127
    first[1:, :, 3] = 255
    second = first.copy()
    second[2, 2, 0] += 1
    no_opaque = first.copy()
    no_opaque[..., 3] = 128
    originals = [first, first.copy(), second, no_opaque, no_opaque.copy()]
    frames = list(originals)
    calls = []
    def restore(frame, mask):
        calls.append(frame.copy())
        return np.full_like(frame[..., :3], 200)
    result = restore_sequence(frames, restore, "Test", intensity=50)
    assert len(result) == len(originals)
    assert len(calls) == 2
    assert frames == [None] * 5
    for source, output in zip(originals, result):
        mask = source[..., 3] == 255
        expected = source.copy()
        expected[..., :3][mask] = np.rint(source[..., :3][mask].astype(np.float32) +
            (200-source[..., :3][mask].astype(np.float32))*.5).astype(np.uint8)
        np.testing.assert_array_equal(output, expected)
    result[0][0, 0] = 0
    assert result[1][0, 0, 3] == 127


def test_alpha_difference_prevents_reuse():
    a = np.full((2, 2, 4), 255, np.uint8)
    b = a.copy()
    b[0, 0, 3] = 0
    calls = []
    def restore(frame, mask):
        calls.append(mask.copy())
        return np.zeros_like(frame[..., :3])
    output = restore_sequence([a,b], restore, "Test")
    assert len(calls) == 2
    assert output[1][0,0].tolist() == [255,255,255,0]


def test_masked_tiles_preserve_opaque_output():
    import pytest
    torch = pytest.importorskip("torch")
    from vh_engine.imaging.enhancement import restore_rgb
    class Identity:
        scale = 2
        def __init__(self):
            self.calls = 0
        def __call__(self, x):
            self.calls += 1
            return x.repeat_interleave(2, dim=2).repeat_interleave(2, dim=3)
    rgb = np.arange(8*8*3, dtype=np.uint8).reshape(8,8,3)
    model = Identity()
    runtime = (torch,model,torch.device("cpu"))
    reference = restore_rgb(rgb,runtime,tile=4,pad=1)
    assert model.calls == 4
    model.calls = 0
    mask = np.zeros((8,8),bool)
    mask[:2,:2] = True
    actual = restore_rgb(rgb,runtime,tile=4,pad=1,opaque_mask=mask)
    assert model.calls == 1
    np.testing.assert_array_equal(actual[mask],reference[mask])

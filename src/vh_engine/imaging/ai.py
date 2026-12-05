"""Lazy AI segmentation and shared frame cropping."""
import math
import sys
import threading
from importlib.util import find_spec

import numpy as np
from PIL import Image


class SegmentationError(RuntimeError):
    pass


_lock = threading.Lock()
_session = None
_session_model = None


def dependencies():
    return {name: find_spec(name) is not None for name in ('rembg', 'onnxruntime', 'torch', 'realesrgan', 'basicsr')}


def backend(model='isnet-anime'):
    """Keep only one selected local ONNX segmentation session per process."""
    global _session, _session_model
    try:
        from rembg import remove, new_session
        from rembg.sessions import sessions_names
        from vh_engine.imaging.matting import MODELS
        from vh_engine.progress import step
        if model not in MODELS or model not in sessions_names:
            raise ValueError(f"Local rembg model {model!r} unavailable; update the optional runtime.")
        with _lock:
            if _session is None or _session_model != model:
                _session = None
                _session_model = None
                step("Loading local %s model (weights downloaded on first use)",model)
                _session = new_session(model)
                _session_model = model
            session = _session
        providers=getattr(session,"inner_session",None)
        if providers is not None:
            step("Matte device: %s",", ".join(providers.get_providers()))
        return remove, session
    except Exception as exc:
        raise SegmentationError(f'AI cut-out unavailable: {exc}. Check the existing local AI environment and model cache, or use native background removal.') from exc


def release_backend():
    """Drop the ONNX session after its stage, before loading restoration models."""
    global _session, _session_model
    with _lock:
        _session=None
        _session_model=None


def segment_sequence(frames, remove, session, pad=1.04, progress=None, *, options=None, predict=None):
    """Apply the inferred alpha mask and crop every frame to the same square."""
    if not frames:
        raise SegmentationError('No frames to segment.')
    if not math.isfinite(pad) or not 1 <= pad <= 4:
        raise SegmentationError('Crop padding must be between 1 and 4.')
    from vh_engine.imaging.matting import validate, stabilize, refine_tiles, vit_predictor
    from vh_engine.progress import step
    options=validate(options)
    previous=previous_raw=previous_alpha=None
    inferred=reused=0
    masked_frames = []
    subject_bounds = None
    shape = np.asarray(frames[0]).shape[:2]
    from vh_engine.imaging.protection import rasterize
    protected=rasterize(shape,options['protect_masks']) if options.get('protect_masks') else None
    for i, frame in enumerate(frames):
        source = np.asarray(frame)
        if source.ndim != 3 or source.shape[:2] != shape or source.shape[2] not in (3, 4) or source.dtype != np.uint8:
            raise SegmentationError(f'Frame {i + 1} has an incompatible shape or pixel format.')
        try:
            rgb=np.ascontiguousarray(source[...,:3])
            if previous is not None and np.array_equal(previous,rgb):
                alpha=previous_alpha.copy()
                reused+=1
            else:
                result = remove(Image.fromarray(rgb), session=session)
                if not isinstance(result, Image.Image) or result.mode != 'RGBA' or result.size != (shape[1], shape[0]):
                    raise ValueError('Expected same-size RGBA image from the AI model.')
                raw=np.asarray(result)[...,3].copy()
                if options["edge"]!="off":
                    if predict is None:
                        predict=vit_predictor()
                    raw=refine_tiles(rgb,raw,predict,3 if options["edge"]=="light" else 8)
                alpha=stabilize(raw,previous_raw,rgb,previous) if options["temporal"] else raw
                previous_raw=raw
                previous_alpha=alpha
                previous=rgb
                inferred+=1
        except Exception as exc:
            raise SegmentationError(f'AI segmentation failed at frame {i + 1}: {exc}') from exc
        if protected is not None:
            alpha=alpha.copy()
            alpha[protected]=source[...,3][protected] if source.shape[2]==4 else 255
        # Preserve the source RGB; the model supplies opacity only.
        rgba = np.empty((*shape, 4), np.uint8)
        rgba[..., :3] = source[..., :3]
        rgba[..., 3] = alpha
        rgba[alpha == 0, :3] = 0
        # Preserve weak alpha in refined sequences; ordinary legacy crop
        # behavior is unchanged when edge refinement is off.
        bounds=alpha> (0 if options["edge"]!="off" else 30)
        rows=np.flatnonzero(bounds.any(axis=1))
        cols=np.flatnonzero(bounds.any(axis=0))
        if cols.size:
            frame_bounds = (int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1)
            if subject_bounds is None:
                subject_bounds = frame_bounds
            else:
                subject_bounds = (
                    min(subject_bounds[0], frame_bounds[0]),
                    min(subject_bounds[1], frame_bounds[1]),
                    max(subject_bounds[2], frame_bounds[2]),
                    max(subject_bounds[3], frame_bounds[3]),
                )
        masked_frames.append(rgba)
        # Release each input frame to keep peak memory bounded.
        frames[i] = None
        if progress:
            progress(i + 1, len(frames))
    step("AI matte: %d frames inferred, %d identical frames reused",inferred,reused)
    if options["keep_framing"] and any(f[...,3].any() for f in masked_frames):
        return masked_frames
    if subject_bounds is None:
        raise SegmentationError('AI background removal found no character in any frame.')
    x0, y0, x1, y1 = subject_bounds
    side = max(1, math.ceil(max(x1 - x0, y1 - y0) * pad))
    left, top = (x0 + x1 - side) // 2, (y0 + y1 - side) // 2
    sx0, sy0 = max(0, left), max(0, top)
    sx1, sy1 = min(shape[1], left + side), min(shape[0], top + side)
    for i, rgba in enumerate(masked_frames):
        canvas = np.zeros((side, side, 4), dtype=np.uint8)
        canvas[sy0 - top:sy1 - top, sx0 - left:sx1 - left] = rgba[sy0:sy1, sx0:sx1]
        masked_frames[i] = canvas
    return masked_frames


def prepare_realesrgan():
    """Adapt the retired torchvision grayscale import expected by BasicSR 1.4.2."""
    from torchvision.transforms import functional
    sys.modules.setdefault('torchvision.transforms.functional_tensor', functional)

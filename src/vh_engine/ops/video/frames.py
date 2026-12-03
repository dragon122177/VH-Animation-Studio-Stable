"""Video frame processing and VH raster service bindings."""
import logging
from vh_engine.installation.settings import setting
from pathlib import Path

import numpy as np
from PIL import Image

from vh_engine.errors import VHError
from vh_engine.progress import step, tick

log = logging.getLogger("vh_engine")

MAX_TEX = 16384  # Maximum texture dimension
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def _cv2():
    try:
        import cv2
        return cv2
    except ImportError as e:
        raise VHError("video decoder missing. Run VCVH-Setup.bat to repair local dependencies") from e


def sample(source, n: int) -> list:
    from vh_engine.imaging.media import decode_frames
    step("reading %d frames", n)
    try:
        return decode_frames(source, n, lambda i,total: tick("reading frames",i,total))
    except (ValueError,OSError,ImportError) as exc:
        raise VHError(str(exc)) from exc


def _rembg(model='isnet-anime'):
    from vh_engine.imaging.ai import backend, SegmentationError
    try:
        step("loading the AI background-removal model")
        return backend(model)
    except SegmentationError as exc:
        raise VHError(str(exc)) from exc


def matte(frames, crop_pad=1.04, matte_options=None) -> list:
    from vh_engine.imaging.ai import segment_sequence, SegmentationError, release_backend
    from vh_engine.imaging.matting import validate
    options=validate(matte_options)
    remove, session = _rembg() if options['model']=='isnet-anime' else _rembg(options['model'])
    step("cutting out the character in %d frame(s)", len(frames))
    try:
        return segment_sequence(frames, remove, session, crop_pad,
                                lambda i, total: tick("cutting out the character", i, total), options=options)
    except SegmentationError as exc:
        raise VHError(str(exc)) from exc
    finally:
        release_backend()
        del session
        import gc, sys
        gc.collect()
        torch=sys.modules.get("torch")
        if torch is not None and torch.cuda.is_initialized():
            torch.cuda.empty_cache()


def white_matte(rgb: np.ndarray) -> np.ndarray:
    """Remove border-connected near-white background, retaining enclosed white details.

    Soft edges are limited to one pixel next to the removed background. RGB is
    decontaminated against white for those partially transparent pixels.
    """
    cv2 = _cv2()
    rgb = np.asarray(rgb, dtype=np.uint8)
    lo = rgb.min(axis=2)
    hi = rgb.max(axis=2)
    candidate = ((lo >= 235) & ((hi - lo) <= 18)).astype(np.uint8)
    _, labels = cv2.connectedComponents(candidate, connectivity=4)
    border = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    border = border[border != 0]
    lookup = np.zeros(int(labels.max()) + 1, dtype=bool)
    lookup[border] = True
    bg = lookup[labels]
    rgba = np.empty((*rgb.shape[:2], 4), np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = 255
    rgba[bg] = 0
    edge = (cv2.dilate(bg.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~bg
    # Only neutral, light fringe pixels are softened. Saturated artwork stays opaque.
    edge &= (lo >= 180) & ((hi - lo) <= 28)
    if edge.any():
        a = np.clip((255.0 - lo[edge].astype(np.float32)) / 75.0, 0.08, 1.0)
        rgba[edge, :3] = np.clip((rgb[edge].astype(np.float32) - 255 * (1-a[:, None])) / a[:, None], 0, 255).astype(np.uint8)
        rgba[edge, 3] = np.round(a * 255).astype(np.uint8)
    return rgba


def white_frames(frames, cell: int, key_options=None) -> list:
    """Keep the source framing and aspect ratio; no per-frame crop or zoom."""
    out = []
    step("removing border-connected white background (%d frames)", len(frames))
    found_bg = False
    found_fg = False
    keyer = None
    if key_options is not None:
        from .keying import ColorKey
        keyer = ColorKey(key_options)
    for i, f in enumerate(frames):
        rgba = keyer.apply(f) if keyer is not None else white_matte(f)
        found_bg |= bool(np.any(rgba[..., 3] == 0))
        found_fg |= bool(np.any(rgba[..., 3] > 0))
        out.extend(fit_height([rgba], cell))
        frames[i] = None
        tick("removing white background", i + 1, len(frames))
    if keyer is not None and keyer.warnings:
        log.warning("%d region selections could not be matched; review the full preview", keyer.warnings)
    if not found_bg:
        raise VHError("No border-connected white background detected. Use AI cut-out or Full screen.")
    if not found_fg:
        raise VHError("White background removal found no foreground.")
    return out


def opaque(frames, cell: int, full: bool) -> list:
    from vh_engine.imaging.raster import opaque_rgba
    cv2 = _cv2()
    step("resizing %d frame(s)", len(frames))
    def resize(frame, size):
        shrinking = size[0] <= frame.shape[1] and size[1] <= frame.shape[0]
        return cv2.resize(frame, size, interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_LANCZOS4)
    result = []
    for index, frame in enumerate(frames, 1):
        result.append(opaque_rgba(frame, cell, full=full, resize=resize))
        tick("resizing", index, len(frames))
    return result


def esrgan_weights():
    """Resolve existing weights without downloading anything or changing the environment."""
    explicit = setting("VH_ESRGAN")
    if explicit:
        candidate = Path(explicit).expanduser()
        if candidate.is_file():
            return candidate
    root = Path(__file__).resolve().parents[4]
    name = "RealESRGAN_x4plus_anime_6B.pth"
    for candidate in (root / "models" / name, root / "weights" / name, root / name,
                      root / "models" / "realesrgan" / name):
        if candidate.is_file():
            return candidate
    return None


def ensure_esrgan_weights():
    """Use local weights or fetch the verified anime model on first use."""
    weights = esrgan_weights()
    if weights:
        step("Using local Real-ESRGAN weights")
        return weights
    from vh_engine.bootstrap.setup import ROOT, MODEL_NAME, download_weights
    target = ROOT / "models" / "realesrgan" / MODEL_NAME
    step("downloading Real-ESRGAN anime model (first use)")
    try:
        download_weights(target)
        if not target.is_file():
            raise OSError("model file was not created")
    except Exception as exc:
        raise VHError(f"Real-ESRGAN weights missing; automatic download failed: {exc}. Retry online or choose existing weights.") from exc
    return target


def esrgan_available() -> bool:
    if not esrgan_weights():
        return False
    try:
        from vh_engine.imaging.ai import prepare_realesrgan
        prepare_realesrgan()
        import realesrgan  # noqa: F401
        import torch  # noqa: F401
        from basicsr.archs.rrdbnet_arch import RRDBNet  # noqa: F401
        return True
    except Exception:
        return False


def _esrgan_engine():
    weights = ensure_esrgan_weights()
    try:
        import torch
        from vh_engine.imaging.ai import prepare_realesrgan
        prepare_realesrgan()
        from basicsr.archs.rrdbnet_arch import RRDBNet
        from realesrgan import RealESRGANer
        step("Device: %s", torch.cuda.get_device_name(0) + " (CUDA)" if torch.cuda.is_available() else "CPU")
        step("Loading Real-ESRGAN model")
        net = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=6, num_grow_ch=32, scale=4)
        return RealESRGANer(scale=4, model_path=str(weights), model=net, tile=512,
                             tile_pad=10, pre_pad=0, half=torch.cuda.is_available())
    except Exception as exc:
        raise VHError(f"Real-ESRGAN could not initialize: {exc}. Close VH and run VH-Install-Sharpening.bat to prepare or repair its runtime.") from exc


def sharpen_esrgan(frames, cell: int, intensity=100) -> list:
    """Restore at existing dimensions; preserve alpha, edge RGB and frame timing."""
    from vh_engine.imaging.enhancement import restore_sequence
    cv2 = _cv2()
    engine = _esrgan_engine()
    def restore(frame, mask):
        h, w = frame.shape[:2]
        # Keep the same input, model, tile, precision, scale and resampling.
        bgr = cv2.cvtColor(frame[..., :3], cv2.COLOR_RGB2BGR)
        enhanced, _ = engine.enhance(bgr, outscale=4)
        rgb = cv2.cvtColor(enhanced, cv2.COLOR_BGR2RGB)
        return cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)
    return restore_sequence(frames, restore, "Real-ESRGAN", intensity)


def enhance_frames(frames, cell, mode=False):
    from vh_engine.imaging.enhancement import MODELS, enhance
    intensity = 100
    if isinstance(mode, dict):
        if set(mode) != {"model", "intensity"} or type(mode["intensity"]) is not int or not 0 <= mode["intensity"] <= 100:
            raise VHError("Invalid enhancement settings.")
        intensity, mode = mode["intensity"], mode["model"]
    if mode is False or mode is None or mode == "none":
        return frames
    if not (mode is True or isinstance(mode, str) and (mode in ("native", "esrgan") or mode in MODELS)):
        raise VHError(f"Unknown sharpening mode: {mode!r}")
    if intensity == 0:
        return frames
    if isinstance(mode, str) and mode in MODELS:
        return enhance(frames, mode, intensity)
    if mode == "esrgan":
        return sharpen_esrgan(frames, cell, intensity)
    if intensity == 100:
        return sharpen(frames, cell)
    originals = list(frames)
    result = sharpen(frames, cell)
    for original, enhanced in zip(originals, result):
        enhanced[..., :3] = np.rint(original[..., :3].astype(np.float32) +
            (enhanced[..., :3].astype(np.float32)-original[..., :3]) * (intensity/100)).astype(np.uint8)
    return result


def sharpen_available() -> bool:
    return True  # Pillow is a required dependency; no model weights needed.


def sharpen(frames, cell: int) -> list:
    """Conservative unsharp mask at final resolution; preserve alpha and framing."""
    from PIL import ImageFilter
    out = []
    step("native sharpening (%d frames)", len(frames))
    for i, f in enumerate(frames):
        # Avoid sharpening semitransparent edges or their immediate neighbors.
        im = Image.fromarray(f[..., :3], "RGB")
        enhanced = np.asarray(im.filter(ImageFilter.UnsharpMask(radius=1.0, percent=65, threshold=3)))
        mask = np.asarray(Image.fromarray(f[..., 3]).filter(ImageFilter.MinFilter(3))) == 255
        a = f.copy()
        a[..., :3][mask] = enhanced[mask]
        out.append(a)
        frames[i] = None
        tick("native sharpening", i + 1, len(frames))
    return out


def fit(frames, cell: int) -> list:
    from vh_engine.imaging.raster import resize_rgba
    return [resize_rgba(frame, cell) for frame in frames]


def fit_height(frames, cell: int) -> list:
    from vh_engine.imaging.raster import resize_rgba
    return [resize_rgba(frame, cell, height_only=True) for frame in frames]


def grid(n: int, fw: int, fh: int, cols=None):
    from vh_engine.imaging.media import grid_layout
    try:
        return grid_layout(n, fw, fh, MAX_TEX, cols)
    except ValueError as exc:
        raise VHError(str(exc)) from exc


def edge_bleed(rgba: np.ndarray, iters=6) -> np.ndarray:
    from vh_engine.imaging.raster import pad_rgb
    return pad_rgb(rgba, iters)


def pack(frames, premultiply: bool, cols=None):
    from vh_engine.imaging.media import assemble
    try:
        return assemble(frames, premultiply, cols, MAX_TEX, edge_bleed,
                        lambda i,total: tick("building the sheet", i,total))
    except ValueError as exc:
        raise VHError(str(exc)) from exc


def preview_dark(sheet: Image.Image, premultiplied: bool) -> Image.Image:
    from vh_engine.imaging.raster import composite_preview
    return composite_preview(sheet, premultiplied, background=(40, 40, 40))

"""Optional, verified anime restoration models. No game writes or runtime installs."""
import logging
from time import perf_counter
from pathlib import Path

import numpy as np
from vh_engine.errors import VHError
from vh_engine.progress import step, tick

log = logging.getLogger("vh_engine")
ROOT = Path(__file__).resolve().parents[3]
APISR = "https://huggingface.co/HikariDawn/APISR/resolve/3906c9c3afa1cdffa07ace61943d2723acfeac73/"
# URL, expected SHA-256, maximum bytes, native scale. Weights retain upstream licenses.
MODELS = {
    "animevideo": (
        "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth",
        "b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d", 2504012, 4),
    "apisr2": (APISR + "2x_APISR_RRDB_GAN_generator.pth",
        "3b0d2b3a3c0461ac17d00f4f32240666fb832b738ea5a48449b1acf07fbb07e5", 20000000, 2),
    "apisr4": (APISR + "4x_APISR_RRDB_GAN_generator.pth",
        "6bd14a66224c90d4754011f378ac828b18e221f2d031026ec99cb5facdf40c19", 20000000, 4),
    "apisrdat": (APISR + "4x_APISR_DAT_GAN_generator.pth",
        "cc625c4ec5242a57e46f0941a3c36e3a731dcd859750c5f72a5251045b1e6d72", 90000000, 4),
}


def ensure_weights(mode, opener=None):
    from vh_engine.bootstrap.setup import download_verified
    url, digest, maximum, _ = MODELS[mode]
    target = ROOT / "models" / "enhancement" / url.rsplit("/", 1)[-1]
    try:
        return download_verified(target, url, digest, maximum, opener)
    except (OSError, ValueError) as exc:
        raise VHError(f"Could not prepare {mode}: {exc}") from exc


def engine(mode):
    try:
        import torch
        from spandrel import ImageModelDescriptor, ModelLoader
    except Exception as exc:
        raise VHError("Optional enhancement runtime missing. Close VH and run VH-Install-Sharpening.bat.") from exc
    weights = ensure_weights(mode)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    step("Device: %s", torch.cuda.get_device_name(0) + " (CUDA)" if device.type == "cuda" else "CPU")
    step("Loading %s model", mode)
    try:
        # Never use unrestricted pickle loading for downloaded checkpoints.
        state = torch.load(weights, map_location="cpu", weights_only=True)
        descriptor = ModelLoader().load_from_state_dict(state)
        if not isinstance(descriptor, ImageModelDescriptor) or descriptor.scale != MODELS[mode][3]:
            raise ValueError("unexpected model type or scale")
        if descriptor.input_channels != 3 or descriptor.output_channels != 3:
            raise ValueError("expected RGB model")
        descriptor.to(device).eval()
    except Exception as exc:
        raise VHError(f"Could not initialize {mode}: {exc}") from exc
    log.info("Enhancement %s on %s (framewise RGB restoration)", mode, device)
    return torch, descriptor, device


def restore_rgb(rgb, runtime, tile=192, pad=24, opaque_mask=None):
    """Overlapped tiles; return original dimensions without allocating a 4x frame."""
    import cv2
    torch, model, device = runtime
    h, w = rgb.shape[:2]
    if opaque_mask is not None and opaque_mask.shape != (h, w):
        raise VHError("Invalid restoration mask dimensions.")
    result = np.empty_like(rgb) if opaque_mask is None else rgb.copy()
    scale = model.scale
    with torch.inference_mode():
        for y in range(0, h, tile):
            for x in range(0, w, tile):
                y1, x1 = min(h, y + tile), min(w, x + tile)
                # Only skip a tile whose entire output would be discarded. The
                # retained tiles still see the original RGB and identical padding.
                if opaque_mask is not None and not opaque_mask[y:y1, x:x1].any():
                    continue
                a, b = max(0, y-pad), max(0, x-pad)
                c, d = min(h, y1+pad), min(w, x1+pad)
                patch = np.ascontiguousarray(rgb[a:c, b:d])
                inp = torch.from_numpy(patch).permute(2,0,1).unsqueeze(0).to(device=device, dtype=torch.float32) / 255
                out = model(inp)
                if tuple(out.shape) != (1,3,(c-a)*scale,(d-b)*scale) or not bool(torch.isfinite(out).all()):
                    raise VHError("Invalid enhancement output.")
                cropped = out[0, :, (y-a)*scale:(y1-a)*scale, (x-b)*scale:(x1-b)*scale]
                pixels = cropped.clamp(0,1).mul(255).round().byte().permute(1,2,0).contiguous().cpu().numpy()
                result[y:y1,x:x1] = cv2.resize(pixels, (x1-x,y1-y), interpolation=cv2.INTER_AREA)
    return result


def restore_sequence(frames, restore, label, intensity=100):
    """Restore opaque RGB only; reuse consecutive byte-identical input frames.

    No persistent cache, approximate matching, frame dropping, or model changes.
    A separate output copy is returned for each timestamp so downstream transforms
    cannot mutate other frames. Retain at most one previous input for comparison.
    """
    start = perf_counter()
    out = []
    previous = None
    inferred = reused = skipped = 0
    count = len(frames)
    for i, frame in enumerate(frames):
        tick(f"{label} — processing frame {i+1}/{count}", i, count)
        try:
            if previous is not None and np.array_equal(previous, frame):
                result = out[-1].copy()
                reused += 1
            else:
                mask = frame[..., 3] == 255
                result = frame.copy()
                if mask.any():
                    rgb = restore(frame, mask)
                    if intensity != 100:
                        rgb = np.rint(frame[..., :3].astype(np.float32) +
                            (rgb.astype(np.float32)-frame[..., :3]) * (intensity/100)).astype(np.uint8)
                    result[..., :3][mask] = rgb[mask]
                    inferred += 1
                else:
                    skipped += 1
            out.append(result)
            previous = frame
            frames[i] = None
        except Exception as exc:
            raise VHError(f"{label} failed at frame {i+1}: {exc}. Try a smaller frame resolution or another model.") from exc
        tick(label, i+1, count)
    step("%s: %.2fs | %d inferred, %d identical frames reused, %d frames without opaque pixels",
         label, perf_counter()-start, inferred, reused, skipped)
    return out


def enhance(frames, mode, intensity=100):
    if intensity == 0 or not frames:
        return frames
    runtime = engine(mode)
    return restore_sequence(frames,
        lambda frame,mask: restore_rgb(frame[..., :3], runtime, opaque_mask=mask),
        mode, intensity)

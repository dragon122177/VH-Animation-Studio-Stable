"""Read-only sequence preview using exactly the build converter."""
from PIL import Image
from . import frames as F
from .cutin_flip import make_frames
from vh_engine.errors import VHError


def display_scale(image, percent):
    if percent == 100:
        return image
    w, h = image.size
    size = (max(1, round(w * percent / 100)), max(1, round(h * percent / 100)))
    scaled = image.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new('RGBA', (w, h))
    canvas.paste(scaled, ((w-size[0])//2, (h-size[1])//2))
    return canvas


def sequence(source, n, cell, mode, sharp=False, key_options=None, limit=(460,460), duration=8.0, motion_options=None, pop=False, size_percent=100, matte_options=None, cache_dir=None, framing_raw=False):
    from vh_engine.progress import step, tick
    inputs=before_models=None
    if cache_dir:
        from . import preview_cache
        try:
            inputs=preview_cache.input_signature(source,n,cell,mode,sharp,key_options,duration,motion_options,matte_options)
            before_models=preview_cache.available_signature(inputs)
        except (OSError,ValueError,TypeError):
            inputs=None
    step('Reading source frames')
    raw=F.sample(source,n)
    if not raw:
        raise VHError('No frames decoded')
    def thumb(im):
        im.thumbnail(limit,Image.Resampling.LANCZOS)
        return im
    before=[thumb(Image.fromarray(f)) for f in raw]
    processed=make_frames(source,n,cell,mode,sharp=sharp,key_options=key_options,raw_frames=raw, duration=duration, motion_options=motion_options, **({"matte_options": matte_options} if matte_options is not None else {}))
    if inputs is not None:
        try:
            after_inputs=preview_cache.input_signature(source,n,cell,mode,sharp,key_options,duration,motion_options,matte_options)
            after_models=preview_cache.available_signature(after_inputs)
            if inputs==after_inputs and (before_models is None or before_models==after_models):
                preview_cache.write(cache_dir,processed,inputs,after_models)
            else:
                step("Preview cache skipped: inputs changed while processing")
        except (OSError,ValueError,TypeError,MemoryError) as exc:
            step("Preview cache skipped: %s",exc)
    from vh_engine.imaging.preview import alpha_summary
    after=[]
    stats=[]
    step('Building before / after preview')
    for i,f in enumerate(processed):
        im=Image.fromarray(f)
        stats.append(alpha_summary(im))
        if framing_raw:
            stats[-1]["bbox"]=im.getchannel("A").getbbox()
            after.append(thumb(im))
        else:
            if pop:
                from vh_engine.imaging.motion import preview_game_zoom
                im = preview_game_zoom(im, i/max(1,len(processed)-1))
            after.append(display_scale(thumb(im), size_percent))
        processed[i]=None
        tick('Building before / after preview', i+1, len(processed))
    return before,after,stats


def runtime_needed(args):
    """Check only the selected optional backends in the isolated preview process."""
    sharp = args.get("sharp")
    if isinstance(sharp, dict):
        sharp = sharp.get("model") if sharp.get("intensity") else False
    if args.get("mode") == "matte":
        from vh_engine.imaging.matting import validate
        options=validate(args.get("matte_options"))
        try:
            import rembg, onnxruntime
            from rembg.sessions import sessions_names
            if options["model"] not in sessions_names:
                return "matte"
        except Exception:
            return "matte"
        if options["edge"]!="off":
            try:
                import torch
                from transformers import VitMatteImageProcessor, VitMatteForImageMatting
                from huggingface_hub import hf_hub_download
            except Exception:
                return "vitmatte"
    if sharp == "esrgan":
        try:
            from vh_engine.imaging.ai import prepare_realesrgan
            prepare_realesrgan()
            import torch, realesrgan
            from basicsr.archs.rrdbnet_arch import RRDBNet
        except Exception:
            return "esrgan"
    elif sharp in ("animevideo", "apisr2", "apisr4", "apisrdat"):
        try:
            import torch
            from spandrel import ImageModelDescriptor, ModelLoader
        except Exception:
            return "enhancement"
    return None


def worker(folder):
    from vh_engine.bootstrap.storage import worker_lease
    with worker_lease(folder):
        return _worker(folder)


def _worker(folder):
    import json
    import pickle
    from pathlib import Path
    from vh_engine import progress
    folder = Path(folder)
    def emit(kind, **fields):
        print("VH_EVENT " + json.dumps(dict(kind=kind, **fields), ensure_ascii=True), flush=True)
    unsubscribe = progress.listen(lambda text,i,n: emit("progress", text=str(text), i=i, n=n))
    try:
        # Never publish a previous attempt's cache after a failed retry.
        (folder / "rgba-cache.json").unlink(missing_ok=True)
        args = json.loads((folder / "args.json").read_text(encoding="utf-8"))
        progress.step("Checking selected optional runtime")
        missing = runtime_needed(args)
        if missing:
            emit("missing", model=missing)
            return 3
        progress.step("Selected runtime available")
        reuse=args.pop("reuse_preview",False)
        result = sequence(**args,cache_dir=folder if reuse else None)
        with (folder / "result.pkl").open("wb") as f:
            pickle.dump(result, f, protocol=pickle.HIGHEST_PROTOCOL)
        return 0
    except Exception as exc:
        emit("error", text=f"{type(exc).__name__}: {exc}")
        return 1
    finally:
        unsubscribe()


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit("Expected --worker PRIVATE_PREVIEW_DIRECTORY")
    raise SystemExit(worker(sys.argv[2]))

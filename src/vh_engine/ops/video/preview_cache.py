"""Session-only, lossless preview frame exchange. Never stored in the journal.

Use exact content fingerprints rather than timestamps; invalid/missing/oversized
caches are optional misses. No pickle is used for build input.
"""
import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from importlib.metadata import version, PackageNotFoundError

import numpy as np
from vh_engine import __version__
from vh_engine.progress import step

log=logging.getLogger("vh_engine")
MAX_BYTES=2*1024**3
MAX_FRAMES=600
MANIFEST="rgba-cache.json"


def digest(path):
    checksum=hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda:handle.read(1024*1024),b""):
            checksum.update(block)
    return checksum.hexdigest()


def asset(path):
    p=Path(path)
    if p.is_file():
        return [p.suffix.lower(),digest(p)]
    if p.is_dir():
        from vh_engine.imaging.media import IMAGE_SUFFIXES
        files=sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES)
        if files:
            return [[f.name,digest(f)] for f in files]
    raise ValueError("Missing cache input")


def input_signature(source,n,cell,mode,sharp,key_options,duration,motion_options,matte_options):
    motion=dict(motion_options or {})
    if motion:
        from vh_engine.imaging.motion import validate
        motion=validate(motion)
        for key in ("overlay","backdrop"):
            if motion.get(key):
                motion[key]=asset(motion[key])
    if mode=="matte":
        from vh_engine.imaging.matting import validate
        matte_options=validate(matte_options)
    settings=dict(version=__version__,source=asset(source),n=n,cell=cell,mode=mode,sharp=sharp,
                key_options=key_options,duration=duration,motion=motion,matte=matte_options)
    return json.loads(json.dumps(settings,sort_keys=True,allow_nan=False))


def model_signature(inputs):
    """Resolve the selected local weights without downloading anything.

    If an older/custom runtime has a different cache layout, do not reuse.
    """
    names=["numpy","Pillow","opencv-python","opencv-python-headless"]
    files={}
    if inputs["mode"]=="matte":
        names+=["rembg","onnxruntime","onnxruntime-gpu"]
        opts=inputs["matte"]
        root=Path(os.environ.get("U2NET_HOME") or Path.home()/".u2net")
        model=opts["model"]
        path=root/(model+".onnx")
        if not path.is_file():
            raise ValueError("Cannot verify installed segmentation weights")
        files[model]=digest(path)
        if opts["edge"]!="off":
            from vh_engine.imaging.matting import VIT_ID,VIT_REV
            from huggingface_hub import hf_hub_download
            names+=["torch","torchvision","transformers","huggingface-hub"]
            for name in ("model.safetensors","config.json","preprocessor_config.json"):
                files["vitmatte/"+name]=digest(hf_hub_download(VIT_ID,name,revision=VIT_REV,local_files_only=True))
    sharp=inputs["sharp"]
    if isinstance(sharp,dict):
        sharp=sharp.get("model") if sharp.get("intensity") else False
    if sharp=="esrgan":
        from vh_engine.ops.video.frames import esrgan_weights
        names+=["torch","torchvision","realesrgan","basicsr"]
        weights=esrgan_weights()
        if not weights:
            raise ValueError("Cannot verify Real-ESRGAN weights")
        files["esrgan"]=digest(weights)
    elif isinstance(sharp,str):
        from vh_engine.imaging.enhancement import MODELS,ROOT
        if sharp in MODELS:
            names+=["torch","spandrel"]
            files[sharp]=digest(ROOT/"models"/"enhancement"/MODELS[sharp][0].rsplit("/",1)[-1])
    versions={}
    for name in names:
        try:
            versions[name]=version(name)
        except PackageNotFoundError:
            pass
    return dict(files=files,packages=versions,
                cuda_visible=os.environ.get("CUDA_VISIBLE_DEVICES"),
                cuda_device_order=os.environ.get("CUDA_DEVICE_ORDER"))


def available_signature(inputs):
    try:
        return model_signature(inputs)
    except Exception as exc:
        log.info("Preview cache not available yet: %s",exc)
        return None


def write(folder,frames,inputs,models):
    folder=Path(folder)
    if models is None or not frames or len(frames)>MAX_FRAMES:
        return False
    shape=frames[0].shape
    if len(shape)!=3 or shape[2]!=4 or any(f.shape!=shape or f.dtype!=np.uint8 for f in frames):
        return False
    size=int(np.prod(shape))*len(frames)
    if size>MAX_BYTES or shutil.disk_usage(folder).free<size+128*1024**2:
        step("Preview cache skipped: disk budget exceeded")
        return False
    records=[]
    try:
        for i,frame in enumerate(frames):
            name=f"rgba-{i:04d}.bin"
            data=np.ascontiguousarray(frame).tobytes()
            (folder/name).write_bytes(data)
            records.append(hashlib.sha256(data).hexdigest())
        manifest=dict(inputs=inputs,models=models,shape=list(shape),hashes=records)
        temp=folder/(MANIFEST+".part")
        temp.write_text(json.dumps(manifest,sort_keys=True,allow_nan=False),encoding="utf-8")
        temp.replace(folder/MANIFEST)
        step("Preview cache ready: %d full-resolution frames (%.1f MiB)",len(frames),size/1024**2)
        return True
    except (OSError,ValueError,MemoryError) as exc:
        log.warning("Preview cache skipped: %s",exc)
        (folder/MANIFEST).unlink(missing_ok=True)
        return False


def load(folder,inputs):
    if not folder:
        return None
    try:
        folder=Path(folder)
        manifest=folder/MANIFEST
        if manifest.is_symlink() or manifest.stat().st_size>1024*1024:
            return None
        data=json.loads(manifest.read_text(encoding="utf-8"))
        models=available_signature(inputs)
        if models is None or data["inputs"]!=inputs or data["models"]!=models:
            step("Preview cache invalidated: source, settings or models changed")
            return None
        shape=data["shape"]
        hashes=data["hashes"]
        if (len(shape)!=3 or shape[2]!=4 or any(type(v) is not int or not 1<=v<=16384 for v in shape)
            or not 2<=len(hashes)<=min(MAX_FRAMES,inputs["n"])):
            return None
        size=shape[0]*shape[1]*4
        if size*len(hashes)>MAX_BYTES:
            return None
        frames=[]
        for i,expected in enumerate(hashes):
            path=folder/f"rgba-{i:04d}.bin"
            if path.is_symlink() or path.stat().st_size!=size:
                return None
            raw=path.read_bytes()
            if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=expected:
                return None
            frames.append(np.frombuffer(raw,dtype=np.uint8).reshape(shape).copy())
        step("Reusing %d verified preview frames — no repeated image processing",len(frames))
        return frames
    except (OSError,ValueError,TypeError,KeyError,MemoryError) as exc:
        log.info("Preview cache miss: %s",exc)
        return None

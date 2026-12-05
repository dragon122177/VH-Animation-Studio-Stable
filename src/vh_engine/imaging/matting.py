"""Optional local matte settings, conservative temporal filtering and ViTMatte.

Never reconstruct visible RGB or drop timestamps. Only independent image models
are cached for exactly identical consecutive input frames.
"""
import hashlib
from pathlib import Path
import numpy as np
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.progress import step
from vh_engine.imaging.protection import validate_polygons

MODELS = ("isnet-anime", "birefnet-general-lite", "birefnet-general")
DEFAULTS = dict(model="isnet-anime", edge="off", temporal=False, keep_framing=False)
VIT_ID = "hustvl/vitmatte-small-composition-1k"
VIT_REV = "6a58ad7646403c1df626fbd746900aec7361ea1d"
VIT_SHA = "bda9289db1bb6762d978b42d1c62ae3f34daf7497171a347a1d09657efd788cb"


def validate(options=None):
    if options is None:
        return dict(DEFAULTS)
    if not isinstance(options, dict) or set(options)-set(DEFAULTS)-{'protect_masks'}:
        raise VHError("Unknown AI matte settings.")
    result = dict(DEFAULTS, **options)
    if result["model"] not in MODELS or result["edge"] not in ("off","light","strong"):
        raise VHError("Unknown AI matte model or edge refinement.")
    if any(type(result[k]) is not bool for k in ("temporal","keep_framing")):
        raise VHError("Invalid AI matte checkbox settings.")
    if 'protect_masks' in result:
        result['protect_masks']=validate_polygons(result['protect_masks'])
    return result


def stabilize(alpha, previous, rgb, old_rgb):
    """Blend only already-partial pixels with small RGB and alpha changes.

    No motion compensation: moving/opaque/clear pixels must remain untouched.
    Use the previous unfiltered matte, avoiding accumulated temporal lag.
    """
    if previous is None or old_rgb is None:
        return alpha.copy()
    a=alpha.astype(np.int16)
    b=previous.astype(np.int16)
    stable=(a>0)&(a<255)&(b>0)&(b<255)&(np.abs(a-b)<=24)
    # Exclude the immediate neighborhood of moving pixels, not only the
    # changed pixel itself. Do not smooth the faintest emissions.
    import cv2
    changed=(np.abs(rgb.astype(np.int16)-old_rgb.astype(np.int16)).max(axis=2)>3)
    stable &= cv2.dilate(changed.astype(np.uint8),np.ones((3,3),np.uint8))==0
    stable &= (a>24)&(b>24)
    out=alpha.copy()
    out[stable]=((3*a[stable]+b[stable]+2)//4).astype(np.uint8)
    return out


def trimap(alpha,radius):
    """Three labels, with an uncertain band around the existing boundary."""
    import cv2
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*radius+1,2*radius+1))
    core=cv2.erode((alpha>=247).astype(np.uint8),kernel)!=0
    extent=cv2.dilate((alpha>8).astype(np.uint8),kernel)!=0
    # Retain even very low existing partial alpha as uncertain.
    extent |= alpha>0
    guide=np.full(alpha.shape,128,np.uint8)
    guide[~extent]=0
    guide[core]=255
    return guide


def refine_tiles(rgb,alpha,predict,radius,tile=512,context=64):
    """Blend overlapping tile predictions; change only unknown alpha pixels."""
    guide=trimap(alpha,radius)
    unknown=guide==128
    if not unknown.any():
        return alpha.copy()
    h,w=alpha.shape
    sums=np.zeros((h,w),np.float32)
    weights=np.zeros((h,w),np.float32)
    overlap=min(32,max(1,tile//8))
    for y in range(0,h,tile):
        for x in range(0,w,tile):
            y1,x1=min(h,y+tile),min(w,x+tile)
            top,left=max(0,y-overlap),max(0,x-overlap)
            bottom,right=min(h,y1+overlap),min(w,x1+overlap)
            keep=unknown[top:bottom,left:right]
            if not keep.any():
                continue
            a,b=max(0,top-context),max(0,left-context)
            c,d=min(h,bottom+context),min(w,right+context)
            values=np.asarray(predict(rgb[a:c,b:d],guide[a:c,b:d]))
            if values.shape!=(c-a,d-b) or values.dtype!=np.uint8:
                raise VHError("ViTMatte returned an invalid alpha image.")
            yy=np.arange(top,bottom)
            xx=np.arange(left,right)
            wy=np.minimum(1,np.minimum((yy-top+1)/(overlap+1),(bottom-yy)/(overlap+1)))
            wx=np.minimum(1,np.minimum((xx-left+1)/(overlap+1),(right-xx)/(overlap+1)))
            weight=(wy[:,None]*wx[None,:]).astype(np.float32)*keep
            sums[top:bottom,left:right]+=values[top-a:bottom-a,left-b:right-b]*weight
            weights[top:bottom,left:right]+=weight
    result=alpha.copy()
    selected=unknown&(weights>0)
    result[selected]=np.rint(sums[selected]/weights[selected]).astype(np.uint8)
    # Preserve faint existing effects and avoid a drastic erosion in one pass.
    # This is a conservative guard, not a guarantee of recovering missed effects.
    weak=(alpha>0)&(alpha<=30)
    result[weak]=np.maximum(result[weak],alpha[weak])
    return result

def vit_predictor():
    """Load pinned upstream safetensors; never execute remote model code."""
    try:
        import torch
        from transformers import VitMatteImageProcessor, VitMatteForImageMatting
        from huggingface_hub import hf_hub_download
    except Exception as exc:
        raise VHError("ViTMatte runtime missing. Open Animated preview to prepare optional dependencies.") from exc
    step("Preparing optional ViTMatte weights (103 MB on first use)")
    try:
        weights=Path(hf_hub_download(VIT_ID,"model.safetensors",revision=VIT_REV))
        checksum=hashlib.sha256()
        with weights.open("rb") as handle:
            for block in iter(lambda:handle.read(1024*1024),b""):
                checksum.update(block)
        if checksum.hexdigest()!=VIT_SHA:
            raise VHError("ViTMatte SHA-256 mismatch; remove the corrupt cached download and retry.")
        for filename in ("config.json","preprocessor_config.json"):
            hf_hub_download(VIT_ID,filename,revision=VIT_REV)
        processor=VitMatteImageProcessor.from_pretrained(VIT_ID,revision=VIT_REV,local_files_only=True)
        model=VitMatteForImageMatting.from_pretrained(VIT_ID,revision=VIT_REV,
                    local_files_only=True,use_safetensors=True)
        device=torch.device("cuda" if torch.cuda.is_available() else "cpu")
        model.to(device).eval()
        step("ViTMatte device: %s",device)
    except Exception as exc:
        raise VHError(f"ViTMatte initialization failed: {exc}") from exc

    def infer(rgb,guide):
        h,w=guide.shape
        inputs=processor(images=Image.fromarray(rgb),trimaps=Image.fromarray(guide),return_tensors="pt")
        with torch.inference_mode():
            alpha=model(**inputs.to(device)).alphas[0,0,:h,:w]
            if tuple(alpha.shape)!=(h,w) or not bool(torch.isfinite(alpha).all()):
                raise VHError("Invalid ViTMatte output.")
            return alpha.clamp(0,1).mul(255).round().byte().cpu().numpy()
    def predict(rgb,guide):
        nonlocal device
        try:
            return infer(rgb,guide)
        except torch.cuda.OutOfMemoryError:
            if device.type!="cuda":
                raise
            step("ViTMatte CUDA memory exhausted; retrying the same tile on CPU (slower)")
        # Leave the exception scope first so temporary CUDA tensors are released.
        device=torch.device("cpu")
        model.to(device)
        import gc
        gc.collect()
        torch.cuda.empty_cache()
        return infer(rgb,guide)
    return predict

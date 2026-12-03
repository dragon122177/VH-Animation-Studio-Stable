"""Local bootstrap. Install only missing components; never write game files."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import re
import urllib.request
import urllib.error

ROOT = Path(__file__).resolve().parents[3]
CORE = ('PySide6', 'UnityPy', 'PIL', 'numpy', 'cv2', 'imageio_ffmpeg')
MODEL_NAME = 'RealESRGAN_x4plus_anime_6B.pth'
MODEL_URL = 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/' + MODEL_NAME
MODEL_SHA256 = 'f872d837d3c90ed2e05227bed711af5671a6fd1c9f7d7e91c911a61f155e99da'
MODEL_SIZE = 17938799


def run(*args):
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def probe(code):
    return subprocess.run([sys.executable, '-c', code], cwd=ROOT).returncode == 0


def pip(*args):
    run('-m', 'pip', 'install', '--disable-pip-version-check', *args)


def profile(request, root=ROOT):
    if request in ('Full', 'Core'):
        return request
    marker = root / '.vh_runtime' / 'profile.txt'
    if marker.is_file():
        saved = marker.read_text(encoding='utf-8').strip()
        if saved in ('Full', 'Core'):
            return saved
    return 'Full' if (root / 'VH-PORTABLE').is_file() else 'Core'


def install_core():
    code = 'import ' + ', '.join(CORE)
    if probe(code):
        return
    if not probe('import pip'):
        run('-m', 'ensurepip', '--upgrade')
    print('Installing VH desktop and media dependencies...', flush=True)
    pip('.[gui]')
    if not probe(code):
        raise RuntimeError('Core dependency verification failed')


def download_verified(target, url, sha256, maximum, opener=None, exact_size=None):
    """Resume a bounded, SHA-256-pinned download; publish only verified files."""
    from vh_engine.progress import step, tick
    from vh_engine.studio.services import JsonList
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    opener = opener or urllib.request.urlopen
    def hash_file(path):
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024*1024), b""):
                h.update(block)
        return h.hexdigest()
    def valid(path):
        if not path.is_file():
            return False
        size = path.stat().st_size
        return 0 < size <= maximum and (exact_size is None or size == exact_size) and hash_file(path) == sha256
    with JsonList(target.with_name(target.name + ".download")).exclusive():
        if target.exists():
            step("Verifying cached model: %s", target.name)
            if not valid(target):
                raise ValueError("Invalid cached model. Move the file aside and retry: " + str(target))
            step("Using cached model: %s", target.name)
            return target
        if part.exists():
            if valid(part):
                os.replace(part, target)
                return target
            if part.stat().st_size >= maximum:
                part.unlink()
        offset = part.stat().st_size if part.is_file() else 0
        headers = {"User-Agent": "VH-model-download/1", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        step("%s %s", "Resuming model download" if offset else "First-use model download", target.name)
        req = urllib.request.Request(url, headers=headers)
        try:
            response = opener(req, timeout=60)
        except urllib.error.HTTPError as exc:
            if offset and exc.code == 416:
                part.unlink(missing_ok=True)
                offset = 0
                headers.pop("Range", None)
                response = opener(urllib.request.Request(url, headers=headers), timeout=60)
            else:
                raise
        with response as src:
            status = getattr(src, "status", 200)
            hdr = getattr(src, "headers", {})
            length = hdr.get("Content-Length")
            expected = exact_size
            if status == 206:
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", hdr.get("Content-Range", ""))
                if not match or int(match[1]) != offset or int(match[2]) != int(match[3])-1:
                    raise ValueError("Invalid resume response")
                expected = int(match[3])
            elif status == 200:
                offset = 0
                if length and str(length).isdigit():
                    expected = int(length)
            else:
                raise ValueError(f"Unexpected download status {status}")
            if expected is not None and (expected > maximum or (exact_size is not None and expected != exact_size)):
                raise ValueError("Unexpected model size")
            size = offset
            with part.open("ab" if offset else "wb") as out:
                tick("Downloading " + target.name + " (bytes)", size, expected)
                while block := src.read(1024*1024):
                    size += len(block)
                    if size > maximum or (expected is not None and size > expected):
                        raise ValueError("Unexpected model size")
                    out.write(block)
                    out.flush()
                    tick("Downloading " + target.name + " (bytes)", size, expected)
        if expected is not None and size != expected:
            raise OSError("Incomplete model download. Retry to resume.")
        step("Verifying SHA-256: %s", target.name)
        if not valid(part):
            part.unlink(missing_ok=True)
            raise ValueError("Model download failed SHA-256 verification; retry will download again.")
        os.replace(part, target)
        step("Model verified and cached: %s", target.name)
        return target


def download_weights(target, opener=None):
    if target.is_file():
        return  # preserve preexisting user-selected models
    return download_verified(target, MODEL_URL, MODEL_SHA256, MODEL_SIZE, opener, exact_size=MODEL_SIZE)


def install_torch():
    print("Checking PyTorch / Torchvision (existing GPU runtimes are retained)...", flush=True)
    if not probe('import torch, torchvision'):
        if probe('import torch'):
            raise RuntimeError('Existing PyTorch needs a matching torchvision. Repair it explicitly.')
        print("Installing missing CPU PyTorch runtime...", flush=True)
        pip('torch==2.8.0', 'torchvision==0.23.0', '--index-url', 'https://download.pytorch.org/whl/cpu')
    if not probe('import torch, torchvision'):
        raise RuntimeError('PyTorch runtime verification failed')


def install_sharpening_runtime():
    print('Checking Real-ESRGAN dependencies...', flush=True)
    install_torch()
    sharp_probe = 'from vh_engine.imaging.ai import prepare_realesrgan; prepare_realesrgan(); import realesrgan; from basicsr.archs.rrdbnet_arch import RRDBNet'
    if not probe(sharp_probe):
        print('Installing missing Real-ESRGAN dependencies...', flush=True)
        pip('setuptools<81', 'wheel')
        pip('--no-build-isolation', 'basicsr==1.4.2', 'realesrgan==0.3.0')
    if not probe(sharp_probe):
        raise RuntimeError('Real-ESRGAN import verification failed')
    print('Real-ESRGAN runtime verified.', flush=True)


def install_sharpening():
    install_sharpening_runtime()
    from vh_engine.ops.video.frames import esrgan_weights
    if not esrgan_weights():
        print('Downloading and verifying Real-ESRGAN anime weights...', flush=True)
        download_weights(ROOT / 'models' / 'realesrgan' / MODEL_NAME)
    run('-c', 'import os; os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"]="1"; from vh_engine.ops.video.frames import _esrgan_engine; _esrgan_engine()')


def install_enhancement():
    """Prepare only the optional model loader; no model weights downloaded here."""
    check = 'from spandrel import ModelLoader, ImageModelDescriptor'
    install_torch()
    print('Checking optional enhancement loader...', flush=True)
    if not probe(check):
        print('Installing missing Spandrel dependency...', flush=True)
        pip('spandrel==0.4.2')
    if not probe(check):
        raise RuntimeError('Optional enhancement runtime verification failed')


def install_ai():
    if not probe('import rembg, onnxruntime'):
        pip('rembg[cpu]>=2.0.67,<3')
    print('Preparing the anime segmentation model...', flush=True)
    run('-c', 'from rembg import new_session; new_session("isnet-anime", providers=["CPUExecutionProvider"])')
    install_sharpening()


def setup(request='Auto'):
    if request == 'Sharpen':
        install_core()
        install_sharpening()
        install_enhancement()
        return
    selected = profile(request)
    state = ROOT / '.vh_runtime'
    state.mkdir(exist_ok=True)
    install_core()
    if selected == 'Full':
        # Avoid heavy model initialization on normal launches after a verified full setup.
        ready = state / 'ai-ready.txt'
        stamp = f'{sys.version_info.major}.{sys.version_info.minor}:1'
        from importlib.util import find_spec
        from vh_engine.ops.video.frames import esrgan_weights
        model = Path(os.environ.get('U2NET_HOME', ROOT / 'models' / 'rembg')) / 'isnet-anime.onnx'
        installed = all(find_spec(x) is not None for x in ('rembg', 'onnxruntime', 'torch', 'torchvision', 'basicsr', 'realesrgan'))
        if request == 'Full' or not (ready.is_file() and ready.read_text().strip() == stamp and installed and model.is_file() and esrgan_weights()):
            ready.unlink(missing_ok=True)
            install_ai()
            ready.write_text(stamp, encoding='utf-8')
    (state / 'profile.txt').write_text(selected, encoding='utf-8')


def preview_runtime(model):
    """Explicitly approved runtime-only preparation; no game or model writes."""
    if model == "esrgan":
        install_sharpening_runtime()
    elif model == "enhancement":
        install_enhancement()
    elif model == "matte":
        check = 'import rembg, onnxruntime; from rembg.sessions import sessions_names; assert all(x in sessions_names for x in ("isnet-anime","birefnet-general","birefnet-general-lite"))'
        if not probe(check):
            print('Installing missing segmentation runtime...', flush=True)
            # Do not replace an existing ONNX GPU runtime with a CPU wheel.
            if probe("import onnxruntime"):
                pip("rembg>=2.0.67,<3")
            else:
                pip("rembg[cpu]>=2.0.67,<3")
        if not probe(check):
            raise RuntimeError("Segmentation runtime verification failed; check installed rembg version.")
    elif model == "vitmatte":
        install_torch()
        check = "from transformers import VitMatteImageProcessor, VitMatteForImageMatting; from huggingface_hub import hf_hub_download"
        if not probe(check):
            if probe("import transformers"):
                raise RuntimeError("Existing Transformers runtime needs explicit repair; not replacing it automatically.")
            pip("transformers==4.55.4")
        if not probe(check):
            raise RuntimeError("ViTMatte runtime verification failed.")
    else:
        raise ValueError('Unknown preview runtime')
    print('Optional runtime verified.', flush=True)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == "PreviewRuntime":
        preview_runtime(sys.argv[2])
    else:
        setup(sys.argv[1] if len(sys.argv) > 1 else 'Auto')

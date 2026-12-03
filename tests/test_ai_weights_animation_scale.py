import numpy as np
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.ops.video import frames as F, cutin_flip as V
from vh_engine.ops.video.preview import display_scale
from vh_engine.bootstrap import setup as vh_setup


def test_existing_model_no_download(tmp_path, monkeypatch):
    p = tmp_path/'existing.pth'; p.write_bytes(b'local')
    monkeypatch.setattr(F,'esrgan_weights',lambda:p)
    monkeypatch.setattr(vh_setup,'download_weights',lambda *a:pytest.fail('downloaded existing model'))
    assert F.ensure_esrgan_weights()==p


def test_missing_model_download_once(tmp_path, monkeypatch):
    monkeypatch.setattr(vh_setup,'ROOT',tmp_path)
    p=tmp_path/'models'/'realesrgan'/vh_setup.MODEL_NAME
    monkeypatch.setattr(F,'esrgan_weights',lambda:p if p.is_file() else None)
    calls=[]
    def download(target):
        calls.append(target); target.parent.mkdir(parents=True); target.write_bytes(b'model')
    monkeypatch.setattr(vh_setup,'download_weights',download)
    assert F.ensure_esrgan_weights()==F.ensure_esrgan_weights()==p
    assert calls==[p]


@pytest.mark.parametrize('percent,expected',[(80,3840),(100,4800),(125,6000)])
def test_scaled_width(percent,expected):
    assert V.scaled_size(4800,percent)==expected


def test_invalid_size():
    with pytest.raises(VHError): V.scaled_size(4800,0)


def test_preview_relative_scale():
    im=Image.new('RGBA',(100,100),(12,34,56,255))
    assert display_scale(im,100) is im
    assert display_scale(im,80).getchannel('A').getbbox()==(10,10,90,90)
    assert display_scale(im,125).size==im.size
    assert np.asarray(im)[...,3].all()


def test_sharpen_setup_does_not_change_profile(monkeypatch,tmp_path):
    monkeypatch.setattr(vh_setup,'ROOT',tmp_path)
    calls=[]
    monkeypatch.setattr(vh_setup,'install_core',lambda:calls.append('core'))
    monkeypatch.setattr(vh_setup,'install_sharpening',lambda:calls.append('sharp'))
    monkeypatch.setattr(vh_setup,'install_enhancement',lambda:calls.append('enhance'))
    vh_setup.setup('Sharpen')
    assert calls==['core','sharp','enhance'] and not (tmp_path/'.vh_runtime').exists()



def test_resume_verified_download(tmp_path):
    from io import BytesIO
    import hashlib
    data = b"complete-model"
    target = tmp_path / "model.pth"
    target.with_suffix(".pth.part").write_bytes(data[:5])
    class Response(BytesIO):
        status = 206
        headers = {"Content-Range": f"bytes 5-{len(data)-1}/{len(data)}"}
    def opener(req, timeout):
        assert req.get_header("Range") == "bytes=5-"
        return Response(data[5:])
    assert vh_setup.download_verified(target, "https://example.invalid/model", hashlib.sha256(data).hexdigest(), len(data), opener) == target
    assert target.read_bytes() == data
    assert not target.with_suffix(".pth.part").exists()


def test_resume_server_ignores_range(tmp_path):
    from io import BytesIO
    import hashlib
    data = b"complete-model"
    target = tmp_path / "model.pth"
    target.with_suffix(".pth.part").write_bytes(b"old")
    class Response(BytesIO):
        status = 200
        headers = {"Content-Length": str(len(data))}
    vh_setup.download_verified(target, "https://example.invalid/model", hashlib.sha256(data).hexdigest(), len(data), lambda *a,**k: Response(data))
    assert target.read_bytes() == data


def test_bad_download_not_published(tmp_path):
    from io import BytesIO
    target = tmp_path / "model.pth"
    with pytest.raises(ValueError, match="SHA-256"):
        vh_setup.download_verified(target, "https://example.invalid/model", "0"*64, 10, lambda *a,**k: BytesIO(b"bad"))
    assert not target.exists()


def test_preview_worker_missing_runtime_without_processing(tmp_path,monkeypatch):
    import json
    from vh_engine.ops.video import preview
    (tmp_path / "args.json").write_text(json.dumps({"sharp":"esrgan"}))
    monkeypatch.setattr(preview,"runtime_needed",lambda args:"esrgan")
    monkeypatch.setattr(preview,"sequence",lambda **args:pytest.fail("processed without dependencies"))
    assert preview.worker(tmp_path)==3
    assert not (tmp_path/"result.pkl").exists()

# VH — external components

VH is maintained by VCVH. Master Duel and its game assets, catalogs, formats and animation resources remain subject to the rights and terms of their respective owners. VH is unofficial and does not bundle those game resources.

VH uses external libraries including UnityPy, Pillow, NumPy, OpenCV, imageio-ffmpeg and PySide6. Optional AI workflows may use rembg, ONNX Runtime, PyTorch, Real-ESRGAN and BasicSR. Their respective licenses and the separate terms of model weights apply. Dependencies are installed locally; they are not redistributed in this source package. An optional card database can be imported from YGOPRODeck under its provider terms. No license to third-party material is granted by VH.

- APISR model weights: https://huggingface.co/HikariDawn/APISR (GPL-3.0 as listed by the model repository); project: https://github.com/Kiteretsu77/APISR. Downloaded separately on demand, not bundled.
- Spandrel optional model runtime: https://github.com/chaiNNer-org/spandrel ; installed separately from PyPI, subject to its own license.

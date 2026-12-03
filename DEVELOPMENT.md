# Development

Run the application with `VH.bat` on Windows. From the application directory, use:

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q
```

Install the optional `dev` extra if pytest is missing. Tests are named for their behavior rather than release numbers. Simulated bundle tests can run without UnityPy; actual Unity serialization and the Qt desktop require their real libraries. Run Windows setup, preview, segmentation, Real-ESRGAN, game-resource writes, Spine and effects, ZIP export and restore on a supported machine before promoting a release.

The package version in `pyproject.toml` and `src/vh_engine/__init__.py` must agree. Use semantic versions. Package discovery is automatic; add modules to the functional package that owns the behavior. Preserve game-format contracts and the journal wire format. Explain compatibility, memory and recovery decisions in comments. Use specific, coherent commits and keep real development history.

Generate `updates/studio.json` from the supported baseline and new source using `tools/build_channel.py`. Publish the source and manifest together on main. The channel manages Python files and selected documentation only; launcher or dependency changes require a separate guarded package. Never publish local settings, runtime folders, models, history or target resources. Preserve license and external notices.

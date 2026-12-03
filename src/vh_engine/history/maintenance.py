"""VH V16 maintenance primitives. No network or game-specific dependencies."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import math
import wave
from vh_engine.studio.services import replace_copy


@contextmanager
def write_rollback(paths, recovery_dir):
    """Snapshot existing targets on disk before a synchronous operation.

    Restore on exceptions; retain recovery files if restoring fails. Caller must
    serialize writers and ensure the target application is closed. Not a crash journal.
    """
    recovery_dir = Path(recovery_dir)
    recovery_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='vh16-operation-', dir=recovery_dir))
    saved = {}
    keep = False
    try:
        for value in paths:
            p = Path(value)
            if p in saved:
                continue
            if p.is_symlink() or (p.exists() and not p.is_file()):
                raise ValueError(f'Not a regular target: {p}')
            backup = folder / str(len(saved)) if p.exists() else None
            if backup is not None:
                replace_copy(p, backup)
            saved[p] = backup
        # Mapping for manual recovery if an OS-level write fails.
        import json
        (folder / 'recovery.json').write_text(json.dumps({str(p): b.name if b else None for p,b in saved.items()}, indent=2), encoding='utf-8')
        try:
            yield
        except BaseException as original:
            errors = []
            for p, backup in reversed(list(saved.items())):
                try:
                    if backup is None:
                        p.unlink(missing_ok=True)
                    else:
                        replace_copy(backup, p)
                except Exception as exc:
                    errors.append(str(exc))
            if errors:
                keep = True
                raise RuntimeError(f'Rollback incomplete; recovery files retained in {folder}: {errors}') from original
            raise
    finally:
        if not keep:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)


def positive_duration(value):
    if isinstance(value, bool):
        raise ValueError('Duration must be finite and positive')
    n = float(value)
    if not math.isfinite(n) or n <= 0:
        raise ValueError('Duration must be finite and positive')
    return n


def wav_info(path):
    """Validate a complete PCM WAV, reading in bounded chunks."""
    with wave.open(str(path), 'rb') as f:
        channels, width, rate, frames = f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()
        if channels not in (1, 2) or width not in (1,2,3,4) or rate <= 0 or frames <= 0 or f.getcomptype() != 'NONE':
            raise ValueError('Invalid or empty PCM WAV')
        remaining = frames
        while remaining:
            count = min(remaining, 65536)
            if len(f.readframes(count)) != count * channels * width:
                raise ValueError('Truncated PCM WAV')
            remaining -= count
    return channels, width, rate, frames


def select_animation(names, requested, default='animation'):
    names = list(names)
    if not names:
        raise ValueError('Skeleton has no animations')
    chosen = requested if requested is not None else (default if default in names else names[0])
    if chosen not in names:
        raise ValueError(f'Unknown animation: {chosen!r}')
    return chosen

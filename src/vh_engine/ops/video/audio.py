"""VH media-to-WAV conversion with atomic publication and explicit audio mapping."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import wave
from vh_engine.history.maintenance import positive_duration, wav_info
from vh_engine.errors import VHError
from vh_engine.progress import step

LOUD_FILTERS = ('acompressor=threshold=-20dB:ratio=4:attack=5:release=120',
                'loudnorm=I=-8:TP=-1.0:LRA=11', 'alimiter=limit=0.97')


def ffmpeg_exe():
    executable = shutil.which('ffmpeg')
    if executable:
        return executable
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise VHError('FFmpeg unavailable in the existing environment.') from exc


def _run(args):
    try:
        completed = subprocess.run(args, capture_output=True, text=True, encoding='utf-8',
                                   errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as exc:
        raise VHError(f'Cannot launch FFmpeg: {exc}') from exc
    return completed.returncode, completed.stderr


def _probe(source):
    return _run([ffmpeg_exe(), '-hide_banner', '-nostdin', '-i', str(source)])[1]


def video_length(src):
    duration = re.search(r'\bDuration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', _probe(src))
    if not duration:
        raise VHError(f'Cannot read duration of {Path(src).name}')
    hours, minutes, seconds = map(float, duration.groups())
    try:
        return positive_duration(hours*3600 + minutes*60 + seconds)
    except ValueError as exc:
        raise VHError('Invalid source duration') from exc


def has_audio(src):
    return bool(re.search(r'\bStream\s+#.*?\bAudio:', _probe(src)))


def _atempo(ratio):
    remainder = positive_duration(ratio)
    stages = []
    while not 0.5 <= remainder <= 2:
        factor = 2 if remainder > 2 else 0.5
        stages.append(f'atempo={factor:.1f}')
        remainder /= factor
    return stages + [f'atempo={remainder:.8g}']


def extract(src, out_wav, duration=None, loud=True):
    source, destination = Path(src), Path(out_wav)
    if source.is_dir():
        raise VHError('A frame folder has no audio track. Choose a separate sound.')
    if source.resolve() == destination.resolve():
        raise VHError('Source and output must be different files')
    if not has_audio(source):
        raise VHError(f'{source.name} has no audio track')
    filters = []
    if duration is not None:
        try:
            ratio = video_length(source) / positive_duration(duration)
            if abs(ratio - 1) > 0.01:
                filters.extend(_atempo(ratio))
        except (ValueError, TypeError, OverflowError) as exc:
            raise VHError('Invalid audio duration') from exc
    if loud:
        filters.extend(LOUD_FILTERS)
    command = [ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
               '-i', str(source), '-map', '0:a:0', '-vn', '-ac', '2', '-ar', '44100', '-c:a', 'pcm_s16le']
    if filters:
        command.extend(['-af', ','.join(filters)])
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix='.vh-audio-', suffix='.wav', dir=destination.parent)
    os.close(fd)
    temporary = Path(path)
    step('Extracting audio from %s', source.name)
    try:
        status, details = _run(command + [str(temporary)])
        if status:
            raise VHError(f'FFmpeg conversion failed: {details.strip()[-300:]}')
        try:
            channels, width, rate, count = wav_info(temporary)
            if (channels, width, rate) != (2, 2, 44100) or count <= 0:
                raise ValueError('Unexpected PCM layout')
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            raise VHError(f'Invalid FFmpeg output: {exc}') from exc
        os.replace(temporary, destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)

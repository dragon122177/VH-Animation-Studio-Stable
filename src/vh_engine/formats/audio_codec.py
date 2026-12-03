"""PCM WAV conversion and FSB5 single-sample writer.

No external executable or model is required for supported integer WAV inputs.
"""
import struct
import wave
import numpy as np
from vh_engine.errors import VHError

RATES = (None, 8000, 11000, 11025, 16000, 22050, 24000, 32000, 44100, 48000)
FREQ = {rate: i for i, rate in enumerate(RATES) if rate is not None}


def build_fsb5_pcm16(pcm, channels, rate):
    if isinstance(channels, bool) or channels not in (1, 2) or rate not in FREQ:
        raise ValueError('Unsupported sample layout')
    stride = channels * 2
    frames, remainder = divmod(len(pcm), stride)
    if remainder or not 0 < frames < 2**30:
        raise ValueError('PCM must contain complete nonempty frames within FSB5 limits')
    payload = bytes(pcm).ljust((len(pcm)+31)//32*32, b'\0')
    if len(payload) >= 2**32:
        raise ValueError('FSB5 payload too large')
    header = bytearray(60)
    struct.pack_into('<4s6I', header, 0, b'FSB5', 1, 1, 8, 0, len(payload), 2)
    struct.pack_into('<Q', header, 28, 1)
    sample = (frames * 2**34) + (channels-1)*32 + 2*FREQ[rate]
    return bytes(header) + sample.to_bytes(8, 'little') + payload


def read_wav(path):
    try:
        with wave.open(str(path), 'rb') as source:
            channels = source.getnchannels()
            width = source.getsampwidth()
            rate = source.getframerate()
            count = source.getnframes()
            if channels not in (1, 2) or width not in (1,2,3,4) or rate < 1 or count < 1 or source.getcomptype() != 'NONE':
                raise ValueError('Unsupported or empty PCM WAV')
            raw = source.readframes(count)
        if len(raw) != count * channels * width:
            raise ValueError('Truncated WAV')
    except (wave.Error, EOFError, ValueError) as exc:
        raise VHError(f'{path}: invalid PCM WAV ({exc})') from exc
    if width == 2 and rate in FREQ:
        return raw, channels, rate
    if width == 1:
        values = (np.frombuffer(raw, dtype='u1').astype('i4') - 128) * 256
    elif width == 3:
        octets = np.frombuffer(raw, dtype='u1').reshape(-1,3).astype('i4')
        # Discard the lowest byte; the remaining two are a signed PCM16 value.
        values = ((octets[:,2] * 256 + octets[:,1] + 32768) % 65536) - 32768
    else:
        values = np.frombuffer(raw, dtype=f'<i{width}').astype('i8') >> (8*(width-2))
    values = values.reshape(-1,channels)
    if rate not in FREQ:
        target_count = max(1, round(count*48000/rate))
        if target_count * channels * 2 >= 2**32 or target_count > 48000*60*60:
            raise VHError('Resampled audio is too large; trim the source first')
        points = np.linspace(0, count-1, target_count)
        values = np.column_stack([np.interp(points, np.arange(count), col) for col in values.T])
        rate = 48000
    return np.rint(values).clip(-32768,32767).astype('<i2').tobytes(), channels, rate

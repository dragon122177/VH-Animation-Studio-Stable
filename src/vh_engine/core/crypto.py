"""Game catalog format codec. XOR obfuscation, not secure encryption.
Compatibility requires the game's subtractive generator and offset 31.
"""
from collections import OrderedDict
from threading import RLock
import numpy as np

_MOD = 2147483647

class NetRandom:
    def __init__(self, seed: int, inextp: int = 31):
        # Work in a zero-based 55-cell circular buffer.
        self._ring = [0] * 55
        current = 161803398 - abs(seed)
        self._ring[-1] = current
        prior = 1
        for slot in range(1, 55):
            pos = (21 * slot) % 55 - 1
            self._ring[pos] = prior
            prior, current = (current - prior) % _MOD, prior
        for _ in range(4):
            for pos in range(55):
                self._ring[pos] = (self._ring[pos] - self._ring[(pos + 31) % 55]) % _MOD
        self._cursor = 0
        self._lag = inextp % 55

    def sample(self):
        result = (self._ring[self._cursor] - self._ring[self._lag]) % _MOD
        self._ring[self._cursor] = result
        self._cursor = (self._cursor + 1) % 55
        self._lag = (self._lag + 1) % 55
        return result

    def next_byte(self):
        return (self.sample() * 256) // _MOD

_CACHE = OrderedDict()
_LOCK = RLock()
_CACHE_LIMIT = 2


def _keystream(key, size):
    with _LOCK:
        generator, stream = _CACHE.get(key, (None, None))
        if generator is None:
            generator, stream = NetRandom(sum(key.encode('utf-8'))), np.empty(0, dtype=np.uint8)
        if len(stream) < size:
            extra = np.fromiter((generator.next_byte() for _ in range(size - len(stream))), dtype=np.uint8, count=size-len(stream))
            stream = np.concatenate((stream, extra))
        _CACHE[key] = generator, stream
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_LIMIT:
            _CACHE.popitem(last=False)
        return stream[:size]


def crypt(data: bytes, key: str = 'manifest') -> bytes:
    return np.bitwise_xor(np.frombuffer(data, dtype=np.uint8), _keystream(key, len(data))).tobytes()

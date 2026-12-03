"""Read card identifiers and names from the installed game."""
import re
import struct
import unicodedata
import zlib
import numpy as np
import UnityPy
from vh_engine.core.journal import home_dir
from vh_engine.errors import AssetMissing
from vh_engine.installation.game_catalog import LocalCardCatalog


def _keystream(n: int, key: int) -> np.ndarray:
    positions = np.arange(n, dtype=np.uint64)
    values = ((positions + key + 573) * key) ^ (positions % 7)
    return values.astype(np.uint8)


def _unmask(enc, key):
    return np.bitwise_xor(np.frombuffer(enc, dtype=np.uint8), _keystream(len(enc), key)).tobytes()


def text_decrypt(enc: bytes, key: int) -> bytes:
    return zlib.decompress(_unmask(enc, key))


def find_key(enc: bytes) -> int:
    for key in range(1024):
        try:
            probe = zlib.decompressobj().decompress(_unmask(enc[:512], key), 4096)
            if probe or len(enc) <= 512:
                text_decrypt(enc, key)
                return key
        except zlib.error:
            pass
    raise AssetMissing('Card text format not recognized in the installed game')


def _textasset(data: bytes) -> bytes:
    for obj in UnityPy.load(data).objects:
        if obj.type.name == 'TextAsset':
            value = obj.read().m_Script
            return value.encode('utf-8', 'surrogateescape') if isinstance(value, str) else bytes(value)
    raise AssetMissing('Card resource contains no TextAsset')


def _split(indx: bytes, blob: bytes) -> list:
    # The index carries a pair of 32-bit offsets per record, including sentinel.
    offsets = [struct.unpack_from('<I', indx, pos)[0] for pos in range(0, len(indx)-3, 8)][1:]
    if any(a > b or b > len(blob) for a, b in zip(offsets, offsets[1:])):
        raise AssetMissing('Invalid card name offsets')
    return [blob[a:b].decode('utf-8', 'replace').rstrip('\x00') for a, b in zip(offsets, offsets[1:])]


def fold(s: str) -> str:
    normalized = unicodedata.normalize('NFKD', s)
    letters = ''.join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r'[^\w]+', ' ', letters.casefold()).strip()


class CardDB(LocalCardCatalog):
    def __init__(self, game, lang=None):
        cache = home_dir() / game.install_id / f"cards_{lang or 'auto'}.json"
        super().__init__(game, lang, cache=cache, unity_load=UnityPy.load,
                         decode=text_decrypt, find_key=find_key, split=_split, textasset=_textasset)

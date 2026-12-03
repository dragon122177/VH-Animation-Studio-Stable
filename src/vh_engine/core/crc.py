"""Map game logical paths to their case-sensitive CRC-32 filenames.

The game's logical resource names are case-sensitive. Remove only the exact
placeholder markers below; do not lowercase, normalize slashes or resolve
relative segments. A different input byte sequence identifies a different asset.
"""
from binascii import crc32

_MARKERS = ("#/", "<_PLATFORM_>/", "<_RESOURCE_TYPE_>", "<_CARD_ILLUST_>")


def get_crc(path: str) -> str:
    if not isinstance(path, str):
        raise TypeError("Logical path must be text")
    canonical = path
    for marker in _MARKERS:
        canonical = canonical.replace(marker, "")
    return f"{crc32(canonical.encode('utf-8')):08x}"


def resolve_illust(path: str, region: str = "tcg") -> str:
    if not isinstance(path, str) or not isinstance(region, str):
        raise TypeError("Resource path and illustration region must be text")
    return region.join(path.split("<_CARD_ILLUST_>"))

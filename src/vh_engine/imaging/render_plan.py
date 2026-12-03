"""Resource preparation for video-backed animations and effects."""
from contextlib import contextmanager
from pathlib import Path
from math import isfinite
from vh_engine.errors import VHError


def save_preview(sheet, directory, *, premultiplied, composite):
    if not directory:
        return
    destination = Path(directory)
    destination.mkdir(parents=True, exist_ok=True)
    sheet.save(destination / 'sheet.png')
    with composite(sheet, premultiplied) as preview:
        preview.save(destination / 'preview_dark.png')


@contextmanager
def scaled_atlas(sheet, regions, factor):
    """Use the actual rounded texture dimensions to map atlas boundaries."""
    if not isfinite(factor) or not 0 < factor <= 1:
        raise VHError('Invalid texture scale')
    if factor == 1:
        yield sheet, regions
        return
    width, height = sheet.size
    target = tuple(max(4, int(length * factor) // 4 * 4) for length in (width, height))
    if target == sheet.size:
        yield sheet, regions
        return
    def project(start, length, old, new):
        a = min(new - 1, max(0, start * new // old))
        b = min(new, max(a + 1, (start + length) * new // old))
        return a, b - a
    mapped = []
    for name, x, y, w, h in regions:
        left, span_x = project(x, w, width, target[0])
        top, span_y = project(y, h, height, target[1])
        mapped.append((name, left, top, span_x, span_y))
    from PIL import Image
    with sheet.resize(target, Image.Resampling.LANCZOS) as reduced:
        yield reduced, mapped


@contextmanager
def texture_canvas(sheet,lossless):
    """Align BC7 blocks by padding outside atlas regions, never resampling."""
    if lossless:
        yield sheet
        return
    size=tuple((v+3)//4*4 for v in sheet.size)
    if size==sheet.size:
        yield sheet
        return
    from PIL import Image
    with Image.new("RGBA",size) as padded:
        padded.paste(sheet,(0,0))
        yield padded


def stage_resources(tx, operations, *, expected=None, checksum):
    """Resolve and validate every input before invoking the expensive serializers."""
    from vh_engine.core.crc import get_crc
    prepared = []
    for logical, transform in operations:
        path = tx.game.find(get_crc(logical))
        if path is None:
            raise VHError(f'Missing resource: {logical}')
        if hasattr(tx, '_observe'):
            tx._observe(path)
        data = path.read_bytes()
        if expected is not None and checksum(data) != expected.get(logical):
            raise VHError(f'{logical} changed during processing; no game files were written')
        prepared.append((path, data, transform))
    for path, data, transform in prepared:
        tx.put_existing(path, transform(data))


def effect_metadata(source, eid, count, sheet, grid, size):
    return dict(source=str(source), effect_id=eid, frames=count,
                sheet=list(sheet.size), grid=list(grid), max_size=size)

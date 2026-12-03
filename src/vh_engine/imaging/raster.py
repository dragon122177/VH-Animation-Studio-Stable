"""VH raster geometry and straight-alpha padding; independent of game formats."""
import operator
import numpy as np
from PIL import Image


def _pixels(image, channels):
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != channels or min(image.shape[:2]) < 1:
        raise ValueError(f'Expected a nonempty uint8 image with {channels} channels')
    return image


def dimensions(width, height, cell, *, height_only=False):
    cell = operator.index(cell)
    if min(width, height, cell) < 1:
        raise ValueError('Frame dimensions must be positive')
    if height_only:
        return max(4, 4 * round(cell * width / (4 * height))), cell
    scale = cell / max(width, height)
    return max(4, round(width * scale)) if width < height else cell, max(4, round(height * scale)) if height < width else cell


def resize_rgba(frame, cell, *, height_only=False):
    frame = _pixels(frame, 4)
    if cell == 0:
        return frame
    size = dimensions(frame.shape[1], frame.shape[0], cell, height_only=height_only)
    if size == (frame.shape[1], frame.shape[0]):
        return frame
    return np.asarray(Image.fromarray(frame).resize(size, Image.Resampling.LANCZOS)).copy()


def opaque_rgba(frame, cell, *, full, resize):
    frame = _pixels(frame, 3)
    cell = operator.index(cell)
    if cell < 0:
        raise ValueError('Frame size must be nonnegative')
    height, width = frame.shape[:2]
    if full:
        size = (width, height) if cell == 0 else dimensions(width, height, cell, height_only=True)
    else:
        side = min(height, width)
        y, x = (height - side) // 2, (width - side) // 2
        frame = frame[y:y + side, x:x + side]
        size = (side, side) if cell == 0 else (cell, cell)
    rgb = frame if frame.shape[:2] == (size[1], size[0]) else resize(frame, size)
    output = np.empty((size[1], size[0], 4), dtype=np.uint8)
    output[..., :3] = rgb
    output[..., 3] = 255
    return output


def pad_rgb(frame, iterations=6):
    """Extend actual edge colors, never RGB hidden under zero alpha.

    Four-neighbor wavefront uses deterministic source priority on ties; keeps
    alpha and all visible pixels byte-identical and never changes the input.
    """
    frame = _pixels(frame, 4)
    iterations = operator.index(iterations)
    if iterations < 0:
        raise ValueError('Padding iterations must be nonnegative')
    result = frame.copy()
    reached = frame[..., 3] != 0
    if not reached.any() or reached.all():
        return result
    pairs = ((np.s_[1:, :], np.s_[:-1, :]), (np.s_[:-1, :], np.s_[1:, :]),
             (np.s_[:, 1:], np.s_[:, :-1]), (np.s_[:, :-1], np.s_[:, 1:]))
    for _ in range(iterations):
        next_reached = reached.copy()
        for dst, src in pairs:
            fill = ~next_reached[dst] & reached[src]
            result[dst][..., :3][fill] = result[src][..., :3][fill]
            next_reached[dst][fill] = True
        if np.array_equal(next_reached, reached) or next_reached.all():
            break
        reached = next_reached
    return result


def composite_preview(image, premultiplied=False, background=(40, 40, 40)):
    """Composite RGBA on an opaque inspection background, with bounded integer math."""
    from PIL import Image
    import numpy as np
    rgba = np.asarray(image.convert('RGBA'), dtype=np.uint32)
    alpha = rgba[:, :, 3:4]
    rgb = rgba[:, :, :3]
    backdrop = np.asarray(background, dtype=np.uint32).reshape(1, 1, 3)
    foreground = rgb * (255 if premultiplied else alpha)
    blended = (foreground + backdrop * (255-alpha)) // 255
    return Image.fromarray(np.minimum(blended, 255).astype(np.uint8), 'RGB')

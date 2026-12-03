"""VH — read-only RGBA inspection and contact sheets."""
from PIL import Image, ImageDraw
from functools import lru_cache


def alpha_summary(image):
    """Return pixel counts, distinguishing partial alpha from fully clear pixels."""
    alpha = image.convert('RGBA').getchannel('A')
    bins = alpha.histogram()
    return {'width': image.width, 'height': image.height, 'clear': bins[0],
            'partial': sum(bins[1:255]), 'opaque': bins[255]}


def composite(image, background='checker', tile=16):
    """Render a diagnostic background without modifying the source image."""
    if tile < 1:
        raise ValueError('tile must be positive')
    rgba = image.convert('RGBA')
    colors = {'checker': ('#b8b8b8', '#eeeeee'), 'dark': ('#20252c', '#20252c'),
              'light': ('#ffffff', '#ffffff')}
    if background not in colors:
        raise ValueError('unknown background')
    a, b = colors[background]
    base = (_cached_checker(rgba.size, tile, a, b) if a != b and max(rgba.size) <= 1024 and tile <= 128
            else _background(rgba.size, tile, a, b))
    return Image.alpha_composite(base, rgba).convert('RGB')



def _background(size, tile, a, b):
    base = Image.new('RGBA', size, a)
    if a != b:
        draw = ImageDraw.Draw(base)
        for y in range(0, size[1], tile):
            for x in range(0, size[0], tile):
                if (x // tile + y // tile) % 2:
                    draw.rectangle((x, y, min(x+tile, size[0])-1,
                                    min(y+tile, size[1])-1), fill=b)
    return base


@lru_cache(maxsize=4)
def _cached_checker(size, tile, a, b):
    # Cached backgrounds are read-only; compositing creates a new image.
    return _background(size, tile, a, b)


def contact_sheet(images, background='checker', limit=(300, 350), gap=12):
    """Make a side-by-side preview; never upscale input or change source files."""
    if not images or min(limit) < 1 or gap < 0:
        raise ValueError('invalid sheet dimensions or empty input')
    thumbs = []
    for image in images:
        copy = image.convert('RGBA')
        copy.thumbnail(limit, Image.Resampling.LANCZOS)
        thumbs.append(composite(copy, background))
    sheet = Image.new('RGB', (sum(t.width for t in thumbs)+gap*(len(thumbs)-1),
                              max(t.height for t in thumbs)), '#343a44')
    x = 0
    for thumb in thumbs:
        sheet.paste(thumb, (x, (sheet.height-thumb.height)//2))
        x += thumb.width+gap
    return sheet


if __name__ == '__main__':
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', nargs='+')
    parser.add_argument('--output', required=True)
    parser.add_argument('--background', choices=['checker','dark','light'], default='checker')
    args = parser.parse_args()
    from pathlib import Path
    target = Path(args.output)
    if target.exists():
        parser.error('output already exists')
    images = []
    for path in args.images:
        with Image.open(path) as image:
            images.append(image.convert('RGBA'))
    print(json.dumps([alpha_summary(image) for image in images], indent=2))
    contact_sheet(images, args.background).save(target)

"""Independent raster decoding and atlas assembly; no model downloads."""
from pathlib import Path
import math
import numpy as np
from PIL import Image

IMAGE_SUFFIXES = {'.png','.jpg','.jpeg','.webp','.bmp'}

def sample_indices(total, count):
    if total < 1 or count < 1:
        raise ValueError('Frame count must be positive')
    return np.rint(np.linspace(0, total-1, count)).astype(int).tolist()


def decode_frames(source, count, report=lambda i,n: None):
    source = Path(source)
    from vh_engine.imaging.memory_budget import decoded_budget
    result = []
    total=0
    if source.is_dir():
        paths = sorted(p for p in source.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
        indices = sample_indices(len(paths), min(count,len(paths)))
        for i,j in enumerate(indices,1):
            with Image.open(paths[j]) as im:
                total+=im.width*im.height*3
                decoded_budget(total,len(indices))
                result.append(np.array(im.convert('RGB')))
            report(i,len(indices))
    else:
        import cv2
        capture = cv2.VideoCapture(str(source))
        try:
            indices = sample_indices(int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),count)
            width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
            height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
            if width>0 and height>0:
                decoded_budget(width*height*3*count,count)
            last = None
            frame = None
            for i,j in enumerate(indices,1):
                if j != last:
                    if last is None or j != last+1:
                        capture.set(cv2.CAP_PROP_POS_FRAMES,j)
                    ok, decoded = capture.read()
                    if not ok or decoded is None:
                        raise ValueError(f'Cannot decode frame {j} of {source.name}')
                    frame = cv2.cvtColor(decoded,cv2.COLOR_BGR2RGB)
                    last = j
                total+=frame.nbytes
                decoded_budget(total,count)
                result.append(frame.copy())
                report(i,len(indices))
        finally:
            capture.release()
    return result


def grid_layout(count, width, height, limit=16384, columns=None):
    if min(count,width,height,limit) < 1 or (columns is not None and columns < 1):
        raise ValueError('Invalid atlas dimensions')
    maxcols, maxrows = limit//width, limit//height
    if not maxcols or not maxrows or count > maxcols*maxrows:
        raise ValueError(f'{count} frames of {width}x{height} exceed the {limit}px atlas limit')
    low = math.ceil(count/maxrows)
    high = min(count,maxcols)
    if columns is None:
        # Prefer a square pixel footprint, then minimize unused cells.
        columns = min(range(low,high+1),key=lambda c:(max(c*width,math.ceil(count/c)*height),c*math.ceil(count/c)))
    else:
        columns = min(columns,maxcols)
        if columns < low:
            raise ValueError(f'Atlas exceeds the {limit}px limit with {columns} columns')
    return columns, math.ceil(count/columns)


def assemble(frames, premultiplied, columns=None, limit=16384, bleed=None, report=lambda i,n: None):
    if not frames or not isinstance(frames[0],np.ndarray) or frames[0].ndim != 3:
        raise ValueError('No valid frames')
    h,w = frames[0].shape[:2]
    if any(f.shape != (h,w,4) or f.dtype != np.uint8 for f in frames):
        raise ValueError('Atlas frames must have identical RGBA uint8 dimensions')
    n = len(frames)
    cols,rows = grid_layout(n,w,h,limit,columns)
    sheet = Image.new('RGBA',(cols*w,rows*h))
    regions = []
    for i, frame in enumerate(frames):
        if premultiplied:
            pixels = frame.copy()
            pixels[..., :3] = (frame[..., :3].astype(np.uint16)*frame[..., 3:4].astype(np.uint16)//255).astype(np.uint8)
        else:
            pixels = bleed(frame) if bleed is not None else frame
        x,y = (i%cols)*w,(i//cols)*h
        sheet.paste(Image.fromarray(pixels),(x,y))
        regions.append((f'frame_{i}',x,y,w,h))
        frames[i] = None
        report(i+1,n)
    return sheet,cols,rows,regions

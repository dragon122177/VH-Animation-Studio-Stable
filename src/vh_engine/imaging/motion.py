"""VH motion compositor: optional overlay and entrance, using existing dependencies."""
from pathlib import Path
import math
import numpy as np
from PIL import Image

ENTRANCES = ('none', 'fade', 'slide_left', 'slide_right', 'slide_up', 'slide_down',
             'wipe_left', 'wipe_right', 'wipe_up', 'zoom')
BLENDS = ('alpha', 'black', 'white', 'normal')


def validate(options):
    o = dict(options or {})
    if o.get('entrance', 'none') not in ENTRANCES or o.get('blend', 'alpha') not in BLENDS:
        raise ValueError('Unknown entrance or overlay mode')
    for key, default, lo, hi in [('opacity', 1, 0, 1), ('seconds', .6, .05, 5), ('backdrop_opacity', 1, 0, 1), ('backdrop_scale', 1, .05, 1)]:
        v = float(o.get(key, default))
        if not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError('Invalid '+key)
        o[key] = v
    return o


def overlay_rgba(image, mode, opacity):
    a = np.array(image.convert('RGBA'), dtype=np.float32) / 255
    rgb = a[..., :3]
    if mode == 'black':
        key = rgb.max(axis=2)
        rgb[:] = np.divide(rgb, key[..., None], out=np.zeros_like(rgb), where=key[..., None] > 0)
        a[..., 3] *= key
    elif mode == 'white':
        key = 1-rgb.min(axis=2)
        rgb[:] = np.divide(rgb-(1-key[..., None]), key[..., None], out=np.zeros_like(rgb), where=key[..., None]>0)
        a[..., 3] *= key
    elif mode == 'normal':
        a[..., 3] = 1
    a[..., 3] *= opacity
    return Image.fromarray(np.rint(np.clip(a, 0, 1)*255).astype(np.uint8))


def contain(image, size):
    image = image.convert('RGBA')
    factor = min(size[0]/image.width, size[1]/image.height)
    new = (max(1, round(image.width*factor)), max(1, round(image.height*factor)))
    image = image.resize(new, Image.Resampling.LANCZOS)
    layer = Image.new('RGBA', size)
    layer.paste(image, ((size[0]-new[0])//2, (size[1]-new[1])//2))
    return layer


def entrance(image, mode, progress):
    p = max(0., min(1., float(progress)))
    if mode == 'none' or p >= 1:
        return image
    if p == 0:
        return Image.new('RGBA', image.size)
    p = p*p*(3-2*p)  # smoothstep
    w, h = image.size
    result = Image.new('RGBA', image.size)
    if mode == 'fade':
        result = image.copy()
        result.putalpha(image.getchannel('A').point(lambda x: round(x*p)))
    elif mode.startswith('slide_'):
        offsets = {'slide_left':(-round(w*(1-p)),0), 'slide_right':(round(w*(1-p)),0),
                   'slide_up':(0,-round(h*(1-p))), 'slide_down':(0,round(h*(1-p)))}
        result.paste(image, offsets[mode])
    elif mode.startswith('wipe_'):
        bounds = {'wipe_left':(0,0,round(w*p),h), 'wipe_right':(w-round(w*p),0,w,h),
                  'wipe_up':(0,h-round(h*p),w,h)}[mode]
        result.paste(image.crop(bounds),bounds[:2])
    elif mode == 'zoom':
        scale = .65+.35*p
        small = image.resize((max(1,round(w*scale)),max(1,round(h*scale))),Image.Resampling.LANCZOS)
        small.putalpha(small.getchannel('A').point(lambda x: round(x*p)))
        result.paste(small,((w-small.width)//2,(h-small.height)//2))
    return result


class OverlayReader:
    def __init__(self, source):
        self.image = self.cap = None
        self.cache = None
        self.index = None
        if Path(source).suffix.lower() in ('.gif','.png','.webp','.apng'):
            self.image = Image.open(source)
            self.times = []
            for i in range(getattr(self.image, 'n_frames', 1)):
                self.image.seek(i)
                self.times.append((self.times[-1] if self.times else 0)+max(10,self.image.info.get('duration',100)))
        else:
            import cv2
            self.cv2 = cv2
            self.cap = cv2.VideoCapture(str(source))
            self.count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
            self.fps = self.cap.get(cv2.CAP_PROP_FPS)
            if self.count < 1 or not math.isfinite(self.fps) or self.fps <= 0:
                self.close()
                raise ValueError('Cannot read overlay video')

    def read(self, seconds):
        if self.image is not None:
            from bisect import bisect_right
            index = bisect_right(self.times, (seconds*1000)%self.times[-1])
            if index != self.index:
                self.image.seek(index)
                self.cache = self.image.convert('RGBA')
                self.index = index
        else:
            index = int(seconds*self.fps)%self.count
            if index != self.index:
                self.cap.set(self.cv2.CAP_PROP_POS_FRAMES,index)
                ok, frame = self.cap.read()
                if not ok:
                    raise ValueError('Cannot decode overlay frame '+str(index))
                self.cache = Image.fromarray(self.cv2.cvtColor(frame,self.cv2.COLOR_BGR2RGB)).convert('RGBA')
                self.index = index
        return self.cache

    def close(self):
        if self.image is not None:
            self.image.close()
        if self.cap is not None:
            self.cap.release()


def square_backdrop(image, size, scale=1.0, opacity=1.0):
    """Fit a user-supplied background into a centered square, preserving its alpha."""
    side = max(1, round(min(size)*scale))
    layer = contain(image, (side, side))
    if opacity != 1:
        layer.putalpha(layer.getchannel('A').point(lambda v: round(v*opacity)))
    canvas = Image.new('RGBA', size)
    canvas.paste(layer, ((size[0]-side)//2, (size[1]-side)//2))
    return canvas


def apply_motion(frames, duration, options=None):
    """Compose independent background, character entrance and foreground overlay."""
    if not options:
        return frames
    o = validate(options)
    mode = o.get('entrance','none')
    source = o.get('overlay')
    background = o.get('backdrop')
    if not source and not background and mode == 'none':
        return frames
    if not frames or not math.isfinite(duration) or duration <= 0:
        raise ValueError('Invalid sequence')
    reader = back = None
    try:
        reader = OverlayReader(source) if source and o['opacity'] else None
        back = OverlayReader(background) if background and o['backdrop_opacity'] else None
        for i, frame in enumerate(frames):
            time = duration*i/len(frames)
            image = Image.fromarray(frame).convert('RGBA')
            if reader:
                layer = overlay_rgba(reader.read(time),o.get('blend','alpha'),o['opacity'])
                image = Image.alpha_composite(image,contain(layer,image.size))
            if mode != 'none' and len(frames)>1:
                image = entrance(image,mode,time/min(o['seconds'],duration*(len(frames)-1)/len(frames)))
            # Background stays behind the animated foreground, including at entrance t=0.
            if back:
                base = square_backdrop(back.read(time),image.size,o['backdrop_scale'],o['backdrop_opacity'])
                image = Image.alpha_composite(base,image)
            frames[i] = np.array(image)
    finally:
        if reader:
            reader.close()
        if back:
            back.close()
    return frames


def preview_game_zoom(image, progress):
    """Approximate native Spine camera transform in the read-only preview.

    The actual exported skeleton uses its existing native keyframes; never bake
    this zoom into the atlas or apply it twice.
    """
    p = max(0., min(1., float(progress)))
    split = .229375
    if p < split:
        # Cubic curve with the same control points as the emitted skeleton.
        def bezier(t,a,b,c,d):
            u=1-t
            return u*u*u*a+3*u*u*t*b+3*u*t*t*c+t*t*t*d
        lo,hi=0.,1.
        for _ in range(24):
            t=(lo+hi)/2
            if bezier(t,0,.05,.11,split)<p:
                lo=t
            else:
                hi=t
        scale=bezier((lo+hi)/2,.7,.816,.931,.95)
    else:
        scale=.95+.15*(p-split)/(1-split)
    w,h=image.size
    scaled=image.resize((max(1,round(w*scale)),max(1,round(h*scale))),Image.Resampling.LANCZOS)
    drift=(-46.41+(33.75+46.41)*p)/1948*h
    out=Image.new('RGBA',(w,h))
    out.paste(scaled,((w-scaled.width)//2,round((h-scaled.height)/2-drift)))
    return out

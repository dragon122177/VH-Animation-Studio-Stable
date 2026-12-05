"""Configurable native color key with conservative enclosed-region tracking."""
import numpy as np
from vh_engine.errors import VHError
from vh_engine.imaging.protection import validate_polygons, rasterize


def settings(options=None):
    opts = dict(options or {})
    defaults = dict(color=[255,255,255], tolerance=20, enclosed=False, edge=1, seeds=[],
                    despill=0, feather=0, shrink=0)
    if set(opts)-set(defaults)-{'protect_masks'}:
        raise VHError('Unknown background setting')
    defaults.update(opts)
    d=defaults
    if (len(d['color']) != 3 or any(not isinstance(v,int) or not 0<=v<=255 for v in d['color'])
        or not isinstance(d['tolerance'],int) or not 0<=d['tolerance']<=100
        or d['edge'] not in (0,1,2,3) or not isinstance(d['enclosed'],bool)
        or any(type(d[key]) is not int or not 0 <= d[key] <= maximum
               for key, maximum in (('despill',100), ('feather',3), ('shrink',3)))):
        raise VHError('Invalid color key settings')
    for seed in d['seeds']:
        if len(seed)!=3 or seed[0] not in ('remove','protect') or not all(0<=v<=1 for v in seed[1:]):
            raise VHError('Invalid region selection')
    if 'protect_masks' in d:
        d['protect_masks']=validate_polygons(d['protect_masks'])
    return d


def refine(rgba, bg, protected, color, options, cv2):
    """Optional local matte cleanup in source pixels; work in straight RGB."""
    despill, feather, shrink = (options[k] for k in ('despill', 'feather', 'shrink'))
    if not (despill or feather or shrink) or not bg.any():
        return rgba
    alpha = rgba[..., 3]
    # Do not change explicitly protected artwork, even when it touches a hole.
    original_alpha = alpha.copy()
    if shrink:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*shrink+1,)*2)
        alpha[:] = cv2.erode(alpha, kernel)
    if feather:
        blurred = cv2.GaussianBlur(alpha, (2*feather+1,)*2, 0)
        # Feather inward: never resurrect a removed background pixel.
        alpha[:] = np.minimum(alpha, blurred)
    alpha[protected] = original_alpha[protected]
    if despill:
        # Project chroma onto the sampled key's hue, not a fixed RGB channel.
        direction = np.asarray(color, dtype=np.float32)
        direction -= direction.mean()
        norm = np.linalg.norm(direction)
        if norm >= 24:
            direction /= norm
            radius = max(2, options['edge'], feather, shrink) + 2
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
            near = (cv2.dilate(bg.astype(np.uint8), kernel) > 0) & (alpha > 0) & ~protected
            if near.any():
                rgb = rgba[near, :3].astype(np.float32)
                chroma = rgb - rgb.mean(axis=1, keepdims=True)
                projection = chroma @ direction
                strength = np.linalg.norm(chroma, axis=1)
                alignment = projection / np.maximum(strength, 1)
                # Only hues near the key are suppressed; unrelated colors stay intact.
                weight = np.clip((alignment - .65) / .30, 0, 1)
                correction = np.maximum(projection, 0) * weight * (despill / 100)
                rgba[near, :3] = np.rint(np.clip(rgb - correction[:, None] * direction, 0, 255)).astype(np.uint8)
    return rgba


class ColorKey:
    def __init__(self, options=None):
        self.options=settings(options)
        self.previous=None
        self.warnings=0

    def apply(self, rgb):
        import cv2
        d=self.options
        rgb=np.asarray(rgb,dtype=np.uint8)
        color=np.asarray(d['color'],np.int16)
        dist=np.max(np.abs(rgb.astype(np.int16)-color),axis=2)
        candidate=(dist<=d['tolerance']).astype(np.uint8)
        # Preserve the original near-neutral white threshold by default.
        if d['color']==[255,255,255]:
            candidate &= ((rgb.max(2)-rgb.min(2))<=max(18,d['tolerance'])).astype(np.uint8)
        count,labels=cv2.connectedComponents(candidate,connectivity=4)
        border=np.unique(np.concatenate((labels[0],labels[-1],labels[:,0],labels[:,-1])))
        border=border[border!=0]
        lookup=np.zeros(count,dtype=bool)
        lookup[1:]=d['enclosed']
        lookup[border]=True
        protected=rasterize(rgb.shape[:2],d['protect_masks']) if d.get('protect_masks') else np.zeros(rgb.shape[:2],bool)
        next_masks=[]
        h,w=labels.shape
        for i,(action,x,y) in enumerate(d['seeds']):
            label=0
            if self.previous is None:
                label=int(labels[min(h-1,round(y*(h-1))),min(w-1,round(x*(w-1)))])
            else:
                old=self.previous[i]
                if old is not None and old.shape==labels.shape and old.any():
                    overlap=np.bincount(labels[old],minlength=count)
                    overlap[0]=0
                    overlap[border]=0
                    best=int(overlap.argmax())
                    area=int(np.count_nonzero(labels==best)) if best else 0
                    # Reject ambiguous matches, large merges and holes that disappear.
                    if best and overlap[best]>=max(1,0.25*old.sum()) and overlap[best]>=0.25*area:
                        label=best
            if not label or label in border:
                next_masks.append(None)
                self.warnings+=1
                continue
            region=labels==label
            next_masks.append(region)
            if action=='protect':
                protected |= region
            else:
                lookup[label]=True
        self.previous=next_masks
        bg=lookup[labels] & ~protected
        rgba=np.dstack((rgb,np.full(labels.shape,255,np.uint8)))
        rgba[bg,3]=0
        if d['edge'] and bg.any():
            kernel=np.ones((2*d['edge']+1,)*2,np.uint8)
            edge=(cv2.dilate(bg.astype(np.uint8),kernel)>0)&~bg&~protected
            edge &= dist<=min(160,d['tolerance']+55)
            if edge.any():
                a=np.clip(dist[edge].astype(np.float32)/max(1,d['tolerance']+55),0.08,1)
                rgba[edge,:3]=np.clip((rgb[edge].astype(np.float32)-color*(1-a[:,None]))/a[:,None],0,255).astype(np.uint8)
                rgba[edge,3]=np.round(a*255).astype(np.uint8)
        return refine(rgba, bg, protected, color, d, cv2)

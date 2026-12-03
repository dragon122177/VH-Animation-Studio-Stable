"""Validated text serialization for multi-page atlases and flipbook skeletons."""
import hashlib
import json
import math


def atlas_text(page, size, regions):
    width,height = size
    if min(width,height) <= 0 or not page or any(c in page for c in '\r\n:'):
        raise ValueError('Invalid atlas page')
    lines = [page, f'size:{width},{height}', 'filter:Linear,Linear', 'pma:true', 'scale:1']
    names = set()
    for name,x,y,w,h in regions:
        if not name or name in names or any(c in name for c in '\r\n:') or min(x,y)<0 or min(w,h)<=0 or x+w>width or y+h>height:
            raise ValueError(f'Invalid region {name!r}')
        names.add(name)
        lines.extend((name,f'bounds:{x},{y},{w},{h}'))
    return '\n'.join(lines)+'\n'


def skeleton_text(width,height,names,duration,pop=True,*,allow_reuse=False,offset_y=0):
    if type(offset_y) is not int or not -50<=offset_y<=50:
        raise ValueError('Vertical position must be an integer from -50 to 50 percent.')
    names=list(names)
    if not names or any(not isinstance(n,str) or not n for n in names) or (not allow_reuse and len(set(names))!=len(names)):
        raise ValueError('Invalid attachment names')
    if any(not math.isfinite(v) or v<=0 for v in (width,height,duration)):
        raise ValueError('Invalid skeleton dimensions or duration')
    metadata=dict(hash=hashlib.md5(f'flip{len(names)}'.encode()).hexdigest()[:11],spine='4.2.20',x=-width/2,y=-height/2,width=width,height=height,fps=60,images='./images/')
    keys=[dict(time=round(i*duration/max(1,len(names)-1),4),name=name) for i,name in enumerate(names)]
    animation={'slots':{'frame':{'attachment':keys}}}
    if pop:
        curve=[round(.05*duration,4),.816,round(.11*duration,4),.931]*2
        animation['bones']={'root':{'scale':[dict(time=0,x=.7,y=.7,curve=curve),dict(time=round(.229375*duration,4),x=.95,y=.95),dict(time=round(duration,4),x=1.1,y=1.1)]},'Body':{'translate':[dict(time=0,x=0,y=round(-46.41*height/1948,2)),dict(time=round(duration,4),x=0,y=round(33.75*height/1948,2))]}}
    data={'skeleton':metadata,'bones':[{'name':'root'},{'name':'Body','parent':'root'}],'slots':[{'name':'frame','bone':'Body','attachment':names[0]}],'skins':[{'name':'default','attachments':{'frame':{n:dict(width=width,height=height) for n in names}}}],'animations':{'animation':animation}}
    if offset_y:
        data['bones'][1]['y']=round(height*offset_y/100,2)
        data['skeleton']['hash']=hashlib.md5(json.dumps(data,sort_keys=True).encode()).hexdigest()[:11]
    return json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)

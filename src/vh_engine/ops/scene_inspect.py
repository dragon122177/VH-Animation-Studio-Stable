"""Read-only inventory of local cut-in scene resources and possible backdrop objects."""
import hashlib
import json
import re
from pathlib import Path
from vh_engine.errors import VHError

_HINT = re.compile(r'background|backdrop|(?:^|[/_ ])bg(?:$|[/_ ])|square|panel|quad|plate|frame|mask', re.I)


def describe(objects):
    entries = []
    for obj in objects:
        kind = obj.type.name
        if kind not in {'GameObject','Texture2D','Sprite','Material','MonoBehaviour','TextAsset','Mesh','AnimationClip'}:
            continue
        try:
            if kind == 'MonoBehaviour':
                data = obj.read_typetree()
                name = str(data.get('m_Name') or '')
                clips = [str(c.get('m_DisplayName','')) for c in data.get('m_Clips', []) if isinstance(c,dict)]
                row = {'type':kind,'name':name,'clips':clips}
                if not name and not clips:
                    continue
            else:
                data = obj.read()
                name = str(getattr(data,'m_Name',''))
                row = {'type':kind,'name':name}
                if kind == 'Texture2D':
                    row['size'] = [getattr(data,'m_Width',0),getattr(data,'m_Height',0)]
                if kind == 'TextAsset':
                    try:
                        raw = getattr(data,'m_Script','')
                        skeleton = json.loads(raw if isinstance(raw,(str,bytes)) else bytes(raw))
                        if isinstance(skeleton,dict) and 'bones' in skeleton:
                            row['slots'] = [str(s.get('name','')) for s in skeleton.get('slots',[]) if isinstance(s,dict)]
                            row['attachments'] = [str(s.get('attachment','')) for s in skeleton.get('slots',[]) if isinstance(s,dict)]
                    except (ValueError,TypeError,UnicodeError):
                        pass
            row['candidate'] = bool(_HINT.search(' '.join([name,*row.get('clips',[]),*row.get('slots',[]),*row.get('attachments',[])])))
            entries.append(row)
        except Exception as exc:
            entries.append({'type':kind,'error':type(exc).__name__})
    return entries


def original_data(ctx, logical, path, records):
    """Use original journal bytes only when their stored digest matches."""
    relative = ctx.game.rel(path)
    for rec in records:
        if relative not in rec.modified:
            continue
        expected = rec.meta.get('original_hashes',{}).get(logical)
        if not isinstance(expected,str) or len(expected) not in (16,64):
            return path.read_bytes(), 'current; original backup not verified'
        backup = ctx.journal.backup_path(rec,relative)
        if backup.is_file():
            data = backup.read_bytes()
            actual = hashlib.sha256(data).hexdigest() if len(expected)==64 else hashlib.sha1(data).hexdigest()[:16]
            if actual==expected:
                return data, 'verified original backup' if len(expected)==64 else 'original backup matches legacy journal digest'
        return path.read_bytes(),'current; original backup unavailable or mismatched'
    return path.read_bytes(),'current local resource; originality not independently verified'


def inspect_scene(ctx, card):
    import UnityPy
    from vh_engine.core.catalog import Catalog
    from vh_engine.ops import cutin as C
    cat = Catalog(ctx.game)
    roots = [C.prefab(card,q) for q in C.QUALITIES]
    pending = list(roots)
    seen=set()
    items=[]
    records = sorted(ctx.journal.for_card(card),key=lambda r:r.time)
    while pending:
        logical = pending.pop(0)
        if logical in seen:
            continue
        if len(seen)>=500:
            break
        seen.add(logical)
        pending.extend(d for d in (cat.deps(logical) or []) if d not in seen)
        path=ctx.game.find_logical(logical)
        row={'resource':logical,'candidate_name':bool(_HINT.search(logical))}
        if not path:
            row['status']='not downloaded'
            items.append(row)
            continue
        try:
            data,source=original_data(ctx,logical,Path(path),records)
            row['source']=source
            row['objects']=describe(UnityPy.load(data).objects)
        except Exception as exc:
            row['status']=f'{type(exc).__name__}: {exc}'
        items.append(row)
    return {'card':int(card),'mode':'read only','complete':not pending,'resources':items,
            'note':'Names are candidates only. No backdrop is confirmed or copied; shared runtime effects outside this dependency graph may not appear.'}

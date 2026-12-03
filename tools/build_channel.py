"""Generate the stable source manifest. Run with the previous source folder as argument."""
import json,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vh_engine.bootstrap.stable_update import allowed, validate

def digest(path): return hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest()

def build(old):
    prev=old/'updates/studio.json'
    history={r['path']:r for r in json.loads(prev.read_bytes())['files']} if prev.exists() else {}
    rows=[]
    for p in sorted(ROOT.rglob('*')):
        name=p.relative_to(ROOT).as_posix()
        if not p.is_file() or not allowed(name): continue
        # only root docs and explicitly managed source/test trees
        before=old/name; current=digest(p)
        prior=([digest(before)] if before.is_file() else [None])+history.get(name,{}).get('previous',[])
        rows.append({'path':name,'sha256':current,'previous':list(dict.fromkeys(prior+[current]))})
    removed=[name for name in history if not (ROOT/name).is_file()]
    if removed: raise ValueError('Source deletions require a separate guarded installer: '+', '.join(removed))
    m=validate({'schema':1,'product':'VH Animation Studio','files':rows})
    path=ROOT/'updates/studio.json';path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':
    if len(sys.argv)!=2: raise SystemExit('Usage: python tools/build_channel.py PREVIOUS_SOURCE_FOLDER')
    build(Path(sys.argv[1]).resolve())

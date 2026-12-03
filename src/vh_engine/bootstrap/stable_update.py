"""User-selected GitHub source channel; stage verified files for next startup."""
import json
import re
import urllib.request
from pathlib import Path
from . import updater as U

DEFAULT_REPO = 'https://github.com/dragon122177/VH-Animation-Studio-Stable'
CONFIG = '.vh_updates/source.json'
PENDING = '.vh_updates/stable-pending.json'
MANIFEST = 'updates/studio.json'
MAX_FILES = 600
MAX_TOTAL = 32_000_000
DOCS = frozenset({'README.md','ARCHITECTURE.md','DEVELOPMENT.md','CHANGELOG.md','VH-STATUS.md','VH-CONTINUITY.md','VH-PROVENANCE.json','pyproject.toml'})


def repository(value):
    match = re.fullmatch(r'https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/?', value.strip())
    if not match or match[2] in ('.','..'):
        raise ValueError('Enter an HTTPS GitHub repository URL (owner/repository).')
    name = match[2].removesuffix('.git')
    if not name or name in ('.','..'):
        raise ValueError('Invalid repository name')
    return f'https://github.com/{match[1]}/{name}'


def configuration(root):
    p = U.safe_path(root, CONFIG)
    return repository(json.loads(p.read_bytes())['repository']) if p.exists() else DEFAULT_REPO


def configure(root, value):
    value = repository(value)
    if U.safe_path(root, PENDING).exists():
        raise ValueError('Restart VH to finish the staged update before changing repository.')
    U.atomic(U.safe_path(root, CONFIG), U._json({'repository': value}))
    return value


def get_from(repo, name):
    base = 'https://raw.githubusercontent.com/' + repository(repo).split('github.com/',1)[1] + '/main/'
    if not re.fullmatch(r'[A-Za-z0-9_./-]+',name) or '..' in name.split('/'):
        raise ValueError('Invalid remote path')
    req = urllib.request.Request(base + name, headers={'User-Agent':'VH-Studio','Cache-Control':'no-cache'})
    with urllib.request.urlopen(req, timeout=20) as response:
        if response.geturl() != base + name:
            raise ValueError('Unexpected download redirect')
        data = response.read(U.MAX_FILE + 1)
    if len(data) > U.MAX_FILE:
        raise ValueError('Download too large')
    return data


def allowed(name):
    return isinstance(name,str) and (name in DOCS or bool(re.fullmatch(r'(?:src/vh_engine|tests)/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py',name)))


def validate(m):
    if not isinstance(m,dict) or m.get('schema') != 1 or m.get('product') != 'VH Animation Studio':
        raise ValueError('Incompatible studio channel')
    rows = m.get('files')
    if not isinstance(rows,list) or not 1 <= len(rows) <= MAX_FILES:
        raise ValueError('Invalid source inventory')
    seen = set()
    def hash_ok(h): return isinstance(h,str) and re.fullmatch(r'[0-9a-f]{64}',h) is not None
    for row in rows:
        name = row.get('path')
        if not allowed(name) or name.casefold() in seen:
            raise ValueError('Unmanaged or duplicate source: '+str(name))
        seen.add(name.casefold())
        if not hash_ok(row.get('sha256')) or not isinstance(row.get('previous'),list) or not row['previous'] or len(row['previous'])>100 or any(h is not None and not hash_ok(h) for h in row['previous']):
            raise ValueError('Invalid source hash: '+name)
    return m


def local_hash(root, name):
    p = U.safe_path(root,name)
    return U.digest(p.read_bytes().replace(b'\r\n',b'\n')) if p.exists() else None


def plan(root,m):
    changed = []
    for row in validate(m)['files']:
        old = local_hash(root,row['path'])
        if old == row['sha256']: continue
        if old not in row['previous']:
            raise ValueError('Local file differs from supported source: '+row['path'])
        changed.append(row)
    return changed


def check(root, get=None):
    repo = configuration(root)
    fetch = get or (lambda name: get_from(repo,name))
    m = validate(json.loads(fetch(MANIFEST)))
    rows = plan(root,m)
    return {'repository':repo,'manifest':m,'count':len(rows)} if rows else None


def check_payload(root, name, data):
    if name.endswith('.py'):
        compile(data,name,'exec')
    if name == 'pyproject.toml':
        previous = U.safe_path(root,name).read_bytes().replace(b'\r\n',b'\n')
        pattern = rb'(?m)^version = "[^"\r\n]+"$'
        if re.sub(pattern,b'version = "VERSION"',previous) != re.sub(pattern,b'version = "VERSION"',data):
            raise ValueError('Dependency or build configuration changes require a separate installer.')


def stage(root, proposal, get=None):
    repo = configuration(root)
    if proposal['repository'] != repo:
        raise ValueError('Repository changed during update')
    if U.safe_path(root,PENDING).exists():
        raise ValueError('An update is already staged; restart VH.')
    fetch = get or (lambda name: get_from(repo,name))
    m = validate(proposal['manifest'])
    rows = plan(root,m)
    total = 0
    for row in rows:
        data = fetch(row['path']).replace(b'\r\n',b'\n')
        total += len(data)
        if len(data)>U.MAX_FILE or total>MAX_TOTAL or U.digest(data)!=row['sha256']:
            raise ValueError('Source integrity failure: '+row['path'])
        check_payload(root,row['path'],data)
        U.atomic(U.safe_path(root,'.vh_updates/cache/'+row['sha256']),data)
    U.atomic(U.safe_path(root,PENDING),U._json({'repository':repo,'manifest':m}))


def apply_pending(root):
    U.recover(root)
    p = U.safe_path(root,PENDING)
    if not p.exists(): return 0
    proposal = json.loads(p.read_bytes())
    if proposal['repository'] != configuration(root):
        raise ValueError('Staged repository does not match configuration')
    changes = {}
    for row in plan(root,proposal['manifest']):
        data = U.safe_path(root,'.vh_updates/cache/'+row['sha256']).read_bytes()
        if U.digest(data)!=row['sha256']: raise ValueError('Staged source integrity failure')
        check_payload(root,row['path'],data)
        changes[row['path']] = data
    n = U.transaction(root,changes,'studio')
    p.unlink()
    return n

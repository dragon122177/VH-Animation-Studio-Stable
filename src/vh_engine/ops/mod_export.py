"""Read-only collection export of verified, in-place animation replacements."""
import hashlib
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from vh_engine.core.crc import get_crc
from vh_engine.errors import VHError
from vh_engine import progress

log = logging.getLogger('vh_engine')


def candidates(journal):
    """Journal-backed choices, not the catalog of unmodified animations."""
    return sorted((r for r in journal.load() if r.meta.get('native_video')),
                  key=lambda r: (r.card, r.id))


def _name(value):
    name = str(value).strip()
    if not name or len(name) > 100 or name.endswith('.') or any(
            c in '<>:"/\\|?*' or ord(c) < 32 for c in name):
        raise VHError('Use a mod name of 1–100 characters without Windows filename restrictions.')
    if name.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$',
                                      *(f'{p}{i}' for p in ('COM','LPT') for i in '123456789¹²³')}:
        raise VHError('Reserved filename. Choose another mod name.')
    return name


def _registered(ctx):
    from vh_engine.core.gate import CutinGate
    return CutinGate(ctx.game).mrks()


def _plan(ctx, selected, records):
    ids = set(selected)
    if not ids:
        raise VHError('Select at least one animation explicitly.')
    chosen = [r for r in records if r.id in ids]
    if len(chosen) != len(ids) or len({r.card for r in chosen}) != len(chosen):
        raise VHError('Selection changed or contains duplicate animations. Reopen the exporter.')
    live = _registered(ctx)
    root = ctx.game.root.resolve()
    files = {}
    for r in chosen:
        if not r.meta.get('native_video') or r.created or r.catalog or r.cutin_mrks or r.runfx_added or r.runfx_removed:
            raise VHError(f'{r.card}: not an independent native replacement. Only existing native replacements can be distributed as copy-ready ZIPs.')
        if r.card not in live:
            raise VHError(f'{r.card}: registration missing. Synchronize first.')
        if r.meta.get('group') and r.meta['group'] != getattr(ctx.game,'group',None):
            raise VHError(f'{r.card}: installation group changed. Synchronize first.')
        old, new = r.meta.get('original_hashes', {}), r.meta.get('sha', {})
        if not isinstance(old, dict) or not isinstance(new, dict) or not old:
            raise VHError(f'{r.card}: missing original or modified hashes.')
        expected = {}
        for logical, digest in old.items():
            # Limit export to this card's own existing animation resources.
            from vh_engine.ops.cutin import base
            if not isinstance(logical,str) or not logical.startswith(base(r.card)+'/') or '..' in logical.split('/') or '\\' in logical:
                raise VHError(f'{r.card}: unexpected logical resource. Export blocked.')
            h = get_crc(logical)
            rel = f'{h[:2]}/{h}'
            if rel in expected or not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{16}',digest):
                raise VHError(f'{r.card}: ambiguous or invalid resource hashes.')
            expected[rel] = digest
        if set(expected) != set(r.modified) or not set(expected).issubset(new):
            raise VHError(f'{r.card}: incomplete replacement record.')
        for rel, original in sorted(expected.items()):
            if not isinstance(new[rel],str) or not re.fullmatch('[0-9a-f]{16}',new[rel]):
                raise VHError(f'{r.card}: invalid modified hash.')
            p = ctx.game.abs(rel)
            if not p.is_file() or not p.resolve().is_relative_to(root) or p.resolve() != root / rel:
                raise VHError(f'{r.card}: missing or unsafe resource {rel}.')
            if rel in files or any(o.id != r.id and (rel in o.modified or rel in o.created) for o in records):
                raise VHError(f'{r.card}: resource {rel} is shared with another modification.')
            files[rel] = (p, r.card, original, new[rel])
    return chosen, files


DEFAULT_MESSAGE = "Thank you for supporting my work! I hope you enjoy these custom animations."
PIXIV = "https://www.pixiv.net/en/users/102226554"


def _installation_text(name, animations, message=None, include_manifest=True):
    """Build a public, UTF-8 readme without exposing local installation data."""
    if message is not None and (not isinstance(message, str) or len(message) > 10000):
        raise VHError('Use a custom message of at most 10,000 characters.')
    note = message.strip() if message is not None else ''
    note = note or DEFAULT_MESSAGE
    lines = ['VCVH Mods', name, '', 'ANIMATIONS INCLUDED']
    for item in animations:
        label = ' '.join(str(item['name']).split()) or str(item['id'])
        lines.append(f"- {label} (ID: {item['id']})")
    lines.extend(['', note, '', 'Visit my Pixiv:', PIXIV, '',
                  'INSTALL', '1. Close Yu-Gi-Oh! Master Duel.',
                  '2. Find your active LocalData/<profile>/0000 folder and back up the affected files.',
                  '3. Copy the contents of the included 0000 folder into your existing 0000 folder and replace the matching files.',
                  'Do not create a nested 0000/0000 folder. No editor is required.'])
    if include_manifest:
        lines.append('Optional compatibility check: compare the original file hashes in manifest.json before copying.')
    lines.extend(['Use compatible game resources only. Game updates or overlapping mods may cause conflicts.',
                  '', 'UNINSTALL', 'Close the game and restore your original backups if the resources have not changed.',
                  '', 'Created by VCVH.'])
    return '\n'.join(lines) + '\n'


def export_mod(ctx, record_ids, out, name, labels=None, message=None, include_manifest=True):
    """Write one copy-ready ZIP. Never mutate the installation or journal."""
    name = _name(name)
    ctx.guard()
    records = ctx.journal.load()
    chosen, files = _plan(ctx, record_ids, records)
    out = Path(out).resolve()
    if not out.is_dir():
        raise VHError('Choose an existing output directory.')
    if out.is_relative_to(ctx.game.root.resolve()):
        raise VHError('Choose an export directory outside the active asset folder.')
    dst = out / (name + '.zip')
    if dst.exists():
        raise VHError(f'{dst.name} already exists. Choose another name.')
    labels = labels or {}
    manifest = {'format':'vh-direct-mod-1', 'name':name,
                'animations':[{'id':r.card,'name':str(labels.get(r.card,r.card))} for r in chosen],
                'files':[]}
    if type(include_manifest) is not bool:
        raise VHError('Invalid manifest option.')
    instructions = _installation_text(name, manifest['animations'], message, include_manifest)
    if ctx.dry_run:
        for rel,(p,card,old,new) in files.items():
            if hashlib.sha1(p.read_bytes()).hexdigest()[:16] != new:
                raise VHError(f'{card}: {rel} changed. Synchronize first.')
        log.info('[dry-run] verified %d animations / %d files; no ZIP created',len(chosen),len(files))
        return None
    tmp = None
    reserved = False
    try:
        with tempfile.NamedTemporaryFile(dir=out,prefix='.vh-export-',suffix='.tmp',delete=False) as f:
            tmp = Path(f.name)
        with ZipFile(tmp,'w',ZIP_DEFLATED,compresslevel=3) as z:
            for i,(rel,(p,card,old,new)) in enumerate(sorted(files.items()),1):
                progress.tick('Exporting verified bundles',i-1,len(files))
                h1,h2 = hashlib.sha1(),hashlib.sha256()
                member = '0000/'+rel
                with p.open('rb') as src,z.open(member,'w',force_zip64=True) as dstfile:
                    for chunk in iter(lambda:src.read(1024*1024),b''):
                        h1.update(chunk)
                        h2.update(chunk)
                        dstfile.write(chunk)
                if h1.hexdigest()[:16] != new:
                    raise VHError(f'{card}: {rel} changed since installation. Synchronize first.')
                manifest['files'].append({'path':member,'animation_id':card,'original_sha1_16':old,
                                          'modified_sha1_16':new,'sha256':h2.hexdigest()})
            if include_manifest:
                z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            z.writestr('Installation.txt', instructions.encode('utf-8'))
        if ctx.journal.load() != records:
            raise VHError('Installation history changed during export. Retry.')
        ctx.guard()
        # Reserve without overwriting another file created after the initial check.
        fd = os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        reserved = True
        os.close(fd)
        os.replace(tmp,dst)
        reserved = False
        progress.tick('Export complete',len(files),len(files))
        log.info('Exported %d animations / %d files to %s',len(chosen),len(files),dst)
        return dst
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        if reserved:
            dst.unlink(missing_ok=True)

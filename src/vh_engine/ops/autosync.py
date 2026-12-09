"""Private animation library and conservative integrity checks. No game writes on scan."""
import hashlib
import json
import logging
import shutil
from pathlib import Path
from vh_engine.errors import VHError
from vh_engine.core.context import Ctx, atomic_write
from vh_engine.core.journal import Journal

log = logging.getLogger('vh_engine')


def _digest(path, cache=None):
    try:
        st = path.stat()
        key = str(path.resolve())
        stamp = [st.st_size, st.st_mtime_ns, st.st_ctime_ns]
        item = cache.get(key) if cache is not None else None
        if isinstance(item, list) and len(item) == 4 and item[:3] == stamp:
            return item[3]
        h = hashlib.sha1()
        with path.open('rb') as f:
            for chunk in iter(lambda: f.read(1024*1024), b''):
                h.update(chunk)
        val = h.hexdigest()[:16]
        if cache is not None:
            cache[key] = stamp + [val]
        return val
    except FileNotFoundError:
        return None


def state(ctx, rec, cache=None):
    expected = rec.meta.get('sha', {})
    if not rec.modified or not all(rel in expected for rel in rec.modified):
        return 'unverified'
    # Reject malformed paths in imported/edited journals.
    vals = []
    for rel in rec.modified:
        p = ctx.game.abs(rel)
        if not p.resolve().is_relative_to(ctx.game.root.resolve()):
            return 'unverified'
        vals.append(_digest(p, cache) == expected[rel] if p.is_file() else None)
    if all(v is True for v in vals):
        group = rec.meta.get('group')
        return 'installed' if not group or group == getattr(ctx.game, 'group', None) else 'group changed'
    if any(v is None for v in vals):
        return 'missing resources'
    return 'partial conflict' if any(vals) else 'overwritten'


def scan(ctx, fresh=False):
    from vh_engine.core.gate import CutinGate
    from vh_engine.core.catalog import MANIFEST
    folder = ctx.journal.folder
    cachefile = folder / 'vcvh-integrity.json'
    try:
        cache = json.loads(cachefile.read_text('utf-8')) if not fresh else {}
        if not isinstance(cache, dict):
            cache = {}
    except (OSError, ValueError):
        cache = {}
    rows = []
    live = CutinGate(ctx.game).mrks()
    for rec in ctx.journal.load():
        if not rec.meta.get('native_video'):
            continue
        status = state(ctx, rec, cache)
        if rec.card not in live:
            status += ' / registration missing'
        recipe = rec.meta.get('recipe')
        ready = bool(isinstance(recipe, dict) and recipe.get('source') and
                     (folder / recipe['source']).resolve().is_relative_to((folder / 'library').resolve()) and
                     (folder / recipe['source']).is_file())
        rows.append({'card': rec.card, 'status': status, 'source': 'Saved' if ready else 'Link source', 'id': rec.id})
    fingerprint = [_digest(p, cache) if p else None for p in
                   (ctx.game.find_logical(MANIFEST), ctx.game.find_logical(CutinGate.LOGICAL))]
    # Persist only a local cache, not assets or journal. Cache errors never stop a scan.
    if not ctx.dry_run:
        try:
            atomic_write(cachefile, json.dumps(cache).encode())
        except OSError:
            log.warning('Could not save integrity cache')
    return {'rows': rows, 'count': len(live), 'group': getattr(ctx.game, 'group', ''),
            'fingerprint': fingerprint}


def _sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def save_recipe(ctx, card, source, settings):
    src = Path(source)
    if ctx.dry_run or not src.is_file():
        return None
    digest = _sha256(src)
    rel = Path('library') / str(int(card)) / (digest + src.suffix.lower())
    dest = ctx.journal.folder / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists() or _sha256(dest) != digest:
        import tempfile
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            tmp = Path(f.name)
        try:
            shutil.copy2(src, tmp)
            if _sha256(tmp) != digest:
                raise VHError('Source changed while being saved. Retry with a stable file.')
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
    settings = dict(settings)
    motion = settings.get('motion_options')
    if motion:
        motion = dict(motion)
        for key in ('overlay', 'backdrop'):
            if not motion.get(key):
                continue
            asset = save_recipe(ctx, card, motion[key], {})
            if not asset:
                raise VHError('Choose a valid '+key+' media file.')
            motion[key] = asset['source']
            motion[key+'_sha256'] = asset['sha256']
        settings['motion_options'] = motion
    return {'source': rel.as_posix(), 'sha256': digest, 'settings': settings}


def resolve_settings(ctx, recipe):
    settings = dict(recipe['settings'])
    motion = settings.get('motion_options')
    if motion:
        motion = dict(motion)
        for key in ('overlay', 'backdrop'):
            if not motion.get(key):
                continue
            src = ctx.journal.folder / motion[key]
            if not src.resolve().is_relative_to((ctx.journal.folder / 'library').resolve()) or not src.is_file():
                raise VHError('Saved '+key+' missing or invalid.')
            if _sha256(src) != motion.pop(key+'_sha256', None):
                raise VHError('Saved '+key+' changed; link the source again.')
            motion[key] = str(src)
        settings['motion_options'] = motion
    return settings


def link_source(ctx, card, source, settings):
    """Adopt an existing installation without rewriting the animation."""
    rec = _record(ctx, card)
    if ctx.dry_run:
        return None
    recipe = save_recipe(ctx, card, source, settings)
    if not recipe:
        raise VHError('Choose an existing video or GIF file (not a frame folder).')
    rec.meta['recipe'] = recipe
    if state(ctx, rec) == 'installed':
        rec.meta['group'] = getattr(ctx.game, 'group', None)
    ctx.journal.update([rec])
    return rec


def _record(ctx, card):
    from vh_engine.ops import cutin as C
    recs = C._ours(ctx, card)
    if len(recs) != 1 or not recs[0].meta.get('native_video'):
        raise VHError('Select a card with one native replacement.')
    return recs[0]


class _ReplaceJournal(Journal):
    """Expose fresh resources to preflight, atomically supersede only on success."""
    def __init__(self, original, old):
        super().__init__(original.folder)
        self.original, self.old = original, old
    def load(self):
        return [r for r in self.original.load() if r.id != self.old.id]
    def commit(self, rec):
        all_records = self.original.load()
        old = next((r for r in all_records if r.id == self.old.id), None)
        if old != self.old:
            raise VHError('Journal changed during rebuild; old record retained.')
        # Keep old backups on disk for recovery. Do not restore old-version data.
        archive = self.folder / 'superseded' / (old.id + '.json')
        from dataclasses import asdict
        atomic_write(archive, json.dumps(asdict(old), indent=2).encode())
        self.original._save([r for r in all_records if r.id != old.id] + [rec])


def rebuild(ctx, card):
    """Explicit rebuild only when every modified bundle is present and no longer ours."""
    from vh_engine.ops.video import cutin_flip
    ctx.guard()
    rec = _record(ctx, card)
    if state(ctx, rec) != 'overwritten':
        raise VHError('Rebuild requires all previous bundles to be overwritten and present. Mixed/missing assets are blocked.')
    recipe = rec.meta.get('recipe')
    if not recipe:
        raise VHError('Link the original video and settings first.')
    src = ctx.journal.folder / recipe['source']
    if not src.resolve().is_relative_to((ctx.journal.folder / 'library').resolve()) or not src.is_file():
        raise VHError('Saved source is missing or invalid.')
    if _sha256(src) != recipe['sha256']:
        raise VHError('Saved source changed; link it again.')
    # Never use old backups as a template. Native plan validates the current bundles.
    proxy = _ReplaceJournal(ctx.journal, rec)
    sub = Ctx(ctx.game, dry_run=ctx.dry_run, journal=proxy, check_running=ctx.check_running)
    return cutin_flip.apply(sub, card, src, replace_existing=True, save_source=True, **resolve_settings(ctx, recipe))


def unlink_stale(ctx, card):
    """Archive only fully displaced native records; never restore or delete game files."""
    import re
    from dataclasses import asdict
    from vh_engine.studio.services import JsonList
    from vh_engine.ops.tx import needed_files

    def validate(records):
        matches = [r for r in records if r.card == card and r.meta.get('native_video')]
        if len(matches) != 1:
            raise VHError('Select exactly one native replacement.')
        rec = matches[0]
        if rec.created or rec.catalog or rec.cutin_mrks or rec.runfx_added or rec.runfx_removed:
            raise VHError('Registration or shared-resource edits require manual review.')
        paths = set(rec.modified)
        expected = rec.meta.get('sha', {})
        if not paths or not isinstance(expected, dict) or set(expected) != paths:
            raise VHError('Complete resource checksums required.')
        if any(not isinstance(expected[p], str) or not re.fullmatch(r'[0-9a-f]{16}', expected[p]) for p in paths):
            raise VHError('Invalid resource checksums.')
        if any(paths & (needed_files(other) | set(other.meta.get('sha', {})))
               for other in records if other.id != rec.id):
            raise VHError('Another history record shares these resources.')
        if ctx.game._active_root(fresh=True) != ctx.game.root:
            raise VHError('Active resource group changed; Verify now and retry.')
        for rel in paths:
            p = ctx.game.abs(rel)
            if not p.resolve().is_relative_to(ctx.game.root.resolve()) or p.is_symlink():
                raise VHError('Unsafe resource path.')
            if p.exists() and not p.is_file():
                raise VHError('Unrecognized resource type.')
            if _digest(p) == expected[rel]:
                raise VHError('At least one installed mod resource still matches. Unlink blocked.')
        return rec

    ctx.guard()
    if ctx.dry_run:
        rec = validate(ctx.journal.load())
        log.info('[dry-run] would archive native record %s for P%s', rec.id, card)
        return None
    # Match the writer lock used by transactions, then serialize journal persistence.
    with JsonList(ctx.journal.folder / 'vh-operation').exclusive():
        ctx.guard()
        with ctx.journal._store.exclusive():
            records = ctx.journal.load()
            rec = validate(records)
            archive = ctx.journal.folder / 'unlinked' / (rec.id + '.json')
            payload = {'record': asdict(rec), 'reason': 'all tracked resources absent or different'}
            if archive.exists():
                if json.loads(archive.read_text('utf-8')) != payload:
                    raise VHError('Archive conflict; active record retained.')
            else:
                atomic_write(archive, json.dumps(payload, indent=2).encode('utf-8'))
            # If persistence fails, the active record and complete archive both remain.
            validate(records)
            ctx.journal._save(r for r in records if r.id != rec.id)
            log.info('Unlinked P%s; record, source and backups retained: %s', card, archive)
            return str(archive)

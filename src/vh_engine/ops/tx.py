"""VH history reconciliation and atomic restoration for existing journal records."""
from copy import deepcopy
import hashlib
from vh_engine.core.crc import get_crc, resolve_illust
from vh_engine.core.catalog import Catalog
from vh_engine.core.gate import CutinGate, RunFxGate, runfx_sig
from vh_engine.errors import VHError
from vh_engine.history.transactions import Transaction as Tx, execute, fingerprint, observe_table


def _rel(logical):
    key = get_crc(logical)
    return f'{key[:2]}/{key}'


def sha_of(data):
    # The truncated digest is the existing journal's wire format, not a signature.
    return hashlib.sha1(data).hexdigest()[:16]


def family(op):
    kind, _, detail = op.partition('.')
    # Older journal records use pack.cutin and pack.runfx. These are persisted IDs.
    return detail if kind == 'pack' else kind


def last_sha(records):
    return {path: digest for record in sorted(records, key=lambda r: r.time)
            for path, digest in record.meta.get('sha', {}).items()}


def replaced_by_game(ctx, rel, shas):
    path = ctx.game.abs(rel)
    return rel in shas and path.is_file() and sha_of(path.read_bytes()) != shas[rel]


def effect_logicals(rec):
    return {resolve_illust(row['effectPath']) for row in rec.runfx_added if row.get('effectPath')}


def needed_files(rec, cat=None):
    names = set(effect_logicals(rec))
    for name, change in rec.catalog.items():
        names.add(name)
        names.update(change.get('new') or [])
    if cat is not None:
        for name in effect_logicals(rec):
            names.update(cat.deps(name) or [])
    return set(rec.created) | set(rec.modified) | {_rel(name) for name in names}


class Plan:
    def __init__(self, ctx):
        self.ctx = ctx
        self.observed = {}
        self.actions = []
        self.targets = {ctx.journal.file}
        self.history = deepcopy(ctx.journal.load())
        self.watch(ctx.journal.file)

    def watch(self, path):
        if path not in self.observed:
            self.observed[path] = fingerprint(path)
        return path

    def table(self, factory):
        table = factory(self.ctx.game)
        expected = observe_table(table)
        if table.path in self.observed and self.observed[table.path] != expected:
            raise VHError('Conflicting table snapshots; reload and retry.')
        self.observed[table.path] = expected
        return table

    def save(self, table):
        self.targets.add(table.path)
        self.actions.append(lambda: table.save(self.ctx))

    def write(self, path, data):
        self.watch(path)
        self.targets.add(path)
        self.actions.append(lambda: self.ctx.write(path, data))

    def delete(self, path):
        self.watch(path)
        self.targets.add(path)
        self.actions.append(lambda: self.ctx.delete(path))

    def commit(self, records):
        def validate():
            if self.ctx.journal.load() != self.history:
                raise VHError('History changed during planning; retry.')
            for path, expected in self.observed.items():
                if fingerprint(path) != expected:
                    raise VHError(f'Resource changed during planning: {path}')
        def persist():
            if not self.ctx.dry_run:
                self.ctx.journal._save(records)
        execute(self.ctx, [*self.actions, persist], list(self.targets), validate=validate)


def undo(ctx, records, keep_records=()):
    from vh_engine.history.native_restore import supports, restore
    selected = list(records)
    if not selected:
        return
    if supports(selected):
        return restore(ctx, selected)
    ctx.guard()
    plan = Plan(ctx)
    ids = {r.id for r in selected}
    if len(ids) != len(selected) or any(r not in plan.history for r in selected):
        raise VHError('Invalid or stale restoration selection')
    kept = [deepcopy(r) for r in plan.history if r.id not in ids]
    hashes = last_sha(plan.history)
    created = {p for r in selected for p in r.created}
    modified = {p for r in selected for p in r.modified}
    cat = plan.table(Catalog) if any(r.catalog for r in selected) or (created and any(r.catalog or r.runfx_added for r in kept)) else None
    heirs = {}
    for r in kept:
        for path in needed_files(r, cat) & created:
            heirs.setdefault(path, r)
    # Never restore a file over a later, unselected modification.
    if any(modified.intersection(r.modified) for r in kept if r.time >= min(x.time for x in selected)):
        raise VHError('A later operation shares these files; restore it first.')
    for rel in created | modified:
        plan.watch(ctx.game.abs(rel))
    external = {p for p in created | modified if replaced_by_game(ctx, p, hashes)}
    unknown = {p for p in created | modified if p not in hashes and ctx.game.abs(p).exists()}
    if unknown:
        raise VHError('History lacks checksums for existing resources; manual recovery required.')
    if any(r.meta.get('native_video') for r in selected) and external:
        raise VHError('Native resource changed; restoration blocked.')
    cut = plan.table(CutinGate) if any(r.cutin_mrks for r in selected) else None
    fx = plan.table(RunFxGate) if any(r.runfx_added or r.runfx_removed for r in selected) else None
    preserved_cards = {m for r in kept for m in r.cutin_mrks}
    preserved_effects = {runfx_sig(e) for r in kept for e in r.runfx_added}
    deletions = created - set(heirs) - external
    restored = {}
    for r in sorted(selected, key=lambda r: r.time, reverse=True):
        takeover = bool(set(r.created) & external)
        if cut and not takeover:
            for card in set(r.cutin_mrks) - preserved_cards:
                cut.remove(card)
        if fx and not takeover:
            fx.remove_matching([e for e in r.runfx_added if runfx_sig(e) not in preserved_effects])
            present = {runfx_sig(e) for e in fx.entries}
            fx.append([e for e in r.runfx_removed if runfx_sig(e) not in present])
        for name, change in r.catalog.items():
            rel = _rel(name)
            if rel in external:
                continue
            if rel in heirs:
                heirs[rel].catalog.setdefault(name, deepcopy(change))
            elif change.get('prev') is None:
                cat.remove(name)
            else:
                cat.set(name, change['prev'])
        for rel in r.modified:
            if rel in deletions or rel in external or rel in heirs:
                continue
            backup = ctx.journal.backup_path(r, rel)
            if not backup.is_file():
                raise VHError(f'Missing backup: {rel}; nothing restored.')
            data = backup.read_bytes()
            for logical, digest in r.meta.get('original_hashes', {}).items():
                if _rel(logical) == rel and sha_of(data) != digest:
                    raise VHError(f'Backup integrity mismatch: {rel}')
            restored[rel] = data
    for rel, heir in heirs.items():
        if rel not in external:
            if rel not in heir.created:
                heir.created.append(rel)
            if rel in hashes:
                heir.meta.setdefault('sha', {})[rel] = hashes[rel]
    # Registrations first on removal; all changes and journal share one rollback.
    for table in (fx, cut, cat):
        if table is not None:
            plan.save(table)
    for rel, data in restored.items():
        plan.write(ctx.game.abs(rel), data)
    for rel in sorted(deletions):
        plan.delete(ctx.game.abs(rel))
    plan.commit(kept)
    # Retain backups, even after a successful removal, for manual recovery.


def undo_ids(ctx, ids):
    records = ctx.journal.load()
    ids = set(ids)
    selected = [r for r in records if r.id in ids]
    if len(selected) != len(ids):
        raise VHError('Unknown operation identifier')
    extra = [r for r in records if any(r.card and r.card == s.card and family(r.op) == family(s.op) and r.time >= s.time for s in selected)]
    chosen = {r.id for r in selected + extra}
    result = [r for r in records if r.id in chosen]
    undo(ctx, result, [r for r in records if r.id not in chosen])
    return result


def resync(ctx):
    """Restore registration only for intact resources; never guess at updated bundles."""
    ctx.guard()
    plan = Plan(ctx)
    records = deepcopy(plan.history)
    report = dict(cutin=[], runfx=[], catalog=0, moved=[], lost_files=[], broken={}, game_took_over=[], sound_reset=[])
    if not records:
        return report
    hashes = last_sha(records)
    changed = set()
    for r in records:
        paths = set(r.created) | set(r.modified)
        for rel in paths:
            plan.watch(ctx.game.abs(rel))
        if any(replaced_by_game(ctx, rel, hashes) for rel in paths):
            changed.add((r.card, family(r.op)))
            if r.op == 'sound.inject' and r.meta.get('label'):
                report['sound_reset'].append(r.meta['label'])
    report['game_took_over'] = sorted({card for card, kind in changed if kind != 'sound'})
    cat = plan.table(Catalog) if any(r.catalog for r in records) else None
    cut = plan.table(CutinGate) if any(r.cutin_mrks or r.meta.get('gate') for r in records) else None
    fx = plan.table(RunFxGate) if any(r.runfx_added or r.runfx_removed for r in records) else None
    dirty = set()
    for r in sorted(records, key=lambda x:x.time):
        if (r.card, family(r.op)) in changed:
            continue
        missing = []
        staged = {}
        if r.op == "cutin.borrow" and r.meta.get("donor"):
            from vh_engine.ops.cutin import prefab
            for name, change in r.catalog.items():
                donor_deps = cat.deps(prefab(r.meta["donor"], name.split("/")[-2]))
                if donor_deps != change.get("new"):
                    missing.append(name + " (donor changed; rebuild required)")
        if r.op == "runfx.video" and r.catalog:
            from vh_engine.ops.video.runfx_flip import CHASSIS
            if any((cat.deps(CHASSIS) or []) != (v.get("new") or []) for v in r.catalog.values()):
                missing.append(CHASSIS + " (template changed; rebuild required)")
        for rel in needed_files(r, cat):
            path = ctx.game.abs(rel)
            plan.watch(path)
            if path.is_file():
                if rel in set(r.created) | set(r.modified) and rel not in hashes:
                    missing.append(rel)
                continue
            expected = hashes.get(rel)
            if rel in r.created and expected and getattr(ctx.game, 'localdata', None):
                for candidate in sorted(ctx.game.localdata.glob('*/0000/' + rel)):
                    if candidate.is_file():
                        data = candidate.read_bytes()
                        if sha_of(data) == expected:
                            staged[rel] = data
                            break
            if rel not in staged:
                missing.append(rel)
        if missing:
            report['broken'][r.card] = sorted(set(missing))
            report['lost_files'].extend(missing)
            continue
        for rel, data in staged.items():
            plan.write(ctx.game.abs(rel), data)
            report['moved'].append(rel)
        for name, change in r.catalog.items():
            wanted = change.get('new') or []
            if cat.deps(name) != wanted:
                cat.set(name, wanted)
                dirty.add('cat')
                report['catalog'] += 1
        if cut:
            for card in set(r.cutin_mrks) | set(r.meta.get('gate', [])):
                if cut.add(card):
                    dirty.add('cut')
                    report['cutin'].append(card)
        if fx and (r.runfx_added or r.runfx_removed):
            removed = fx.remove_matching(r.runfx_removed)
            live = {runfx_sig(e) for e in fx.entries}
            add = [e for e in r.runfx_added if runfx_sig(e) not in live]
            if add:
                fx.append(add)
            if removed or add:
                dirty.add('fx')
                report['runfx'].append(r.card)
    for key, table in [('cat',cat),('cut',cut),('fx',fx)]:
        if key in dirty:
            plan.save(table)
    if plan.actions:
        plan.commit(records)
    for key in ('cutin','runfx','moved','lost_files','sound_reset'):
        report[key] = sorted(set(report[key]))
    return report

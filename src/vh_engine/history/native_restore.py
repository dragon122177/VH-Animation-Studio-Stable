"""Restore native replacements without editing game registration or catalog tables."""
from pathlib import Path
from dataclasses import asdict
from vh_engine.errors import VHError
from vh_engine.progress import step
from vh_engine.history.transactions import execute, fingerprint


def supports(records):
    return bool(records) and all(
        r.meta.get('native_video') and r.modified and not (
            r.created or r.catalog or r.cutin_mrks or r.runfx_added or r.runfx_removed
        ) for r in records
    )


def restore(ctx, records):
    from vh_engine.ops.tx import sha_of
    from vh_engine.ops.autosync import state
    records = list(records)
    ids = {r.id for r in records}
    if len(ids) != len(records) or not supports(records):
        raise VHError('Unsupported native restoration plan')
    ctx.guard()
    originals, observed = {}, {}
    for record in records:
        status = state(ctx, record)
        if status != 'installed':
            raise VHError(f'P{record.card}: {status}; restoration blocked to protect current resources. Check Synchronization.')
        logical_hashes = record.meta.get('original_hashes', {})
        from vh_engine.core.crc import get_crc
        expected = {f'{h[:2]}/{h}': value for logical,value in logical_hashes.items() for h in [get_crc(logical)]}
        if set(expected) != set(record.modified):
            raise VHError(f'P{record.card}: incomplete original checksums; restoration blocked.')
        for rel in record.modified:
            path = ctx.game.abs(rel)
            if path in originals:
                raise VHError('Overlapping native replacements; restore separately after checking history.')
            backup = ctx.journal.backup_path(record, rel)
            if not backup.is_file():
                raise VHError(f'P{record.card}: backup missing; restoration blocked.')
            original = backup.read_bytes()
            if sha_of(original) != expected[rel]:
                raise VHError(f'P{record.card}: backup integrity mismatch; restoration blocked.')
            if sha_of(path.read_bytes()) != record.meta['sha'][rel]:
                raise VHError(f'P{record.card}: resource changed; restoration blocked.')
            originals[path] = original
            observed[path] = fingerprint(path)

    def validate():
        for path, expected in observed.items():
            if fingerprint(path) != expected:
                raise VHError('Native resource changed during restoration; no files written.')
        current = {r.id: r for r in ctx.journal.load()}
        if any(current.get(r.id) != r for r in records):
            raise VHError('History changed during restoration; retry.')
        selected = {rel for r in records for rel in r.modified}
        for r in current.values():
            if r.id not in ids and selected.intersection([*r.modified, *r.created]):
                raise VHError('Another history record uses these resources; restoration blocked.')

    def write():
        for path, data in originals.items():
            ctx.write(path, data)

    def remove_history():
        if not ctx.dry_run:
            with ctx.journal._store.exclusive():
                current = ctx.journal.load()
                if any(next((x for x in current if x.id == r.id),None) != r for r in records):
                    raise VHError('History changed during restoration; retry.')
                ctx.journal._save(r for r in current if r.id not in ids)
        # Keep original backup directories for manual recovery and source library continuity.

    step('Restoring %d native resource(s)', len(originals))
    execute(ctx, [write, remove_history], [*originals, ctx.journal.file], validate=validate)

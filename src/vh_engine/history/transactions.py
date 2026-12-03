"""VH staged write coordinator. Existing journal schema stays compatible.

All game operations are staged as callbacks; snapshots precede writes. A separate
cross-process lock serializes cooperating commits, and exceptions restore all targets.
"""
from pathlib import Path
import hashlib
from vh_engine.errors import VHError
from vh_engine.studio.services import JsonList, replace_copy
from vh_engine.history.maintenance import write_rollback


def execute(ctx, steps, targets, before=None, validate=None):
    """Execute a dependency-ordered plan; never snapshot or write in dry run."""
    ctx.guard()
    if ctx.dry_run:
        if validate is not None:
            validate()
        for action in steps:
            action()
        return
    lock = JsonList(Path(ctx.journal.folder) / 'vh-operation')
    with lock.exclusive():
        ctx.guard()
        if validate is not None:
            validate()
        # Real installations use durable recovery; keep legacy test/adapters compatible.
        from vh_engine.history.crash_recovery import protected
        rollback=protected(ctx,targets) if hasattr(ctx.game,"root") else write_rollback(targets,ctx.journal.folder)
        with rollback:
            if before is not None:
                before()
            for action in steps:
                action()


def commit_plan(tx, digest, progress):
    """Assemble ordered game/history writes without depending on operation type."""
    ctx, rec = tx.ctx, tx.rec
    # Last staged value wins. Only one disk write per resource.
    pending = dict(tx._writes)
    if tx.record:
        hashes = rec.meta.setdefault('sha', {})
        hashes.update((tx.game.rel(p), digest(data)) for p, data in pending.items())
    targets = list(pending)
    tables = [g for g in (tx._catalog, tx._runfx, tx._cutin) if g is not None]
    targets.extend(g.path for g in tables)
    if tx.record:
        targets.append(ctx.journal.file)

    def write_files():
        for i, (p, data) in enumerate(pending.items(), 1):
            progress('Writing game files', i, len(pending))
            ctx.write(p, data)

    def preserve_tables():
        if not tx.record:
            return
        for table in tables:
            dest = ctx.journal.backups / rec.id / 'safety' / table.path.name
            replace_copy(table.path, dest)

    def write_catalog():
        if tx._catalog is not None:
            tx._catalog.save(ctx)

    def write_gates():
        for table in (tx._runfx, tx._cutin):
            if table is not None:
                table.save(ctx)

    def write_history():
        if tx.record and not ctx.dry_run:
            ctx.journal.commit(rec)

    steps = [write_gates, write_catalog, write_files] if tx.reverse else [write_files, write_catalog, write_history, write_gates]
    execute(ctx, steps, targets, preserve_tables, getattr(tx, "validate_sources", None))
    return rec


def fingerprint(path):
    path = Path(path)
    if path.is_symlink():
        raise VHError(f'Symbolic link is not a valid write target: {path}')
    if not path.exists():
        return None
    if not path.is_file():
        raise VHError(f'Not a regular file: {path}')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_table_snapshot(path):
    """Read a regular resource and bind its decoded representation to those exact bytes."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise VHError(f'Invalid table resource: {path}')
    raw = path.read_bytes()
    expected = hashlib.sha256(raw).hexdigest()
    verify_table_snapshot(path, expected)
    return raw, expected


def verify_table_snapshot(path, expected):
    if fingerprint(path) != expected:
        raise VHError(f'Table changed since it was read: {Path(path).name}. Reload and retry.')


def persist_table_snapshot(ctx, path, expected, payload):
    """Write only the observed resource version and return the verified digest."""
    verify_table_snapshot(path, expected)
    ctx.write(path, payload)
    if getattr(ctx, 'dry_run', False):
        return expected
    written = hashlib.sha256(payload).hexdigest()
    verify_table_snapshot(path, written)
    return written


def observe_table(table):
    """Use the digest of the original read when available; support legacy adapters."""
    expected = getattr(table, 'source_digest', None)
    if expected is None:
        return fingerprint(table.path)
    verify_table_snapshot(table.path, expected)
    return expected


class Transaction:
    """Stage mutations while maintaining the existing persisted record format."""
    def __init__(self, ctx, op, card, record=True, reverse=False):
        from vh_engine.core.journal import Record
        self.ctx = ctx
        self.game = ctx.game
        self.record = record
        self.reverse = reverse
        self.rec = Record(op, int(card))
        self._writes = []
        self._sources = {}
        self._catalog = self._runfx = self._cutin = None
        self._committed = False

    def _observe(self, path):
        path = Path(path)
        if path not in self._sources:
            self._sources[path] = fingerprint(path)

    def validate_sources(self):
        for path, expected in self._sources.items():
            if fingerprint(path) != expected:
                raise VHError(f'Resource changed while preparing operation: {path.name}. Retry after synchronization.')

    def _load_table(self, attr, factory):
        value = getattr(self, attr)
        if value is None:
            value = factory(self.game)
            path = Path(value.path)
            expected = observe_table(value)
            if path in self._sources and self._sources[path] != expected:
                raise VHError(f'Conflicting snapshots for {path.name}. Reload and retry.')
            self._sources[path] = expected
            setattr(self, attr, value)
        return value

    @property
    def catalog(self):
        from vh_engine.core.catalog import Catalog
        return self._load_table('_catalog', Catalog)

    @property
    def cutin_gate(self):
        from vh_engine.core.gate import CutinGate
        return self._load_table('_cutin', CutinGate)

    @property
    def runfx_gate(self):
        from vh_engine.core.gate import RunFxGate
        return self._load_table('_runfx', RunFxGate)

    def _stage(self, path, data, allow_new):
        path = Path(path)
        rel = self.game.rel(path)
        self._observe(path)
        if not isinstance(data, (bytes, bytearray, memoryview)) or not data:
            raise VHError('Cannot stage empty or invalid game resource data')
        if rel not in self.rec.created and rel not in self.rec.modified:
            if self._sources[path] is None:
                if not allow_new:
                    raise VHError(f'Missing original resource: {rel}')
                self.rec.created.append(rel)
            else:
                self.ctx.journal.backup(self.rec, path, rel, self.ctx.dry_run)
        self._writes.append((path, bytes(data)))

    def put_file(self, h, data):
        self._stage(self.game.path_for(h), data, True)

    def put_existing(self, path, data):
        self._stage(path, data, False)

    def set_catalog(self, name, deps):
        deps = list(deps)
        prior = self.catalog.set(name, deps)
        self.rec.catalog.setdefault(name, {'prev': prior})['new'] = deps

    def add_cutin(self, mrk):
        if self.cutin_gate.add(int(mrk)):
            self.rec.cutin_mrks.append(int(mrk))

    def add_runfx(self, entries):
        entries = list(entries)
        self.runfx_gate.append(entries)
        self.rec.runfx_added.extend(entries)

    def drop_runfx_card(self, mrk):
        self.rec.runfx_removed.extend(self.runfx_gate.remove_card(mrk))

    def commit(self):
        from vh_engine.ops.tx import sha_of
        from vh_engine.progress import tick
        if self._committed:
            raise VHError('Transaction already committed')
        result = commit_plan(self, sha_of, tick)
        self._committed = True
        return result

"""Plan and commit a framing change as one resource/history transaction."""
from copy import deepcopy
import math
from vh_engine.errors import VHError
from vh_engine.history.transactions import execute, fingerprint


def resize(ctx, record, path, size, loader):
    from vh_engine.ops.tx import sha_of
    size = float(size)
    if not math.isfinite(size) or size <= 0:
        raise VHError('Effect framing must be positive and finite')
    ctx.guard()
    history = ctx.journal.load()
    if record not in history:
        raise VHError('Effect record changed; reopen the editor')
    rel = ctx.game.rel(path)
    expected = fingerprint(path)
    data = path.read_bytes()
    if record.meta.get('sha', {}).get(rel) != sha_of(data):
        raise VHError('Effect resource changed; synchronize before editing')
    cols, rows = record.meta['grid']
    env = loader(data)
    actors = set()
    renderers = []
    for obj in env.objects:
        kind = obj.type.name
        if kind not in ('ParticleSystem', 'ParticleSystemRenderer'):
            continue
        tree = obj.read_typetree()
        pointer = tree.get('m_GameObject', {})
        if pointer.get('m_FileID', 0) != 0:
            continue
        actor = pointer.get('m_PathID')
        if actor is None:
            continue
        if kind == 'ParticleSystem':
            uv = tree.get('UVModule', {})
            if uv.get('enabled') and (uv.get('tilesX'), uv.get('tilesY')) == (cols, rows):
                actors.add(actor)
        else:
            renderers.append((actor, obj, tree))
    choices = [(obj, tree) for actor, obj, tree in renderers if actor in actors]
    if len(actors) != 1 or len(choices) != 1:
        raise VHError('Cannot uniquely identify the video effect renderer')
    obj, tree = choices[0]
    tree['m_MaxParticleSize'] = size
    obj.save_typetree(tree)
    payload = env.file.save(packer='lz4')
    if not payload:
        raise VHError('Empty effect bundle')
    updated = deepcopy(record)
    updated.meta['max_size'] = size
    updated.meta['sha'][rel] = sha_of(payload)
    def validate():
        if fingerprint(path) != expected or ctx.journal.load() != history:
            raise VHError('Effect or history changed during preparation')
    def persist():
        if not ctx.dry_run:
            ctx.journal.update([updated])
    execute(ctx, [lambda: ctx.write(path, payload), persist], [path, ctx.journal.file], validate=validate)
    return updated

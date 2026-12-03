"""Spine installation planning and in-place rebuild with preserved history."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from vh_engine.errors import VHError, AssetMissing


@dataclass
class Installation:
    outputs: dict
    dependencies: dict


def prepare(game, catalog, donor, target, source, watch, *, cutin, rename, rename_path,
            encode, material, crc, progress):
    if int(donor) == int(target):
        raise VHError('Spine source template and target must differ')
    inputs = {}
    logicals = cutin.own_paths(catalog, donor)
    if not logicals:
        raise AssetMissing('Spine template has no downloaded resources')
    for logical in logicals:
        path = game.find_logical(logical)
        if not path:
            raise AssetMissing('Missing Spine template resource: ' + logical)
        watch(path)
        inputs[logical] = path.read_bytes()
    templates = {}
    for logical, data in inputs.items():
        if logical.endswith(f'/P{donor}_P{donor}'):
            templates[logical.rsplit('/', 2)[0]] = material(data)
    outputs = {}
    for i, (logical, data) in enumerate(inputs.items(), 1):
        progress('Preparing Spine assets', i, len(inputs))
        new_name = rename_path(logical, donor, target)
        key = crc(new_name)
        if new_name == logical or key in outputs:
            raise VHError('Spine output has ambiguous resource identity')
        payload = encode(rename(data, donor, target, key, deep=True), target, source,
                         templates.get(logical.rsplit('/', 2)[0]))
        if not isinstance(payload, bytes) or not payload:
            raise VHError('Spine encoder produced no resource: '+new_name)
        outputs[key] = payload
    dependencies = {}
    for quality in cutin.QUALITIES:
        root = cutin.prefab(donor, quality)
        if root not in inputs:
            raise AssetMissing('Spine template quality missing: ' + root)
        deps = [rename_path(dep, donor, target) for dep in catalog.deps(root) or []]
        # A dependency must either be generated in this plan or already available locally.
        for dep in deps:
            if crc(dep) not in outputs and not game.find_logical(dep):
                raise AssetMissing('Missing Spine dependency: '+dep)
        dependencies[cutin.prefab(target, quality)] = deps
    return Installation(outputs, dependencies)


def install(tx, plan, target, donor, filename):
    for key, payload in plan.outputs.items():
        tx.put_file(key, payload)
    for name, deps in plan.dependencies.items():
        tx.set_catalog(name, deps)
    tx.add_cutin(target)
    tx.rec.meta.update(donor=donor, source=Path(filename).name)
    if target not in tx.rec.cutin_mrks:
        tx.rec.meta['gate'] = [int(target)]
    return tx.commit()


def rebuild(ctx, plan, installation, record, catalog, filename, digest):
    """Replace only a matching previous operation, never discard the original backups."""
    from vh_engine.ops.tx import last_sha
    selected = [r for r in plan.history if r.id == record.id]
    if selected != [record]:
        raise VHError('Spine history changed; retry')
    paths = {ctx.game.rel(ctx.game.path_for(key)): (ctx.game.path_for(key), data)
             for key, data in installation.outputs.items()}
    expected = set(record.created) | set(record.modified)
    if set(paths) != expected or set(installation.dependencies) != set(record.catalog):
        raise VHError('Spine layout changed; keep the current installation and restore it explicitly before rebuilding')
    for name, deps in installation.dependencies.items():
        if catalog.deps(name) != deps or record.catalog[name].get('new') != deps:
            raise VHError('Spine catalog changed; current installation retained')
    if any((set(r.created) | set(r.modified)) & expected for r in plan.history
           if r.id != record.id and r.time >= record.time):
        raise VHError('A later operation shares these resources; current installation retained')
    latest = last_sha(plan.history)
    for rel, (path, data) in paths.items():
        plan.watch(path)
        if not path.is_file() or latest.get(rel) != digest(path.read_bytes()):
            raise VHError('Spine resource changed outside VH: '+rel)
        plan.write(path, data)
    replacement = deepcopy(record)
    replacement.meta['source'] = Path(filename).name
    replacement.meta['sha'] = {**replacement.meta.get('sha', {}), **{rel: digest(data) for rel, (_, data) in paths.items()}}
    plan.commit([replacement if r.id == record.id else r for r in plan.history])
    return replacement

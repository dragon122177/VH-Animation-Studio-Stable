"""VH cut-in resource planning and local registration operations."""
import logging
import re
from pathlib import Path
import UnityPy
from PIL import Image
from vh_engine.core.bundle import replace_texture, retag, retag_str, textures
from vh_engine.core.crc import get_crc
from vh_engine.errors import AssetMissing, VHError, NotOurs
from vh_engine.ops.tx import Tx, undo
from vh_engine.history.transactions import fingerprint

log = logging.getLogger('vh_engine')
SD, HD = 'SD', 'HighEnd_HD'
QUALITIES = (SD, HD)
DEFAULT_DONOR = 11016
OPS = ('cutin.borrow','cutin.clone','cutin.video','cutin.reskin','cutin.spine','pack.cutin')


def base(mrk):
    return 'Duel/Timeline/Duel/MonsterCutIn/tcg/P' + str(int(mrk))


def prefab(mrk,q):
    return '/'.join((base(mrk),q,'P'+str(int(mrk))))


def closure(cat,mrk):
    result=set()
    for quality in QUALITIES:
        root=prefab(mrk,quality)
        if root in cat:
            result.update([root,*(cat.deps(root) or [])])
    return result


def own_paths(cat,mrk):
    marker=re.compile(r'/P'+str(int(mrk))+r'(?![0-9])')
    return sorted(n for n in closure(cat,mrk) if marker.search(n))


def scale_dirs(cat,mrk):
    roots=closure(cat,mrk) or set(cat.names())
    result={}
    for quality in QUALITIES:
        prefix=base(mrk)+'/'+quality+'/'
        candidates={n[len(prefix):].split('/')[0] for n in roots if n.startswith(prefix) and n.endswith('/P'+str(int(mrk))) and len(n[len(prefix):].split('/'))==2}
        if len(candidates)>1:
            raise VHError('Ambiguous texture scale for '+quality)
        if candidates:
            result[quality]=next(iter(candidates))
    return result


def missing(cat,mrk):
    return sorted(set().union(*(set(cat.missing(prefab(mrk,q))) for q in QUALITIES)))


def _ours(ctx,mrk):
    return ctx.journal.for_card(card=mrk, ops=OPS)


def _check(tx,target,donor,force):
    if int(target)==int(donor):
        raise VHError('Target and source must differ')
    if _ours(tx.ctx,target):
        raise VHError('Remove the existing VH cut-in first')
    live=tx.cutin_gate.mrks()
    if target in live and not force:
        raise NotOurs('Target has a game cut-in; explicit replacement is required')
    if donor not in live:
        raise AssetMissing('Source card has no cut-in registration')
    roots=[prefab(donor,q) for q in QUALITIES]
    absent=[n for n in roots if n not in tx.catalog or not tx.game.find_logical(n)]
    absent.extend(missing(tx.catalog,donor))
    if absent:
        raise AssetMissing('Source resources not downloaded: '+absent[0])


def _install(ctx,target,donor,force,deep):
    target,donor=int(target),int(donor)
    tx=Tx(ctx,'cutin.clone' if deep else 'cutin.borrow',target)
    _check(tx,target,donor,force)
    roots=[prefab(donor,q) for q in QUALITIES]
    inputs=own_paths(tx.catalog,donor) if deep else roots
    outputs={}
    for logical in inputs:
        path=ctx.game.find_logical(logical)
        if not path:
            raise AssetMissing('Missing source: '+logical)
        target_name=retag_str(logical,donor,target)
        key=get_crc(target_name)
        if key in outputs:
            raise VHError('Destination resource hash collision')
        tx._observe(path)
        outputs[key]=retag(path.read_bytes(),donor,target,key,deep=deep)
    for key,data in outputs.items():
        tx.put_file(key,data)
    for quality,logical in zip(QUALITIES,roots):
        deps=tx.catalog.deps(logical) or []
        if deep:
            deps=[retag_str(d,donor,target) for d in deps]
        tx.set_catalog(prefab(target,quality),deps)
    tx.add_cutin(target)
    tx.rec.meta['donor']=donor
    return tx.commit()


def borrow(ctx,target,donor=DEFAULT_DONOR,force=False):
    return _install(ctx,target,donor,force,False)


def clone(ctx,target,donor=DEFAULT_DONOR,force=False):
    return _install(ctx,target,donor,force,True)


def remove(ctx,target):
    records=_ours(ctx,target)
    if not records:
        raise NotOurs('No VH cut-in to remove')
    selected={r.id for r in records}
    return undo(ctx,records,[r for r in ctx.journal.load() if r.id not in selected])


def is_cloned(ctx,mrk):
    return any(r.op in ('cutin.clone','cutin.spine','pack.cutin') for r in _ours(ctx,mrk))


def list_cards(game,journal,cat=None,gate=None):
    from vh_engine.core.gate import CutinGate
    live=(gate if gate is not None else CutinGate(game)).mrks()
    mine={r.card for r in journal.load() if r.op in OPS}
    return [(card,'yours' if card in mine else 'game') for card in sorted(live)]+[(card,'wiped') for card in sorted(mine-live)]


def reskin_export(ctx, target: int, out_dir) -> list:
    from vh_engine.core.catalog import Catalog
    from vh_engine.formats.texture_io import export_images
    return export_images(ctx, target, out_dir, catalog=Catalog(ctx.game),
                         owned_paths=own_paths, qualities=QUALITIES,
                         textures=textures, loader=UnityPy.load)


def reskin_import(ctx, target: int, png_files) -> int:
    from vh_engine.formats.texture_io import import_images
    return import_images(ctx, target, png_files, cloned=is_cloned, transaction=Tx,
                         owned_paths=own_paths, qualities=QUALITIES,
                         textures=textures, replace=replace_texture)

"""VCVH personal patch: replace a compatible existing single- or multi-page cut-in in place."""
import json
import logging
import re
from pathlib import Path

import UnityPy

from vh_engine.core.catalog import Catalog
from vh_engine.core.gate import CutinGate
from vh_engine.errors import VHError
from vh_engine.ops import cutin as C
from vh_engine.ops.tx import sha_of

log = logging.getLogger("vh_engine")


def _fail(message):
    raise VHError(f"Native replacement: {message}. No donor will be substituted automatically. "
                       "If incompatible, use a DIFFERENT simple donor with Clone + Replace the game's own cut-in.")


def _objects(data, kind):
    return [o for o in UnityPy.load(data).objects if o.type.name == kind]


def _text(data, logical):
    objs = _objects(data, "TextAsset")
    if len(objs) != 1:
        _fail(f"{logical} needs exactly one TextAsset, found {len(objs)}")
    s = objs[0].read().m_Script
    return s if isinstance(s, str) else bytes(s).decode("utf-8")


def _validate_materials(ctx, closure, folder, card, pages):
    """Validate existing ordered atlas material -> texture PathIDs; keep all PPtrs intact."""
    atlas_lp = f"{folder}/P{card}_Atlas"
    def read_one(lp, kind):
        p = ctx.game.find_logical(lp)
        if lp not in closure or not p:
            _fail(f"missing or unreferenced {lp}")
        objs = _objects(p.read_bytes(), kind)
        if len(objs) != 1:
            _fail(f"expected one {kind} in {lp}")
        return objs[0]
    atlas = read_one(atlas_lp, "MonoBehaviour").read_typetree()
    materials = atlas.get("materials", [])
    if len(materials) != len(pages):
        _fail(f"atlas has {len(pages)} pages but {len(materials)} materials")
    for page, ptr in zip(pages, materials):
        name = page[:-4]
        texture = read_one(f"{folder}/{name}", "Texture2D")
        mat = read_one(f"{folder}/P{card}_{name}", "Material")
        props = dict(mat.read_typetree().get("m_SavedProperties", {}).get("m_TexEnvs", []))
        texptr = props.get("_MainTex", {}).get("m_Texture", {})
        if (ptr.get("m_PathID") != mat.path_id or texptr.get("m_PathID") != texture.path_id
                or not ptr.get("m_FileID") or not texptr.get("m_FileID")):
            _fail(f"material/texture mapping mismatch for {page}")


def plan(ctx, card):
    """Fail closed unless the current card has the layout required by the flipbook writer."""
    if C._ours(ctx, card):
        _fail(f"P{card} already has a recorded mod; Remove it first to restore the original")
    cat, gate = Catalog(ctx.game), CutinGate(ctx.game)
    if card not in gate.mrks():
        _fail(f"P{card} has no active cut-in; use normal Build cut-in instead")
    prefabs = {C.prefab(card, q) for q in C.QUALITIES}
    for name in prefabs:
        if name not in cat or not ctx.game.find_logical(name):
            _fail(f"missing {name}; play the original summon in Solo and download its assets first")
        missing = cat.missing(name)
        if missing:
            _fail(f"missing dependency {missing[0]}; download the original assets first")
    closure = C.closure(cat, card)
    dirs = C.scale_dirs(cat, card)
    if set(dirs) != set(C.QUALITIES):
        _fail("could not identify both SD and HighEnd_HD scale folders")
    names = []
    pages_by_quality = {}
    for q in C.QUALITIES:
        b = f"{C.base(card)}/{q}"
        scale = dirs[q]
        folder = f"{b}/{scale}"
        skeleton, atlas = f"{b}/P{card}JS", f"{folder}/P{card}.atlas"
        atlases = {x for x in closure if x.startswith(b + "/") and x.endswith(".atlas")}
        if atlases != {atlas}:
            _fail(f"unsupported atlas layout in {q}")
        path = ctx.game.find_logical(atlas)
        if not path:
            _fail(f"missing {atlas}")
        pages = [x.strip() for x in re.findall(r"(?im)^\s*([^\r\n:]+\.png)\s*$", _text(path.read_bytes(), atlas))]
        expected = [f"P{card}.png"] + [f"P{card}_{i}.png" for i in range(2, len(pages)+1)]
        if not pages or pages != expected:
            _fail(f"unsupported atlas page names/order in {atlas}: {pages}")
        if len(pages) > 1:
            _validate_materials(ctx, closure, folder, card, pages)
        pages_by_quality[q] = pages
        names.extend([skeleton, atlas] + [f"{folder}/{page[:-4]}" for page in pages])
    timeline = f"{C.base(card)}/P{card}Timeline"
    names.append(timeline)
    chosen = set(names)
    for lp in chosen:
        if lp not in closure or not ctx.game.find_logical(lp):
            _fail(f"missing or unreferenced bundle {lp}")
    for other in cat.names():
        if not other.startswith(C.base(card) + "/") and chosen.intersection(cat.deps(other) or []):
            _fail(f"a different resource references the edited files: {other}")
    from vh_engine.formats.timeline import animation_name
    clip_name = animation_name(ctx.game.find_logical(timeline).read_bytes(), UnityPy.load)
    hashes = {}
    for lp in names:
        data = ctx.game.find_logical(lp).read_bytes()
        hashes[lp] = sha_of(data)
        if lp.endswith("JS"):
            try:
                skel = json.loads(_text(data, lp))
            except (ValueError, UnicodeError) as e:
                _fail(f"invalid skeleton {lp}: {e}")
            if not str(skel.get("skeleton", {}).get("spine", "")).startswith("4.") or not {"animation", clip_name}.intersection(skel.get("animations", {})):
                _fail(f"unsupported Spine version or animation name in {lp}")
        elif lp.endswith(".atlas"):
            pass  # Page names and material mapping validated above.
        elif lp == timeline:
            from vh_engine.ops.video.cutin_flip import stretch_native_timeline
            # Check the very same bytes used for the plan hash.
            if animation_name(data, UnityPy.load) != clip_name:
                _fail("Timeline changed during preflight")
            stretch_native_timeline(data, 0, clip_name)
        else:
            objs = _objects(data, "Texture2D")
            if len(objs) != 1 or objs[0].read().m_Name != lp.rsplit("/", 1)[-1]:
                _fail(f"unsupported Texture2D layout in {lp}")
    return {"dirs": dirs, "hashes": hashes, "pages": pages_by_quality, "animation_name": clip_name}


def commit(tx, plan):
    """Constrain the transaction to precisely the preflighted native assets."""
    game = tx.ctx.game
    tx.ctx.guard()
    expected_paths = set()
    for logical, digest in plan['hashes'].items():
        path = game.find_logical(logical)
        if path is None or sha_of(path.read_bytes()) != digest:
            _fail(f'{logical} changed since preflight')
        expected_paths.add(Path(path))
    if len(expected_paths) != len(plan['hashes']):
        _fail('multiple logical resources share a write target')
    if (tx.rec.created or tx.rec.catalog or tx.rec.cutin_mrks or tx.rec.runfx_added or tx.rec.runfx_removed
            or any(t is not None for t in (tx._catalog, tx._runfx, tx._cutin))):
        _fail('unexpected catalog or registration edits')
    staged = [Path(path) for path, _ in tx._writes]
    if len(staged) != len(expected_paths) or set(staged) != expected_paths:
        _fail('unexpected bundle targets')
    # Transaction.commit validates the staged source fingerprints inside its lock
    # and restores the entire write set and journal on any failure.
    return tx.commit()


def export_files(ctx, card, out):
    """Compatibility entry point: use the same verified ZIP format as Mods."""
    from vh_engine.ops.mod_export import export_mod
    records = C._ours(ctx, card)
    if len(records) != 1 or not records[0].meta.get('native_video'):
        raise VHError('Select a completed native animation replacement first')
    return export_mod(ctx, [records[0].id], out, f'P{card}-native-video')

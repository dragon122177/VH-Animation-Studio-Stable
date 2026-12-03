import copy
import io
import json
import logging
import os
import re
import zipfile
from pathlib import Path

import UnityPy
from PIL import Image

from vh_engine.core.bundle import retag, retag_str, set_image
from vh_engine.core.crc import get_crc
from vh_engine.errors import VHError
from vh_engine.ops import cutin as C
from vh_engine.ops.passcodes import load_passcodes
from vh_engine.installation.cardmap import resolve
from vh_engine.core.cards import CardDB
from vh_engine.ops.tx import Tx
from vh_engine.progress import tick

log = logging.getLogger("vh_engine")

OP = "cutin.spine"
DONOR = C.DEFAULT_DONOR
ANIM = "animation"
SPINE_SHADER = "Spine/Skeleton"
RUNTIME = (4, 2)
MAP_FILE = "cards.json"
SCAN_DEPTH = 4
BUNDLE_EXT = (".bundle", ".ab", ".unity3d", ".assetbundle", ".zip")
CHASSIS_BOX = (-1328.0, -936.0, 2456.0, 1948.0)
CHASSIS_SCALE = 0.2
DATA_SCALE = 0.01


def _text(asset) -> str:
    raw = asset.m_Script
    if not isinstance(raw, str):
        return bytes(raw).decode(encoding='utf-8', errors='surrogateescape')
    return raw

from vh_engine.spine.atlas import page_names as pages_of, region_names as regions_of, rename_pages, select_animation


def is_pma(atlas: str) -> bool:
    for line in atlas.splitlines():
        key, separator, value = line.partition(':')
        if separator and key.strip().casefold() == 'pma' and value.strip().casefold() == 'true':
            return True
    return False

def rename_anim(skel: bytes, anim: str) -> bytes:
    return select_animation(skel, anim, ANIM)


def spine_version(skel: bytes):
    from vh_engine.spine.input import skeleton_metadata
    version, _ = skeleton_metadata(skel)
    return version


def _premultiply(img: Image.Image) -> Image.Image:
    from vh_engine.spine.input import premultiply_image
    return premultiply_image(img)


class Source:
    def __init__(self, skel: bytes, atlas: str, textures: list, anim=None, loop=None, scale=None, pos=None,
                 label=""):
        from vh_engine.spine.input import skeleton_metadata
        from vh_engine.history.maintenance import select_animation
        page_ids = pages_of(atlas)
        if not 1 <= len(page_ids) <= 2 or any(not name.strip() for name in page_ids):
            raise VHError('Expected one or two nonempty atlas pages')
        if len(set(map(str.casefold, page_ids))) != len(page_ids):
            raise VHError('Duplicate atlas page name')
        if len(textures) != len(page_ids):
            raise VHError('Atlas and texture counts differ')
        version, names = skeleton_metadata(skel)
        if version is not None:
            if version[0] != RUNTIME[0]:
                raise VHError(f'Incompatible Spine major version {version[0]}; export as {RUNTIME[0]}.x JSON')
            if version != RUNTIME:
                log.warning('Spine runtime differs: source %s, game %s; verify in Solo', version, RUNTIME)
        try:
            chosen = select_animation(names, anim, ANIM)
        except ValueError as exc:
            raise VHError(f'{label or "Spine source"}: {exc}') from exc
        self.__dict__.update(skel=skel, atlas=atlas, textures=textures, pages=page_ids,
                             anim=chosen, loop=loop, scale=scale, pos=pos, label=label)

    @property
    def anims(self) -> list:
        from vh_engine.spine.input import skeleton_metadata
        _, names = skeleton_metadata(self.skel)
        return list(names)

    def fit(self, extra=1.0):
        from vh_engine.spine.input import fit_bounds
        layout = fit_bounds(json.loads(self.skel).get('skeleton', {}), CHASSIS_BOX,
                            CHASSIS_SCALE, DATA_SCALE * CHASSIS_SCALE, extra)
        if layout:
            self.scale, self.pos = layout

    @classmethod
    def from_bundle(cls, data: bytes, label=""):
        from vh_engine.spine.bundle_reader import extract
        try:
            bundle = UnityPy.load(data)
        except Exception as exc:
            raise VHError(f"{label or 'file'}: cannot open Unity bundle: {exc}") from exc
        skel, atlas, textures, options = extract(bundle, label)
        return cls(skel, atlas, textures, **options)

    @classmethod
    def from_files(cls, files: dict, label="", anim=None, scale=1.0):
        from vh_engine.spine.input import read_package
        skel, atlas, textures = read_package(files, anim)
        source = cls(skel, atlas, textures, anim=anim, label=label)
        source.fit(scale)
        return source

    @classmethod
    def load(cls, path, anim=None, scale=1.0):
        from math import isfinite
        from vh_engine.spine.input import MAX_FILE
        try:
            zoom = float(scale)
        except (ValueError, TypeError) as exc:
            raise VHError('Spine scale must be a positive finite number') from exc
        if not isfinite(zoom) or zoom <= 0:
            raise VHError('Spine scale must be a positive finite number')
        location = Path(path)
        try:
            if location.is_dir():
                entries = [item for item in location.iterdir() if item.is_file()]
                if any(item.stat().st_size > MAX_FILE for item in entries):
                    raise VHError('Spine folder contains an oversized file')
                if sum(item.stat().st_size for item in entries) > MAX_FILE * 4:
                    raise VHError('Spine folder exceeds the input size limit')
                return cls.from_files(dict((item.name, item.read_bytes) for item in entries),
                                      label=location.name, anim=anim, scale=zoom)
            if zipfile.is_zipfile(location):
                with zipfile.ZipFile(location, 'r') as archive:
                    members = tuple(item for item in archive.infolist() if not item.is_dir())
                    names = [item.filename.casefold() for item in members]
                    if len(set(names)) != len(names):
                        raise VHError('Duplicate filename in Spine archive')
                    if any(item.file_size > MAX_FILE for item in members) or sum(item.file_size for item in members) > MAX_FILE * 4:
                        raise VHError('Spine archive exceeds the input size limit')
                    from functools import partial
                    readers = {item.filename: partial(archive.read, item) for item in members}
                    return cls.from_files(readers, label=location.name, anim=anim, scale=zoom)
            if location.stat().st_size > MAX_FILE:
                raise VHError('Spine bundle exceeds the input size limit')
            result = cls.from_bundle(location.read_bytes(), label=location.name)
        except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
            raise VHError(f'Cannot read Spine source {location}: {exc}') from exc
        if anim is not None:
            if anim not in result.anims:
                raise VHError(f'Unknown Spine animation: {anim!r}')
            result.anim = anim
        if result.scale is not None and zoom != 1:
            result.scale = dict(result.scale)
            for axis in ('x', 'y'):
                if axis in result.scale:
                    result.scale[axis] *= zoom
        return result

from vh_engine.spine.discovery import (ATLAS_EXT, has_atlas as _has_atlas,
                                is_export as _is_export_dir, discover)


def scan(path, game=None) -> list:
    root = Path(path)
    if not root.exists():
        raise VHError(f"not found: {root}")
    if root.is_file() or _is_export_dir(root):
        return []
    try:
        index = load_passcodes()
    except (OSError, ValueError) as exc:
        log.warning("Optional card database unavailable: %s", exc)
        index = {}
    names = CardDB(game).load().names if game is not None else None
    return discover(root, index, names, SCAN_DEPTH)


def by_card(path, mrk: int, game=None):
    matches = [row for row in scan(path, game) if int(row[1]) == int(mrk)]
    if len(matches) != 1:
        raise VHError(f'{mrk}: expected one mapped Spine source, found {len(matches)} under {path}')
    return matches[0]

def swap(data: bytes, mrk: int, src: Source, spine_mat=None) -> bytes:
    from vh_engine.spine.writer import rewrite
    return rewrite(data, mrk, src, spine_mat, UnityPy.load, set_image)


def spine_material(data: bytes):
    from vh_engine.spine.writer import material_template
    return material_template(UnityPy.load(data), SPINE_SHADER)


def _installation(game, catalog, target, source, watch):
    from vh_engine.spine.install import prepare
    return prepare(game, catalog, DONOR, target, source, watch, cutin=C,
                   rename=retag, rename_path=retag_str, encode=swap, material=spine_material,
                   crc=get_crc, progress=tick)


def port(ctx, target: int, src_file, force=False, anim=None, scale=1.0):
    from vh_engine.spine.install import install
    target = int(target)
    src = Source.load(src_file, anim=anim, scale=scale)
    tx = Tx(ctx, OP, target)
    C._check(tx, target, DONOR, force)
    installation = _installation(tx.game, tx.catalog, target, src, tx._observe)
    rec = install(tx, installation, target, DONOR, src_file)
    if not ctx.dry_run:
        bad = validate(ctx.game, target)
        if bad:
            log.warning('%s: built, but validation found: %s', target, '; '.join(bad))
    return rec


def _attachment_regions(skel: dict) -> set:
    from vh_engine.spine.bundle_reader import attachments
    return attachments(skel)


def validate(game, mrk: int) -> list:
    from vh_engine.core.catalog import Catalog
    from vh_engine.spine.bundle_reader import inspect_assets
    catalog = Catalog(game)
    logical_paths = C.own_paths(catalog, mrk)
    if not logical_paths:
        return [f"{mrk}: no cut-in files in the manifest"]
    missing = C.missing(catalog, mrk)
    problems = [f"{len(missing)} missing file(s), e.g. {missing[0]}"] if missing else []
    assets = []
    for logical in logical_paths:
        location = game.find_logical(logical)
        if location:
            quality = next((tag for tag in (C.HD, C.SD) if f"/{tag}/" in logical), "")
            assets.append((quality, logical, location))
    return problems + inspect_assets(assets, UnityPy.load, mrk, SPINE_SHADER)


def _own_port_only(ctx, mrk: int) -> bool:
    operations = {entry.op for entry in C._ours(ctx, mrk)}
    return operations == {OP}

def _rebuild(ctx, mrk: int, f, **kw):
    from vh_engine.core.catalog import Catalog
    from vh_engine.core.gate import CutinGate
    from vh_engine.ops.tx import Plan, sha_of
    from vh_engine.spine.install import rebuild
    ctx.guard()
    plan = Plan(ctx)
    records = [r for r in plan.history if r.card == mrk and r.op in C.OPS]
    if len(records) != 1 or records[0].op != OP:
        raise VHError('Only a single matching Spine installation can be rebuilt safely')
    catalog = plan.table(Catalog)
    if mrk not in plan.table(CutinGate).mrks():
        raise VHError('Spine registration missing; synchronize first')
    source = Source.load(f, **kw)
    installation = _installation(ctx.game, catalog, mrk, source, plan.watch)
    return rebuild(ctx, plan, installation, records[0], catalog, f, sha_of)


def _single(path) -> bool:
    location = Path(path)
    if location.is_dir():
        return _is_export_dir(location)
    return location.is_file()


def port_card(ctx, mrk: int, path, force=False, anim=None, scale=1.0):
    target = int(mrk)
    source = Path(path)
    if not _single(source):
        source = by_card(source, target, ctx.game)[3]
    action = _rebuild if force and _own_port_only(ctx, target) else port
    options = dict(anim=anim, scale=scale)
    if action is port:
        options['force'] = force
    return action(ctx, target, source, **options)


def _batch_action(ctx, target, source, force, live):
    records = C._ours(ctx, target)
    if not records:
        replace = False
        if force and target in live:
            replace = is_old_port(ctx.game, target, source) and bool(validate(ctx.game, target))
        return port(ctx, target, source, force=replace)
    if target not in live:
        raise VHError('Installation no longer registered; synchronize first')
    if any(record.op != OP for record in records):
        raise VHError('Another VH cut-in is installed; restore it first')
    issues = validate(ctx.game, target)
    if not issues:
        raise VHError('Installed Spine cut-in is already valid')
    if not force:
        raise VHError('Repair requires explicit force: ' + issues[0])
    return _rebuild(ctx, target, source)


def port_all(ctx, path, force=False) -> dict:
    from vh_engine.core.gate import CutinGate
    candidates = scan(path, ctx.game)
    if not candidates:
        raise VHError('No mapped Spine sources. Use P<game ID>, cards.json or the optional public card database.')
    counts = {}
    for _, target, _, _ in candidates:
        counts[target] = counts.get(target, 0) + 1
    results = dict(ported=[], skipped=[])
    live = CutinGate(ctx.game).mrks()
    for index, (key, target, name, source) in enumerate(candidates, start=1):
        display = name or key
        tick('Importing Spine collection', index, len(candidates))
        try:
            if counts[target] > 1:
                raise VHError('Multiple sources map to this card; select one explicitly')
            existed = bool(C._ours(ctx, target))
            outcome = _batch_action(ctx, target, source, force, live)
            if not existed or outcome is not None:
                results['ported'].append(target)
        except VHError as exc:
            results['skipped'].append((target, display, str(exc)))
            log.info('Spine %s skipped: %s', target, exc)
    log.info('Spine collection: %s imported, %s skipped', len(results['ported']), len(results['skipped']))
    return results

def installed_skeleton(game, mrk: int):
    from vh_engine.core.catalog import Catalog
    from vh_engine.spine.bundle_reader import find_installed_skeleton
    logical_paths = C.own_paths(Catalog(game), mrk)
    return find_installed_skeleton(game, logical_paths, mrk, UnityPy.load)


def is_old_port(game, mrk: int, src_file) -> bool:
    from vh_engine.spine.bundle_reader import skeleton_matches
    current = installed_skeleton(game, mrk)
    if current is None:
        return False
    try:
        incoming = Source.load(src_file)
        return skeleton_matches(current, incoming.skel, rename_anim(incoming.skel, incoming.anim))
    except (VHError, ValueError, OSError):
        return False


def check_all(ctx, path) -> list:
    from vh_engine.core.gate import CutinGate
    registered = set(CutinGate(ctx.game).mrks())
    report = []
    for key, target, name, _ in scan(path, ctx.game):
        if target in registered:
            report.append((target, name or key, validate(ctx.game, target)))
    return report

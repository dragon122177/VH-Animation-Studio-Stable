"""Create activation-effect resources from video using a compatible local timeline template."""
import logging

import UnityPy

from vh_engine.core.bundle import bundle_name, set_image
from vh_engine.core.crc import get_crc
from vh_engine.errors import AssetMissing, VHError
from vh_engine.ops import runfx as R
from vh_engine.ops import sound as S
from vh_engine.ops.tx import Tx
from vh_engine.ops.video import frames as F
from vh_engine.progress import step

log = logging.getLogger("vh_engine")

CHASSIS = "Duel/Timeline/Card/tcg/Ef04887/Ef04887"
FIRST_ID = 90001


def effect_path(eid: int, token=False) -> str:
    if isinstance(eid, bool) or not isinstance(eid, int) or eid < 0:
        raise VHError('Effect ID must be a nonnegative integer')
    region = '<_CARD_ILLUST_>' if token else 'tcg'
    stem = f'Ef{eid}'
    return '/'.join(('Duel', 'Timeline', 'Card', region, stem, stem))


LAST_ID = 99999


def _reserved_ids(journal):
    if journal is None:
        return set()
    reserved = set()
    for record in journal.load():
        raw = record.meta.get('effect_id')
        if type(raw) is int:
            reserved.add(raw)
        elif isinstance(raw, str) and raw.isascii() and raw.isdecimal():
            # Older exported records may contain a decimal string.
            try:
                reserved.add(int(raw))
            except ValueError:
                continue
    return reserved


def _occupied(eid, catalog, game, reserved):
    if eid in reserved:
        return True
    concrete, templated = effect_path(eid), effect_path(eid, token=True)
    if concrete in catalog or templated in catalog:
        return True
    return game is not None and bool(game.find(get_crc(concrete)))


def free_id(cat, game=None, journal=None) -> int:
    from secrets import randbelow
    reserved = _reserved_ids(journal)
    count = LAST_ID - FIRST_ID + 1
    offset = randbelow(count)
    for delta in range(count):
        candidate = FIRST_ID + (offset + delta) % count
        if not _occupied(candidate, cat, game, reserved):
            return candidate
    raise VHError('No free custom effect identifier remains')


def build_bundle(chassis: bytes, sheet, cols, rows, n, duration, eid, max_size, aspect=1.0, size=400.0, lossless=False) -> bytes:
    from vh_engine.effects.builder import build
    logical = effect_path(eid)
    writer = (lambda value, image: set_image(value, image, bc7=False)) if lossless else set_image
    return build(chassis, sheet, cols, rows, n, duration, eid, max_size, aspect, size,
                 loader=UnityPy.load, writer=writer, logical=logical,
                 resource_name=bundle_name(get_crc(logical)))



DEFAULT_CARRIER = "SE_EV_EF09279_v1"


def apply(ctx, card: int, source, n=120, cell=1080, duration=5.0, mode="full", max_size=None,
          se_label="", sharp=False, eid=None, preview_dir=None, video_audio=False, lossless=False):
    """Build a visual effect and optionally map the source soundtrack to a selected game sound label."""
    if video_audio:
        if not se_label:
            raise VHError("to use the video's own sound, pick which sound label carries it "
                               "(new labels are silent, so an existing one is borrowed)")
        from vh_engine.ops.video import audio
        audio.ffmpeg_exe()
        if not audio.has_audio(source):
            raise VHError(f"{source} has no audio track. Untick 'use the video's own audio'.")
    rec = _apply(ctx, card, source, n, cell, duration, mode, max_size, se_label, sharp, eid, preview_dir, lossless)
    if video_audio:
        _video_sound(ctx, card, source, duration, se_label)
    return rec


def _video_sound(ctx, card, source, duration, label):
    if ctx.dry_run:
        log.info('[dry-run] audio replacement: %s', label)
        return
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from vh_engine.ops.video.audio import extract
    with TemporaryDirectory(prefix='vh-video-audio-') as folder:
        wav = extract(source, Path(folder) / 'sound.wav', duration=duration)
        return S.replace(ctx, label, wav, card=card)


def _apply(ctx, card, source, n, cell, duration, mode, max_size, se_label, sharp, eid, preview_dir, lossless=False):
    """Validate input and prepare a compatible atlas and timeline before committing game-local resources."""
    from vh_engine.imaging.render_plan import save_preview, effect_metadata
    from vh_engine.ops.video.cutin_flip import make_frames, check_texture_budget
    ctx.guard()
    tx = Tx(ctx, 'runfx.video', card)
    catalog = tx.catalog
    chassis = tx.game.find_logical(CHASSIS)
    if chassis is None:
        raise AssetMissing(f'Effect template not downloaded: {CHASSIS}. View Mirror Force in the game first.')
    if se_label and not S.on_disk(tx.game, se_label):
        raise AssetMissing(S.why_missing(se_label))
    if ctx.journal.for_card(card, R.OPS):
        raise VHError(f'{card}: remove the installed custom effect before building another.')
    tx._observe(chassis)
    frames = make_frames(source, n, cell, mode, sharp=sharp)
    height, width = frames[0].shape[:2]
    columns = min(8, F.MAX_TEX // width) if width >= 1600 else None
    check_texture_budget(len(frames), width, height, lossless, columns)
    sheet, cols, rows, regions = F.pack(frames, premultiply=False, cols=columns)
    n = len(regions)
    save_preview(sheet, preview_dir, premultiplied=False, composite=F.preview_dark)
    if eid is None:
        eid = free_id(catalog, tx.game, ctx.journal)
    elif type(eid) is not int or not FIRST_ID <= eid <= LAST_ID:
        raise VHError('Effect ID must be in the custom resource range')
    logical = effect_path(eid)
    if _occupied(eid, catalog, tx.game, _reserved_ids(ctx.journal)):
        raise VHError('Effect ID is already in use; choose another')
    tx._observe(tx.game.path_for(get_crc(logical)))
    if max_size is None:
        max_size = 1.08 if mode == "full" else 0.5

    step('Building effect texture Ef%s', eid)
    try:
        data = build_bundle(chassis.read_bytes(), sheet, cols, rows, n, duration, eid,
                            max_size, aspect=width / height, lossless=lossless)
        metadata = effect_metadata(source, eid, n, sheet, (cols, rows), max_size)
        metadata.update(frame_pixels=[width, height], lossless=lossless)
    finally:
        sheet.close()
    entry = R.clean_entry(tx.runfx_gate.template(), card, effect_path(eid, token=True), se_label, duration)
    tx.put_file(get_crc(logical), data)
    tx.set_catalog(logical, catalog.deps(CHASSIS) or [])
    if tx.runfx_gate.for_card(card):
        tx.drop_runfx_card(card)
    tx.add_runfx([entry])
    tx.rec.meta = metadata
    return tx.commit()


def set_framing(ctx, card: int, max_size: float):
    from vh_engine.effects.framing import resize
    records = [r for r in ctx.journal.for_card(card) if r.op == 'runfx.video']
    if not records:
        raise VHError(f'{card}: no video effect from this tool')
    record = records[-1]
    path = ctx.game.find_logical(effect_path(record.meta['effect_id']))
    if path is None:
        raise AssetMissing('Effect bundle missing; synchronize first')
    resize(ctx, record, path, max_size, UnityPy.load)
    log.info('Framing %s -> %.2f', card, max_size)

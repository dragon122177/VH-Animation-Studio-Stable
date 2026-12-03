"""VH sound replacement. Select a single Unity audio stream before staging changes."""
from copy import deepcopy
from pathlib import PurePosixPath
import re
import UnityPy
from vh_engine.formats.audio_codec import FREQ, build_fsb5_pcm16, read_wav
from vh_engine.errors import AssetMissing, VHError, NotOurs
from vh_engine.ops.tx import Tx, undo

SE_DIR = 'Sound/AudioClip/SE_DUEL'
BUILTIN = {'SE_EV_MONSTER_REBORN', 'SE_EV_BLACKHOLE', 'SE_EV_GOFUKEN', 'SE_EV_THOUSANDKNIVES'}


def clip_path(label):
    if not isinstance(label, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', label):
        raise VHError('Invalid sound label')
    return f'{SE_DIR}/{label}'


def on_disk(game, label):
    try:
        logical = clip_path(label)
    except VHError:
        return False
    return bool(game.find_logical(logical))


def why_missing(label):
    if label in BUILTIN:
        return f'{label}: built-in game audio, not a downloadable replacement target.'
    return f'{label}: no local audio resource; choose a downloaded sound label.'


def _basename(value):
    return PurePosixPath(str(value).replace('\\', '/')).name.casefold()


def replace_stream(env, label, pcm, channels, rate, reader_factory=None):
    """Return a serialized replacement; refuse ambiguous or shared resource streams."""
    if reader_factory is None:
        from UnityPy.streams import EndianBinaryReader
        reader_factory = EndianBinaryReader
    clips = [(obj, obj.read_typetree()) for obj in env.objects if obj.type.name == 'AudioClip']
    exact = [(obj, tree) for obj, tree in clips if str(tree.get('m_Name', '')).casefold() == label.casefold()]
    candidates = exact or (clips if len(clips) == 1 else [])
    if len(candidates) != 1:
        raise VHError(f'{label}: cannot identify one audio clip unambiguously')
    obj, tree = candidates[0]
    resource = tree.get('m_Resource')
    if not isinstance(resource, dict):
        raise VHError(f'{label}: unsupported embedded audio layout')
    bundle = env.file
    names = [name for name in bundle.files if str(name).lower().endswith('.resource')]
    source = resource.get('m_Source', '')
    matching = [name for name in names if _basename(name) == _basename(source)] if source else names
    if len(matching) != 1:
        raise VHError(f'{label}: cannot identify one resource stream')
    name = matching[0]
    for other, other_tree in clips:
        if other is obj:
            continue
        other_source = (other_tree.get('m_Resource') or {}).get('m_Source', '')
        if not other_source or _basename(other_source) == _basename(name):
            raise VHError(f'{label}: audio resource is shared; replacement would damage another clip')
    fsb = build_fsb5_pcm16(pcm, channels, rate)
    previous = bundle.files[name]
    replacement = reader_factory(fsb)
    replacement.flags = previous.flags
    updated = deepcopy(tree)
    updated.update(m_Channels=channels, m_Frequency=rate, m_BitsPerSample=16,
                   m_Length=len(pcm)/(channels*2*rate), m_CompressionFormat=0,
                   m_LoadType=0, m_PreloadAudioData=True)
    updated['m_Resource'].update(m_Size=len(fsb), m_Offset=0)
    bundle.files[name] = replacement
    obj.save_typetree(updated)
    data = bundle.save(packer='lz4')
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise VHError('Audio bundle serialization returned no data')
    return bytes(data)


def _records(ctx, label):
    return [record for record in ctx.journal.load()
            if record.op == 'sound.inject' and record.meta.get('label') == label]


def inject(ctx, label, wav_path, card=0):
    source = ctx.game.find_logical(clip_path(label))
    if not source:
        raise AssetMissing(why_missing(label))
    if _records(ctx, label):
        raise VHError(f'{label}: restore the existing replacement first')
    pcm, channels, rate = read_wav(wav_path)
    transaction = Tx(ctx, 'sound.inject', card)
    transaction._observe(source)
    data = replace_stream(UnityPy.load(source.read_bytes()), label, pcm, channels, rate)
    transaction.put_existing(source, data)
    transaction.rec.meta = {'label': label, 'seconds': round(len(pcm)/(channels*2*rate), 2)}
    return transaction.commit()


def replace(ctx, label, wav_path, card=0, *, assign_effect=False):
    """Stage new audio and registration together; retain the first original backup."""
    from vh_engine.core.journal import Record
    from vh_engine.ops.tx import Plan, sha_of
    from vh_engine.studio.services import backup_name
    from vh_engine.ops import runfx
    from vh_engine.core.gate import RunFxGate, runfx_sig
    ctx.guard()
    source = ctx.game.find_logical(clip_path(label))
    if not source:
        raise AssetMissing(why_missing(label))
    pcm, channels, rate = read_wav(wav_path)
    plan = Plan(ctx)
    plan.watch(source)
    original = source.read_bytes()
    rel = ctx.game.rel(source)
    history = deepcopy(plan.history)
    matches = [r for r in history if r.op == 'sound.inject' and r.meta.get('label') == label]
    if len(matches) > 1:
        raise VHError('Multiple audio records; restore them before replacing this sound.')
    if matches:
        record = matches[0]
        if set(record.modified) != {rel} or record.created or record.meta.get('sha', {}).get(rel) != sha_of(original):
            raise VHError('Audio resource or history changed; synchronize before replacing.')
        backup = ctx.journal.backup_path(record, rel)
        if not backup.is_file():
            raise VHError('Original audio backup missing; no changes applied.')
        plan.watch(backup)
        digest = record.meta.get('vh_original_audio_sha256')
        if digest and plan.observed[backup] != digest:
            raise VHError('Original audio backup changed; no changes applied.')
    else:
        record = Record('sound.inject', int(card))
        record.modified[rel] = backup_name(rel)
        backup = ctx.journal.backup_path(record, rel)
        plan.watch(backup)
        if plan.observed[backup] is not None:
            raise VHError('Audio backup already exists; no changes applied.')
        record.meta['vh_original_audio_sha256'] = plan.observed[source]
        plan.write(backup, original)
        history.append(record)
    if any(r.id != record.id and (rel in r.modified or rel in r.created) for r in history):
        raise VHError('Another operation shares this audio resource; no changes applied.')
    data = replace_stream(UnityPy.load(original), label, pcm, channels, rate)
    if not isinstance(data, bytes) or not data:
        raise VHError('Audio serializer returned no resource.')
    record.card = int(card)
    record.meta.update(label=label, seconds=round(len(pcm)/(channels*2*rate), 2))
    record.meta.setdefault('sha', {})[rel] = sha_of(data)
    plan.write(source, data)
    if assign_effect and card:
        owned = [r for r in history if r.card == card and r.op in runfx.OPS and r.runfx_added]
        if owned:
            gate = plan.table(RunFxGate)
            if label not in labels_of_card(gate, card):
                signatures = {runfx_sig(row) for r in owned for row in r.runfx_added}
                hits = [row for row in gate.entries if runfx_sig(row) in signatures]
                if {runfx_sig(row) for row in hits} != signatures:
                    raise VHError('Effect registration changed; synchronize before editing sound.')
                for row in hits:
                    row['seLabel'] = label
                for r in owned:
                    for row in r.runfx_added:
                        row['seLabel'] = label
                plan.save(gate)
    plan.commit(history)
    return record


def restore(ctx, label):
    selected = _records(ctx, label)
    if not selected:
        raise NotOurs(f'{label}: nothing to restore')
    return undo(ctx, selected)


def labels_of_card(gate, card):
    return sorted({entry['seLabel'] for entry in gate.for_card(card) if entry.get('seLabel')})


def loudness_hint():
    from vh_engine.ops.video.audio import LOUD_FILTERS
    return 'ffmpeg -i in.wav -af "' + ','.join(LOUD_FILTERS) + '" -acodec pcm_s16le -ar 48000 -ac 2 out.wav'

"""Activation-effect editing using VH registration and transaction services."""
from copy import deepcopy
from vh_engine.core.crc import resolve_illust
from vh_engine.core.gate import RunFxGate, runfx_sig
from vh_engine.errors import AssetMissing, VHError, NotOurs
from vh_engine.ops.tx import Tx, undo
from vh_engine.history.registry import default_for
from vh_engine.history.maintenance import positive_duration
from vh_engine.history.transactions import execute, fingerprint

OPS = ('runfx.borrow','runfx.video','pack.runfx')
TIMING = dict(enumerate(('chain','destroyed','moved','special','negated')))


def effect_file(game,effect_path):
    if not effect_path:
        return None
    from vh_engine.core.crc import get_crc
    return game.find(get_crc(resolve_illust(effect_path)))


def list_effects(game,gate=None):
    rows = (gate if gate is not None else RunFxGate(game)).entries
    return [(row['mrk'],TIMING.get(row.get('runTiming'),row.get('runTiming')),
             row.get('seLabel') or '',row.get('effectPath') or '',
             bool(effect_file(game,row['effectPath'])) if row.get('effectPath') else None) for row in rows]


def clean_entry(template,card,effect_path,se_label,duration):
    try:
        seconds=positive_duration(duration)
    except (ValueError,TypeError,OverflowError) as exc:
        raise VHError('Effect duration must be finite and positive') from exc
    # Preserve field types/schema, not unrelated behavior of the template card.
    result=default_for(template)
    fields=dict(enable=1,mrk=int(card),effectNo=-1,player=2,useCenterEffect=1,
                effectPath=effect_path,centerEffectPath=effect_path,seLabel=se_label or '',
                isNormalSe=1,waitFinish=1,finishSecond=seconds+0.8)
    result.update({k:v for k,v in fields.items() if k in result})
    return result


def _ours(ctx,card):
    return ctx.journal.for_card(card=card, ops=OPS)


def _no_card_move(row):
    for key in ('reserveCardMoveEffect','cardMoveEffectLabel','cardMoveEffectTargetCardID','cardMoveEffectMoveType'):
        if key in row:
            row[key]=default_for(row[key])
    return row


def borrow(ctx,target,donor,replace=False):
    if int(target)==int(donor):
        raise VHError('Target and source must differ')
    if _ours(ctx,target):
        raise VHError('Remove the existing VH effect first')
    job=Tx(ctx,'runfx.borrow',target)
    table=job.runfx_gate
    source=table.for_card(donor)
    if not source:
        raise AssetMissing('Source card has no effect registration')
    for row in source:
        path=row.get('effectPath')
        if path and not effect_file(ctx.game,path):
            raise AssetMissing(f'Missing effect resource: {path}')
    if table.for_card(target):
        if not replace:
            raise NotOurs('The target already has an effect; choose replacement explicitly')
        job.drop_runfx_card(target)
    rows=[_no_card_move(deepcopy(row)) for row in source]
    for row in rows:
        row['mrk']=int(target)
    job.add_runfx(rows)
    job.rec.meta['donor']=donor
    return job.commit()


def remove(ctx,target):
    records=_ours(ctx,target)
    if not records:
        raise NotOurs('No VH effect to remove')
    records.extend(ctx.journal.for_card(target,('sound.inject',)))
    ids={r.id for r in records}
    return undo(ctx,records,[r for r in ctx.journal.load() if r.id not in ids])


def set_sound(ctx,card,label):
    from vh_engine.ops import sound
    label=(label or '').strip()
    if label and not sound.on_disk(ctx.game,label):
        raise AssetMissing(sound.why_missing(label))
    history=ctx.journal.load()
    selected=[r for r in deepcopy(history) if r.card==card and r.op in OPS and r.runfx_added]
    if not selected:
        raise NotOurs('No VH effect can be assigned a sound')
    old_signatures={runfx_sig(row) for r in selected for row in r.runfx_added}
    table=RunFxGate(ctx.game)
    from vh_engine.history.transactions import observe_table
    expected=observe_table(table)
    hits=[row for row in table.entries if runfx_sig(row) in old_signatures]
    if {runfx_sig(row) for row in hits} != old_signatures:
        raise VHError('Effect registration changed; synchronize before editing sound')
    for row in hits+[e for r in selected for e in r.runfx_added]:
        row['seLabel']=label
    def validate():
        if ctx.journal.load()!=history or fingerprint(table.path)!=expected:
            raise VHError('Effect or history changed; retry')
    def save_history():
        if not ctx.dry_run:
            ctx.journal.update(selected)
    execute(ctx,[lambda:table.save(ctx),save_history],[table.path,ctx.journal.file],validate=validate)


def list_cards(game,journal,gate=None):
    rows=(gate if gate is not None else RunFxGate(game)).entries
    active={runfx_sig(row) for row in rows}
    local={}
    for r in journal.load():
        if r.op in OPS:
            valid=all(runfx_sig(e) in active for e in r.runfx_added)
            local[r.card]=local.get(r.card,True) and valid
    official={row['mrk'] for row in rows}-local.keys()
    return sorted([(card,'yours' if ok else 'wiped') for card,ok in local.items()]+[(card,'game') for card in official])

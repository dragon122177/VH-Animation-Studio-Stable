"""Presentation models for VH's card, effect and history tables (no Qt dependency)."""
from datetime import datetime
from html import escape

STATUS={'game':'yes','yours':'yours','wiped':'WIPED',None:'-'}
COLORS={'game':'#8a8f98','yours':'#3fb27f','wiped':'#e0a030'}


def search_cards(inventory, query, kind):
    query=query.strip()
    if query:
        return list(inventory.search(query,has=kind,limit=300))
    if kind in ('cutin','runfx'):
        return list(inventory.cards_with(kind))
    if kind=='any':
        return [inventory.info(cid) for cid in sorted(inventory.cutin.keys() | inventory.runfx.keys())]
    return []


def card_row(card):
    related=[]
    for attr,title in [('sibling_cutin','cut-in'),('sibling_runfx','effect')]:
        ids=getattr(card,attr)
        if ids:
            related.append(title+' on '+', '.join(str(i) for i in ids))
    return (card.id,card.name,STATUS.get(card.cutin,'-'),STATUS.get(card.runfx,'-'),'; '.join(related))


def card_detail(card):
    lines=[f'<b>{escape(str(card.name))}</b> ({card.id})']
    for timing,sound,resource in card.effects:
        name=resource.rsplit('/',1)[-1] if resource else 'built-in'
        lines.append(escape(f'effect: {timing} · sound {sound or "-"} · {name}'))
    if not card.cutin and card.sibling_cutin:
        ids=', '.join(str(i) for i in card.sibling_cutin)
        lines.append(escape(f'This printing has no cut-in. Other printings with one: {ids}.'))
    return '<br>'.join(lines)


def history_rows(records, db=None):
    for rec in reversed(list(records)):
        card=f'{rec.card} {db.name(rec.card) if db else ""}'.strip() if rec.card else ''
        origin=next((rec.meta[k] for k in ('donor','label','pack','source') if rec.meta.get(k)), '')
        yield datetime.fromtimestamp(rec.time).strftime('%Y-%m-%d %H:%M'),rec.op,card,origin


def donor_rows(records, db=None):
    for cid,timing,sound,path,available in records:
        resource=path.rsplit('/',1)[-1] if path else '(built-in)'
        if available is False:
            resource+='  [not downloaded]'
        yield cid,db.name(cid) if db else '',timing,sound or '-',resource


def fill_table(table, rows, make_item, resize, color=None):
    """Suspend repaints and sorting while writing a complete snapshot."""
    rows=list(rows)
    was_sorting=table.isSortingEnabled()
    was_updates=table.updatesEnabled()
    table.setUpdatesEnabled(False)
    table.setSortingEnabled(False)
    try:
        table.setRowCount(len(rows))
        for index,row in enumerate(rows):
            for column,value in enumerate(row):
                item=make_item(value)
                if color is not None:
                    color(index,column,item)
                table.setItem(index,column,item)
        resize(table)
    finally:
        table.setSortingEnabled(was_sorting)
        table.setUpdatesEnabled(was_updates)


def picker_directory(value):
    """Start browsing beside the current file/folder, not in a random CWD."""
    from pathlib import Path
    import os
    value = str(value).strip().strip('"')
    if not value:
        return ''
    path = Path(os.path.expandvars(value)).expanduser()
    if path.is_dir():
        return str(path)
    parent = path.parent
    return str(parent) if parent.is_dir() else ''


def available_ids(statuses):
    return sorted(key for key, state in statuses.items() if state in {'game', 'yours'})


def sound_choices(effects, available):
    labels = {row[2] for row in effects if row[2]}
    return [label for label in sorted(labels) if available(label)]


def sound_usage_text(effects, label, db=None):
    ids = sorted({row[0] for row in effects if row[2] == label})
    if not ids:
        return ''
    visible = []
    for card in ids[:6]:
        name = db.name(card) if db else ''
        visible.append(escape(f'{name} ({card})'.strip()))
    suffix = f' +{len(ids)-6}' if len(ids) > 6 else ''
    return 'Also used by: ' + ', '.join(visible) + suffix + '. Replacing it changes theirs too.'

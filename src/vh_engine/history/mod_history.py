"""Summarize animation and effect operations stored in the journal."""
def kinds_by_card(journal):
    result = {}
    for record in journal.load():
        family, _, operation = record.op.partition('.')
        kind = operation if family == 'pack' else family
        if kind in ('cutin', 'runfx'):
            result.setdefault(record.card, set()).add(kind)
    return result

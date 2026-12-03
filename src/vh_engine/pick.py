"""Compatibility interface for VH selection services."""
from vh_engine.studio.selection import candidates, numeric_id, unquote, user_path
from vh_engine.errors import Ambiguous, CardNotFound, VHError

WANT = ('cutin', 'runfx')
_is_id = lambda t: numeric_id(t) is not None


def needs_names(text):
    return text is not None and numeric_id(text) is None


def card(db, text, inv=None, want=None):
    query = unquote(text) if text is not None else ''
    direct = numeric_id(query)
    if direct is not None:
        return direct
    if not query:
        raise CardNotFound('empty card')
    if db is None:
        raise VHError("card names aren't loaded, use the card ID")
    preferred = None
    if inv is not None and want in WANT:
        table = getattr(inv, want)
        preferred = lambda cid: table.get(cid) in ('game', 'yours')
    result = candidates(query, (cid for cid, _ in db.search(query, limit=500)), db.name, preferred)
    if not result:
        raise CardNotFound(f'no card named like "{query}"')
    if len(result) == 1 and not getattr(db, 'last_fuzzy', False):
        return result[0]
    raise Ambiguous(query, result[:30])


def path(text):
    try:
        return user_path(text)
    except ValueError as exc:
        raise VHError(str(exc)) from exc

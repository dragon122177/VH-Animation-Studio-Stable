"""Pure UI request and catalog models; Qt adapters perform the actual actions."""
from dataclasses import dataclass
from math import isfinite
from vh_engine.errors import VHError


@dataclass(frozen=True)
class CatalogPage:
    rows: tuple
    total: int
    index: int
    pages: int


def catalog_page(inventory, query='', kind=None, index=0, size=300):
    if size <= 0 or kind not in (None, 'cutin', 'runfx', 'any', 'none'):
        raise ValueError('Invalid catalog page or filter')
    query = str(query).strip()
    db = inventory.db
    cut, effect = inventory.cutin, inventory.runfx
    if query:
        keys = [key for key, _ in db.search(query, limit=len(db.names))] if db else []
    else:
        keys = sorted(set(db.names if db else ()) | cut.keys() | effect.keys())
    def eligible(key):
        a, b = key in cut, key in effect
        return kind is None or {'cutin': a, 'runfx': b, 'any': a or b, 'none': not(a or b)}[kind]
    matches = [key for key in dict.fromkeys(keys) if eligible(key)]
    pages = max(1, (len(matches) + size - 1) // size)
    page = min(max(0, int(index)), pages - 1)
    return CatalogPage(tuple(inventory.info(key) for key in matches[page*size:(page+1)*size]), len(matches), page, pages)


def effect_request(source, frames, cell, duration, mode, label, audio):
    source, label = str(source).strip(), str(label).strip()
    if not source:
        raise VHError('Choose an effect video or frame folder.')
    if audio and not label:
        raise VHError('Select an existing sound label or disable video audio.')
    if not (4 <= frames <= 200 and (cell == 0 or 128 <= cell <= 4096) and isfinite(duration) and .5 <= duration <= 15):
        raise VHError('Effect render settings are outside the supported range.')
    return source, dict(n=frames, cell=cell, duration=duration, mode=mode, se_label=label, video_audio=bool(audio))


def sound_request(label, source=None):
    label = str(label).strip()
    if not label:
        raise VHError('Select an existing sound label first.')
    if source is None:
        return label
    source = str(source).strip()
    if not source:
        raise VHError('Choose a WAV or video source.')
    return label, source


def spine_check_summary(results):
    rows = list(results or ())
    return len(rows), tuple((card, name, tuple(issues)) for card, name, issues in rows if issues)


def sync_snapshot(result, db=None):
    rows = result['rows']
    entries = [(r['card'], db.name(r['card']) if db else '', r['status'], r['source']) for r in rows]
    needs_review = sum(entry[2] != 'installed' for entry in entries)
    return entries, needs_review, (result['group'], result['fingerprint'])


def local_source(value, label, *, allow_folder=False):
    from pathlib import Path
    text = str(value).strip()
    if not text:
        raise VHError(f'Choose a {label} first.')
    path = Path(text).expanduser()
    if not (path.is_file() or (allow_folder and path.is_dir())):
        raise VHError(f'{label} not found: {path}')
    return str(path)


def texture_sources(files):
    from pathlib import Path
    result = []
    seen = set()
    for value in files:
        path = Path(local_source(value, 'PNG texture'))
        if path.suffix.casefold() != '.png':
            raise VHError(f'Expected a PNG texture: {path.name}')
        key = path.resolve()
        if key not in seen:
            seen.add(key)
            result.append(str(path))
    return result


def framing_size(value):
    if not isfinite(value) or value <= 0:
        raise VHError('Effect size must be finite and positive.')
    return value


def resync_report(result):
    lost = tuple(result.get('lost_files') or ())
    moved = tuple(result.get('moved') or ())
    summary = (f'Sync: animations {result.get("cutin") or "-"}; effects {result.get("runfx") or "-"}; '
               f'catalog fixes {result.get("catalog", 0)}; moved {len(moved)}; lost {len(lost)}')
    issues = [f'Lost file: {item}. Rebuild its animation.' for item in lost]
    for key, message in (
        ('broken', 'resources missing; remove and rebuild'),
        ('game_took_over', 'game now provides its own resource; VH replacement left off'),
        ('sound_reset', 'sound changed by game update; restore and replace again'),
    ):
        issues.extend(f'{item}: {message}' for item in (result.get(key) or ()))
    return summary, tuple(issues)


def sound_selection(labels, *, available, custom, has_effect, why_missing):
    """Resolve a card's sound and instructions independently of the UI."""
    choices = tuple(dict.fromkeys(labels))
    installed = tuple(label for label in choices if available(label))
    if installed:
        return installed[0], 'ok', ('Installed activation sounds: ' + ', '.join(installed) +
                                    '. Select a WAV or video to replace the sound.')
    if not has_effect and not custom:
        return '', 'neutral', 'Add an activation effect before assigning a sound.'
    reason = why_missing(choices[0]) if choices else 'No sound is assigned.'
    if custom:
        reason += ' Select an installed sound label to assign it to this custom effect. Other users of that label also change.'
    return '', 'warning', reason

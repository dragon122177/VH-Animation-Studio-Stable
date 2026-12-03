"""Parse atlas blocks and select animation names independently of Unity codecs."""
import json
from dataclasses import dataclass
from vh_engine.errors import VHError

@dataclass(frozen=True)
class Page:
    line: int
    filename: str
    regions: tuple


def parse_atlas(text):
    pages = []
    header = None
    names = []
    for index, raw in enumerate(text.splitlines()):
        value = raw.strip()
        if not value:
            if header is not None:
                pages.append(Page(*header, tuple(names)))
                header, names = None, []
            continue
        if header is None:
            header = (index, value)
        elif ':' not in value and raw == raw.lstrip():
            names.append(value)
    if header is not None:
        pages.append(Page(*header, tuple(names)))
    return pages


def page_names(text):
    return [page.filename.removesuffix('.png') for page in parse_atlas(text)]


def region_names(text):
    return {region for page in parse_atlas(text) for region in page.regions}


def rename_pages(text, card):
    pages = parse_atlas(text)
    if not 1 <= len(pages) <= 2:
        raise VHError('Expected one or two atlas pages for this chassis')
    if len({p.filename.casefold() for p in pages}) != len(pages):
        raise VHError('Duplicate atlas page names')
    lines = text.splitlines()
    for i, page in enumerate(pages, 1):
        lines[page.line] = f'P{int(card)}' + (f'_{i}' if i > 1 else '') + '.png'
    return '\n'.join(lines) + '\n'


def select_animation(data, requested, target='animation'):
    if not requested or requested == target:
        return data
    try:
        document = json.loads(data)
        tracks = document['animations']
        if not isinstance(tracks, dict) or requested not in tracks:
            raise ValueError(f'Missing animation {requested!r}')
        output = dict(tracks)
        chosen = output.pop(requested)
        if target in output:
            suffix = target + '_orig'
            while suffix in output:
                suffix += '_'
            output[suffix] = output.pop(target)
        output[target] = chosen
        document['animations'] = output
        return json.dumps(document, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    except (ValueError, KeyError, TypeError) as exc:
        raise VHError(f'Invalid Spine animation selection: {exc}') from exc

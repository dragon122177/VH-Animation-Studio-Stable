"""Local card catalog discovery, verification and cache lifecycle for VH.

The caller provides the game-format codec and Unity reader; no third-party
manifest or network lookup is required.
"""
import hashlib
import json
import logging
import re
from pathlib import Path
from vh_engine.installation.index import NameIndex
from vh_engine.studio.services import replace_bytes
from vh_engine.errors import AssetMissing

log = logging.getLogger(__name__)
_CONTAINER = re.compile(rb'card/data/([0-9a-f]{16})/([a-z]{2}-[a-z]{2,4})/card_name', re.I)
_SCHEMA = 2


def _sha(path):
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _language_variants(lang):
    first, sep, second = lang.partition('-')
    if not sep:
        return (lang,)
    return tuple(dict.fromkeys((first.lower()+'-'+second.upper(), first.lower()+'-'+second.title(), lang.lower(), lang)))


def resource_paths(folder, lang):
    return {'name': f'Card/Data/{folder}/{lang}/CARD_Name',
            'indx': f'Card/Data/{folder}/{lang}/CARD_Indx',
            'font': f'Card/ScriptableObjects/{lang}/CardPictureFontSetting'}


def read_cache(path):
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
        return doc if isinstance(doc,dict) else {}
    except (OSError, ValueError):
        return {}


def build_mapping(ids, names):
    if not ids or not names:
        raise AssetMissing('No card IDs or names found in game data')
    # Refuse mismatched parallel arrays rather than silently shifting IDs.
    if len(ids) != len(names):
        raise AssetMissing(f'Card table sizes differ ({len(ids)} IDs, {len(names)} names). Game format needs review.')
    output = {}
    for cid, name in zip(ids,names):
        if isinstance(cid,bool) or not isinstance(cid,int):
            raise AssetMissing('Invalid card identifier in game data')
        name = name.strip()
        if cid <= 0 or not name:
            continue
        if cid in output and output[cid] != name:
            raise AssetMissing(f'Conflicting names for card {cid}')
        output[cid] = name
    if not output:
        raise AssetMissing('No usable card names in game data')
    return output


class LocalCardCatalog:
    def __init__(self, game, lang, *, cache, unity_load, decode, find_key, split, textasset):
        self.game, self.lang = game, lang
        self.requested_language = lang
        self._cache = Path(cache)
        self._unity_load = unity_load
        self._decode, self._find_key, self._split, self._textasset = decode,find_key,split,textasset
        self._set({})

    def _resolve(self, folder, lang):
        if not isinstance(folder,str) or not re.fullmatch('[0-9a-fA-F]{16}',folder) or not isinstance(lang,str):
            return None
        if self.requested_language and self.requested_language.lower() != lang.lower():
            return None
        for variant in _language_variants(lang):
            paths = {k:self.game.find_logical(v) for k,v in resource_paths(folder,variant).items()}
            if all(paths.values()):
                return folder,variant,paths
        return None

    def _match(self, data):
        for match in _CONTAINER.finditer(data):
            found = self._resolve(match[1].decode(), match[2].decode())
            if found:
                return found
        return None

    def _files(self):
        # Scan only hashed resource files, avoiding symlinks and unrelated data.
        for directory in sorted(self.game.root.iterdir()):
            if directory.is_symlink() or not directory.is_dir() or not re.fullmatch('[0-9a-fA-F]{2}',directory.name):
                continue
            for path in sorted(directory.iterdir()):
                if not path.is_symlink() and path.is_file() and re.fullmatch('[0-9a-fA-F]{8}',path.name):
                    yield path

    def _discover(self):
        # First pass: bounded reads. Second pass: compressed bundles, ordered by
        # file size to try smaller bundles first, never as a search cutoff.
        remaining = []
        for path in self._files():
            try:
                with path.open('rb') as stream:
                    match = self._match(stream.read(8192))
                if match:
                    return match
                remaining.append((path.stat().st_size,path))
            except OSError:
                continue
        for _, path in sorted(remaining):
            try:
                env = self._unity_load(path.read_bytes())
                for obj in env.objects:
                    if obj.type.name != 'AssetBundle':
                        continue
                    for name, _ in obj.read_typetree().get('m_Container',[]):
                        if not isinstance(name,str):
                            continue
                        match = self._match(name.encode())
                        if match:
                            return match
            except Exception as exc:
                log.debug('Unreadable resource %s: %s',path.name,exc)
        raise AssetMissing(f'Card names for {self.requested_language or "any language"} not found in the local game. Open the game once to download its data.')

    def _ids(self, path):
        matches = []
        for obj in self._unity_load(path.read_bytes()).objects:
            if obj.type.name != 'MonoBehaviour':
                continue
            data = obj.read_typetree()
            if 'm_CardidNormalFontSizePairDatas' in data:
                matches.append([r['cardid'] for r in data['m_CardidNormalFontSizePairDatas']])
        if len(matches) != 1:
            raise AssetMissing('Expected one card ID table in local game data')
        return matches[0]

    def load(self):
        cached = read_cache(self._cache)
        resolved = self._resolve(cached.get('folder'),cached.get('lang')) or self._discover()
        folder, self.lang, paths = resolved
        fingerprint = {k:_sha(p) for k,p in paths.items()}
        if cached.get('schema') == _SCHEMA and cached.get('fp') == fingerprint and isinstance(cached.get('names'),dict):
            try:
                names = cached['names']
                if not names or any(not isinstance(v,str) or not v.strip() or not k.isdecimal() or int(k)<=0 for k,v in names.items()):
                    raise ValueError('Invalid cached names')
                self._set({int(k):v for k,v in names.items()})
                return self
            except (ValueError,TypeError):
                pass
        enc = self._textasset(paths['name'].read_bytes())
        key = self._find_key(enc)
        names = self._split(self._decode(self._textasset(paths['indx'].read_bytes()),key),self._decode(enc,key))
        output = build_mapping(self._ids(paths['font']), names)
        if fingerprint != {k:_sha(p) for k,p in paths.items()}:
            raise AssetMissing('Game resources changed while loading card names; retry after the update finishes.')
        try:
            replace_bytes(self._cache,json.dumps({'schema':_SCHEMA,'folder':folder,'lang':self.lang,'fp':fingerprint,'names':output},ensure_ascii=False).encode())
        except OSError as exc:
            log.warning('Card cache not saved: %s',exc)
        self._set(output)
        return self

    def _set(self, names):
        self._index = NameIndex(names)
        self.names = self._index.names
        self.last_fuzzy = False

    def name(self, cid):
        return self._index.name(cid)
    def same_name(self, cid):
        return self._index.same_name(cid)
    def search(self, query, limit=50):
        rows = self._index.search(query,limit)
        self.last_fuzzy = self._index.last_fuzzy
        return rows

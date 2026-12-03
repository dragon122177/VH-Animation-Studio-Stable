"""Indexed name lookup with exact, prefix and explicitly marked fuzzy results."""
from collections import defaultdict
from difflib import get_close_matches
from functools import lru_cache
from vh_engine.studio.selection import normalize


class NameIndex:
    def __init__(self, names):
        self.names = {int(k): str(v) for k, v in names.items()}
        self.groups = defaultdict(list)
        self.normalized = {}
        self.vocabulary = set()
        for key, value in self.names.items():
            self.groups[value].append(key)
            normalized = normalize(value)
            self.normalized[key] = normalized
            self.vocabulary.update(w for w in normalized.split() if len(w) > 2)
        self.last_fuzzy = False

    def name(self, key):
        return self.names.get(int(key), '')

    def same_name(self, key):
        key = int(key)
        value = self.name(key)
        return sorted(self.groups[value]) if value else [key]

    def search(self, query, limit=50):
        rows, fuzzy = self._find(str(query).strip(), max(0, int(limit)))
        self.last_fuzzy = fuzzy
        return list(rows)

    @lru_cache(maxsize=128)
    def _find(self, query, limit):
        if not query or not limit:
            return (), False
        if query.isascii() and query.isdecimal():
            ids = sorted((k for k in self.names if str(k).startswith(query)),
                         key=lambda k: (str(k) != query, k))
            return tuple((k, self.names[k]) for k in ids[:limit]), False
        q = normalize(query)
        words = q.split()
        if not words:
            return (), False
        ranked = []
        for key, name in self.normalized.items():
            if all(word in name for word in words):
                rank = 0 if name == q else 1 if name.startswith(q) else 2 if any(t.startswith(words[0]) for t in name.split()) else 3
                ranked.append((rank, len(name), key))
        fuzzy = not ranked
        if fuzzy:
            alternatives = [set(get_close_matches(w, sorted(self.vocabulary), n=6, cutoff=.75)) if len(w)>3 else set() for w in words]
            for key, name in self.normalized.items():
                tokens = set(name.split())
                if all(word in name or tokens.intersection(near) for word, near in zip(words, alternatives)):
                    ranked.append((4, len(name), key))
        ranked.sort()
        return tuple((k, self.names[k]) for _, _, k in ranked[:limit]), fuzzy

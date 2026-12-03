"""Content-addressed catalog snapshots and a mutable dependency index."""
from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
from threading import RLock
import json

class SnapshotCache:
    def __init__(self, capacity=2):
        self.capacity = capacity
        self._items = OrderedDict()
        self._lock = RLock()

    def read(self, raw, decoder):
        key = (decoder, sha256(raw).digest())
        with self._lock:
            if key not in self._items:
                self._items[key] = decoder(raw)
                if len(self._items) > self.capacity:
                    self._items.popitem(last=False)
            self._items.move_to_end(key)
            return deepcopy(self._items[key])

class DependencyIndex:
    def __init__(self, document):
        self.document = document
        self.entries = document['informations']
        self.index = {}
        for item in self.entries:
            name = item['assetName']
            if name in self.index:
                raise ValueError('Duplicate resource: '+name)
            if not isinstance(name, str) or not isinstance(item['dependencies'], list):
                raise ValueError('Invalid resource entry')
            self.index[name] = item

    def dependencies(self, name):
        item = self.index.get(name)
        return list(item['dependencies']) if item is not None else None

    def assign(self, name, deps):
        previous = self.dependencies(name)
        values = list(deps)
        if name in self.index:
            self.index[name]['dependencies'] = values
        else:
            item = dict(assetName=name, dependencies=values)
            self.entries.append(item)
            self.index[name] = item
        return previous

    def discard(self, name):
        item = self.index.pop(name, None)
        if item is not None:
            self.entries.remove(item)


def encode_json(document):
    return json.dumps(document, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


class DirectoryCounts:
    """Bounded per-directory entry count cache; fresh directory metadata each scan."""
    def __init__(self, capacity=2048):
        self.capacity = capacity
        self._items = OrderedDict()
        self._lock = RLock()

    def count(self, path, fresh=False):
        from pathlib import Path
        import os
        path = Path(path)
        key = str(path.resolve())
        with self._lock:
            stamp = path.stat()
            signature = (stamp.st_mtime_ns, stamp.st_ctime_ns, stamp.st_ino)
            old = self._items.get(key)
            if not fresh and old is not None and old[0] == signature:
                self._items.move_to_end(key)
                return old[1]
            with os.scandir(path) as entries:
                total = sum(1 for _ in entries)
            after = path.stat()
            if signature == (after.st_mtime_ns,after.st_ctime_ns,after.st_ino):
                self._items[key] = (signature,total)
                self._items.move_to_end(key)
                if len(self._items)>self.capacity:
                    self._items.popitem(last=False)
            else:
                self._items.pop(key,None)
            return total

    def active_root(self, localdata, fresh=True):
        # Windows directory timestamps can lag rapid entry changes. Recount for profile selection.
        from pathlib import Path
        roots = [p for p in Path(localdata).glob('*/0000') if p.is_dir()]
        if not roots:
            raise FileNotFoundError('No resource groups')
        return max(roots,key=lambda root: sum(self.count(p,fresh) for p in root.iterdir() if p.is_dir()))

"""Local game catalog with content-bound edits and a preserved wire format."""
import json
from vh_engine.core.crc import get_crc
from vh_engine.core.crypto import crypt
from vh_engine.errors import AssetMissing, VHError
from vh_engine.installation.resources import DependencyIndex, SnapshotCache, encode_json
from vh_engine.history.transactions import read_table_snapshot, persist_table_snapshot

MANIFEST = 'manifest_tcg'
_cache = SnapshotCache()


def decode(raw):
    return json.loads(crypt(raw))


def encode(data):
    return crypt(encode_json(data))


class Catalog:
    def __init__(self, game):
        self.game = game
        resource = game.find(get_crc(MANIFEST))
        if resource is None:
            raise AssetMissing('manifest_tcg not found in the active LocalData group')
        self.path = resource
        raw, self.source_digest = read_table_snapshot(resource)
        try:
            self.data = _cache.read(raw, decode)
            self._resources = DependencyIndex(self.data)
        except (ValueError, TypeError, KeyError) as exc:
            raise VHError('Invalid local game catalog; no changes were written.') from exc

    def __contains__(self, name):
        return name in self._resources.index

    def names(self):
        """Return an ordered snapshot, safe to iterate during edits."""
        return tuple(self._resources.index)

    def deps(self, name):
        return self._resources.dependencies(name)

    def set(self, name, deps):
        if not isinstance(name, str) or not name or isinstance(deps, (str, bytes)):
            raise VHError('Invalid catalog resource or dependency list')
        values = list(deps)
        if any(not isinstance(item, str) or not item for item in values):
            raise VHError('Catalog dependencies must be nonempty resource names')
        return self._resources.assign(name, values)

    def remove(self, name):
        self._resources.discard(name)

    def missing(self, name):
        dependencies = self.deps(name) or ()
        return [resource for resource in dependencies if not self.game.find_logical(resource)]

    def save(self, ctx):
        payload = encode(self.data)
        self.source_digest = persist_table_snapshot(
            ctx, self.path, self.source_digest, payload)

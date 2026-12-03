"""In-memory record editing with explicit keys and neutral schema defaults."""
from copy import deepcopy


def default_for(value):
    if isinstance(value, dict):
        return {k: default_for(v) for k, v in value.items()}
    if isinstance(value, list):
        return []
    if isinstance(value, (bool, int, float, str)):
        return type(value)()
    return deepcopy(value)


def conform(record, schema):
    if not schema:
        return deepcopy(record)
    return {k: deepcopy(record[k]) if k in record else default_for(v) for k, v in schema.items()}


class Registry:
    def __init__(self, records, keys):
        if not isinstance(records, list) or any(not isinstance(r, dict) for r in records):
            raise ValueError('Registry must be a list of records')
        self.records = records
        self.keys = tuple(keys)

    def signature(self, record):
        return tuple(record.get(k) for k in self.keys)

    def matching(self, key, value):
        return [r for r in self.records if r.get(key) == value]

    def add_unique(self, record):
        if any(self.signature(r) == self.signature(record) for r in self.records):
            return False
        self.records.append(deepcopy(record))
        return True

    def remove(self, predicate):
        removed, kept = [], []
        for r in self.records:
            (removed if predicate(r) else kept).append(r)
        self.records[:] = kept
        return removed

    def append_conforming(self, records):
        schema = self.records[0] if self.records else None
        self.records.extend([conform(r, schema) for r in records])

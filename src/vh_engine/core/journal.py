"""VH operation history adapter. Preserves the established on-disk schema."""
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path
import re
import math
from typing import Any
import shutil
import time
import uuid

from vh_engine.errors import VHError
from vh_engine.studio.services import JsonList, backup_name, replace_copy


from vh_engine.installation.settings import history_home as home_dir


def _new_operation_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class Record:
    """Mutable operation state; JSON field names are the compatibility contract."""
    op: str
    card: int
    id: str = field(default_factory=_new_operation_id)
    time: float = field(default_factory=time.time)

    # Resource ownership and backup mapping.
    created: list[str] = field(default_factory=list)
    modified: dict[str, str] = field(default_factory=dict)
    catalog: dict[str, Any] = field(default_factory=dict)

    # Card registration and effect changes.
    cutin_mrks: list[int] = field(default_factory=list)
    runfx_added: list[dict[str, Any]] = field(default_factory=list)
    runfx_removed: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


def _component(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+', value) or value in ('.', '..'):
        raise VHError('Unsafe history or backup identifier')
    return value


def _validate_record(record):
    _component(record.id)
    if not isinstance(record.op, str) or not record.op.strip():
        raise VHError('Invalid operation name')
    if type(record.card) is not int:
        raise VHError('Invalid card identifier')
    if type(record.time) not in (int, float) or not math.isfinite(record.time):
        raise VHError('Invalid operation timestamp')
    for name in ('created', 'cutin_mrks', 'runfx_added', 'runfx_removed'):
        if not isinstance(getattr(record, name), list):
            raise VHError(f'Invalid history list: {name}')
    for name in ('modified', 'catalog', 'meta'):
        if not isinstance(getattr(record, name), dict):
            raise VHError(f'Invalid history mapping: {name}')
    for backup in record.modified.values():
        _component(backup)


class HistoryCodec:
    """Validate a full history snapshot before any persistence operation.

    Preserve the existing array-of-objects wire format and older operation names.
    A missing identity cannot be repaired safely because it names a backup folder.
    """
    keys = frozenset(item.name for item in fields(Record))

    @staticmethod
    def checked(records):
        result = []
        seen = set()
        for record in records:
            _validate_record(record)
            if record.id in seen:
                raise VHError(f'Duplicate operation identifier: {record.id}')
            seen.add(record.id)
            result.append(record)
        return result

    @classmethod
    def decode(cls, rows):
        def records():
            for row in rows:
                if not isinstance(row, dict) or 'id' not in row or 'time' not in row:
                    raise VHError('History entry lacks a persistent identity or timestamp')
                values = {key: row[key] for key in cls.keys.intersection(row)}
                if values.get('op') == 'cutin.mdpro3':
                    values['op'] = 'cutin.spine'
                yield Record(**values)
        return cls.checked(records())

    @classmethod
    def encode(cls, records):
        return [asdict(record) for record in cls.checked(records)]


class Journal:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.file = self.folder / 'journal.json'
        self.backups = self.folder / 'backups'
        self._store = JsonList(self.file)

    @classmethod
    def for_game(cls, game):
        # History namespaces must never escape the configured history directory.
        namespace = _component(game.install_id)
        return cls(home_dir().joinpath(namespace))

    def load(self):
        try:
            return HistoryCodec.decode(self._store.read())
        except (ValueError, TypeError) as exc:
            raise VHError(f'Invalid operation history: {self.file}. Preserve the file for recovery.') from exc

    def _save(self, records):
        self._store.write(HistoryCodec.encode(records))

    def commit(self, rec):
        _validate_record(rec)
        with self._store.exclusive():
            records = self.load()
            if any(item.id == rec.id for item in records):
                raise VHError('Operation identifier already recorded')
            self._save([*records, rec])

    def update(self, changed):
        replacements = {record.id: record for record in HistoryCodec.checked(changed)}
        with self._store.exclusive():
            self._save(replacements.get(record.id, record) for record in self.load())

    def drop(self, ids):
        targets = {_component(item) for item in ids}
        with self._store.exclusive():
            records = self.load()
            removed = {record.id for record in records if record.id in targets}
            self._save(record for record in records if record.id not in targets)
            for item in removed:
                shutil.rmtree(self.backups / item, ignore_errors=True)

    def for_card(self, card, ops=None):
        return [record for record in self.load() if record.card == card and
                (ops is None or record.op in ops)]

    def backup(self, rec, src, rel, dry_run=False):
        if rel in rec.modified:
            return
        name = backup_name(rel)
        target = self.backups / _component(rec.id) / name
        if not dry_run:
            if target.exists():
                raise VHError('Backup already exists; refusing to overwrite it')
            replace_copy(src, target)
        rec.modified[rel] = name

    def backup_path(self, rec, rel):
        return self.backups / _component(rec.id) / _component(rec.modified[rel])

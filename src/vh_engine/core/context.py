"""Compatibility adapter for existing operation callers."""
import logging
from pathlib import Path
from vh_engine.studio.services import replace_bytes, replace_copy
from vh_engine.core.game import Game, ensure_closed
from vh_engine.core.journal import Journal

_logger = logging.getLogger('vh_engine')
atomic_write = replace_bytes


class Ctx:
    def __init__(self, game, dry_run=False, journal=None, check_running=True):
        self.game = game
        self.dry_run = dry_run
        self.journal = Journal.for_game(game) if journal is None else journal
        self.check_running = check_running

    @classmethod
    def open(cls, game_dir=None, dry_run=False):
        return cls(Game.detect(game_dir), dry_run)

    def guard(self):
        if self.dry_run:
            return
        from vh_engine.installation.settings import read_only
        from vh_engine.errors import VHError
        if read_only():
            raise VHError('VH is in read-only mode; writes are disabled')
        if self.check_running:
            ensure_closed()
        from vh_engine.history.crash_recovery import guard
        guard(self)

    def _show(self, location):
        try:
            return self.game.rel(location)
        except ValueError:
            return str(location)

    def write(self, path, data):
        if self.dry_run:
            _logger.info('[dry-run] write %s (%d bytes)', self._show(path), len(data))
        else:
            replace_bytes(path, data)

    def copy(self, src, dst):
        if self.dry_run:
            _logger.info('[dry-run] copy %s -> %s', self._show(src), self._show(dst))
        else:
            replace_copy(src, dst)

    def delete(self, path):
        if self.dry_run:
            _logger.info('[dry-run] delete %s', self._show(path))
        else:
            from vh_engine.history.crash_recovery import record_intent
            record_intent(path)
            Path(path).unlink(missing_ok=True)

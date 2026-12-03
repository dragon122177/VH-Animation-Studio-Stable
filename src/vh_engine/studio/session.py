"""Presentation state for VH tasks, independent of Qt and game writes."""
from dataclasses import dataclass
from html import escape
from math import isfinite
import logging


def clock(seconds):
    total = max(0, int(seconds)) if isfinite(seconds) else 0
    minutes, remainder = divmod(total, 60)
    return f'{minutes}:{remainder:02d}'


@dataclass
class TaskStatus:
    title: str
    started: float
    stage_started: float
    stage: str = 'starting…'
    current: int = 0
    total: int = 0

    @classmethod
    def begin(cls, title, now):
        return cls(title, now, now)

    def update(self, stage, current, total, now):
        if stage != self.stage or total != self.total or current < self.current:
            self.stage_started = now
        self.stage = str(stage)
        self.total = max(0, total) if current >= 0 else 0
        self.current = max(0, min(current, self.total))
        return self.current, self.total

    def labels(self, now):
        elapsed = f'elapsed {clock(now - self.started)}'
        if 0 < self.current < self.total:
            estimate = max(0, now - self.stage_started) * (self.total - self.current) / self.current
            if estimate >= 2:
                elapsed = f'this step ~{clock(estimate)} left  ·  {elapsed}'
        return f'⏳ {self.title} — {self.stage}', elapsed

    def finished(self, ok, now):
        duration = clock(now - self.started)
        return f'{"✔" if ok else "✖"} {self.title} — {"done" if ok else "failed"}', f'took {duration}', duration


class RequestEpoch:
    """Latest request wins, including repeated requests against the same game."""
    def __init__(self):
        self.sequence = 0

    def advance(self):
        self.sequence += 1
        return self.sequence

    def accepts(self, token):
        return token == self.sequence


def log_markup(text, level, stamp):
    palette = '#e05050' if level >= logging.ERROR else '#e0a030' if level >= logging.WARNING else '#c8c8c8'
    return f'<span style="color:#5c636d">{escape(str(stamp))}</span> <span style="color:{palette}">{escape(str(text))}</span>'


def selected_card(table, rows):
    index = table.currentRow()
    return rows[index] if 0 <= index < len(rows) else None


def filter_table(table, query):
    needle = str(query).casefold().strip()
    for row in range(table.rowCount()):
        cells = [table.item(row, col) for col in range(table.columnCount())]
        searchable = ' '.join(cell.text() for cell in cells if cell is not None).casefold()
        table.setRowHidden(row, needle not in searchable)


def connect_activity(bridge, logger, subscribe, on_line, on_progress):
    """Attach after widgets exist; release logging and progress as one subscription."""
    sink = bridge.sink
    sink.line.connect(on_line)
    try:
        sink.progress.connect(on_progress)
    except BaseException:
        sink.line.disconnect(on_line)
        raise
    try:
        unsubscribe = subscribe(bridge.on_progress)
    except BaseException:
        sink.progress.disconnect(on_progress)
        sink.line.disconnect(on_line)
        raise
    try:
        logger.addHandler(bridge)
    except BaseException:
        unsubscribe()
        sink.progress.disconnect(on_progress)
        sink.line.disconnect(on_line)
        raise
    attached = True

    def detach():
        nonlocal attached
        if not attached:
            return
        attached = False
        try:
            unsubscribe()
        finally:
            logger.removeHandler(bridge)
            for signal, callback in ((sink.line, on_line), (sink.progress, on_progress)):
                try:
                    signal.disconnect(callback)
                except (RuntimeError, TypeError):
                    pass
    return detach

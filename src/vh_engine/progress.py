"""Compatibility adapter for operation progress reporting."""
import logging
from vh_engine.studio.services import EventBus

_log = logging.getLogger('vh_engine')
_bus = EventBus(_log)
listen = _bus.subscribe


def step(text, *args):
    message = text % args if args else text
    _log.info('%s', message)
    _bus.publish(message, None, None)


def tick(text, i, n):
    _bus.publish(text, i, n)

"""VH configuration and explicit data-directory selection."""
import os
import json
from pathlib import Path

_SETTINGS = frozenset(('VH_GAME', 'VH_HOME', 'VH_ESRGAN', 'VH_READONLY'))


def setting(name):
    if name not in _SETTINGS:
        raise ValueError(f'Unknown VH setting: {name}')
    value = os.environ.get(name)
    if value is not None:
        return value or None
    config = Path(__file__).resolve().parents[3] / '.vh-local-settings.json'
    if config.is_file():
        data = json.loads(config.read_text(encoding='utf-8'))
        value = data.get(name)
        if isinstance(value, str):
            return value or None
    return None


def read_only():
    return (setting('VH_READONLY') or '').strip().casefold() not in ('', '0', 'false', 'no', 'off')


def history_home():
    explicit = setting('VH_HOME')
    if explicit:
        return Path(explicit).expanduser()
    root = Path(__file__).resolve().parents[3]
    if (root / 'VH-PORTABLE').is_file():
        return root / 'data'
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'VH'

"""Compatibility adapter for the VH local card mapping; no embedded list."""
from vh_engine.core.journal import home_dir
from vh_engine.installation.cardmap import read_index


def load_passcodes():
    return read_index(home_dir() / 'vh-cardinfo.json')

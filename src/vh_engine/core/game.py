"""VH local installation discovery and resource path boundary.

No remote catalog is used. Existing installation IDs remain compatible with
local history and media libraries.
"""
from pathlib import Path, PureWindowsPath
import hashlib
import os
import re
import subprocess
import csv
import io
from vh_engine.installation.resources import DirectoryCounts
from vh_engine.installation.settings import setting
from vh_engine.core.crc import get_crc
from vh_engine.errors import GameNotFound, GameRunning, VHError

GAME_DIR_NAME = 'Yu-Gi-Oh!  Master Duel'
EXE = 'masterduel.exe'
_counts = DirectoryCounts()


def steam_roots():
    candidates = []
    try:
        import winreg
    except ImportError:
        winreg = None
    if winreg:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for location in (r'Software\Valve\Steam', r'Software\WOW6432Node\Valve\Steam'):
                try:
                    with winreg.OpenKey(hive, location) as key:
                        for name in ('SteamPath', 'InstallPath'):
                            try:
                                value = winreg.QueryValueEx(key, name)[0]
                                if value:
                                    candidates.append(Path(value))
                            except OSError:
                                continue
                except OSError:
                    continue
    for var in ('ProgramFiles(x86)', 'ProgramFiles'):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]) / 'Steam')
    if os.name == 'nt':
        candidates.append(Path(r'C:\Program Files (x86)\Steam'))
    elif os.name == 'posix':
        candidates.extend((Path.home()/'.steam/steam', Path.home()/'.local/share/Steam'))
    return candidates


def steam_libraries(roots=None):
    """Read modern VDF path entries plus old numbered library entries."""
    seen = set()
    for root in steam_roots() if roots is None else roots:
        root = Path(root)
        locations = [root]
        try:
            text = (root/'steamapps/libraryfolders.vdf').read_text(encoding='utf-8-sig', errors='replace')
            for key, value in re.findall(r'"([^"\n]+)"\s+"((?:\\.|[^"\\])*)"', text):
                if key.casefold() == 'path' or (key.isdecimal() and ('/' in value or '\\' in value)):
                    locations.append(Path(value.replace('\\\\','\\')))
        except OSError:
            pass
        for location in locations:
            resolved = location.resolve()
            identity = os.path.normcase(str(resolved))
            if identity not in seen:
                seen.add(identity)
                yield resolved


def detect_game_dir(override=None):
    explicit = override or setting('VH_GAME')
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if (path/'LocalData').is_dir():
            return path
        raise GameNotFound(f'No LocalData in selected installation: {path}')
    for library in steam_libraries():
        for name in (GAME_DIR_NAME, 'Yu-Gi-Oh! Master Duel'):
            candidate = library/'steamapps/common'/name
            if (candidate/'LocalData').is_dir():
                return candidate
    raise GameNotFound('Master Duel not found. Select its installation folder or set VH_GAME.')


def confined(root, relative):
    root = Path(root).resolve()
    text = os.fspath(relative)
    windows = PureWindowsPath(text)
    if not text or windows.drive or windows.root or any(c in ('..','.') or ':' in c for c in windows.parts):
        raise VHError(f'Invalid resource path: {text}')
    path = root.joinpath(*windows.parts).resolve()
    if path == root or not path.is_relative_to(root):
        raise VHError(f'Resource path outside the local game data: {text}')
    return path


class Game:
    def __init__(self, game_dir):
        self.dir = Path(game_dir).resolve()
        self.localdata = self.dir/'LocalData'
        self.root = self._active_root()

    def _active_root(self, fresh=False):
        try:
            root = _counts.active_root(self.localdata, fresh=fresh).resolve()
        except (FileNotFoundError, OSError) as exc:
            raise GameNotFound(f'No usable LocalData group in {self.localdata}') from exc
        if not root.is_relative_to(self.localdata.resolve()):
            raise GameNotFound('Resource group points outside LocalData')
        return root

    @classmethod
    def detect(cls, override=None):
        return cls(detect_game_dir(override))

    @property
    def group(self):
        return self.root.parent.name

    @property
    def install_id(self):
        # Preserve existing history identity, including on case-sensitive systems.
        return hashlib.sha1(str(self.dir).lower().encode()).hexdigest()[:12]

    def path_for(self, h):
        if not isinstance(h,str) or not re.fullmatch(r'[0-9a-fA-F]{8}', h):
            raise VHError(f'Invalid resource ID: {h!r}')
        return self.abs(h[:2]+'/'+h)

    def find(self, h):
        candidate = self.path_for(h)
        return candidate if candidate.is_file() else None

    def find_logical(self, logical):
        return self.find(get_crc(logical))
    def rel(self, path):
        return Path(path).resolve().relative_to(self.root).as_posix()
    def abs(self, rel):
        return confined(self.root, rel)


def running_from_tasklist(output):
    for row in csv.reader(io.StringIO(output)):
        if row and row[0].strip().casefold() == EXE:
            return True
    return False


def is_running():
    if os.name != 'nt':
        return False
    try:
        result = subprocess.run(['tasklist','/FI',f'IMAGENAME eq {EXE}','/FO','CSV','/NH'],
                                capture_output=True,text=True,errors='replace',timeout=10,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GameRunning('Cannot verify that Master Duel is closed; writes blocked.') from exc
    if result.returncode != 0 or not result.stdout.strip():
        raise GameRunning('Cannot verify that Master Duel is closed; writes blocked.')
    return running_from_tasklist(result.stdout)


def ensure_closed():
    if not is_running():
        return
    raise GameRunning('Master Duel is running. Close it completely first.')

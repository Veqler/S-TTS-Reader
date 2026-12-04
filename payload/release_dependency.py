"""Read-only checks for the separately installed TW3SE dependency.

Never download, configure, execute, own or remove any TW3SE file.
"""
from pathlib import Path
import hashlib
import re
try:
    import tw3se_adapter as adapter  # Installed standalone copy of the canonical adapter.
except ModuleNotFoundError as exc:
    if exc.name != 'tw3se_adapter': raise
    from experiments.book_panel import tw3se_adapter as adapter

TW3SE_URL = 'https://www.nexusmods.com/witcher3/mods/13837'
GAME_VERSION = (5, 0, 16, 41566)
GAME_502_VERSION = (5, 0, 17, 31492)
GAME_502_SHA256 = '6d0d60127b4fdd9b06d7f4027350bcb2386c1d4b3369424bb41b5510ed5fa534'
MIN_TW3SE_502 = (1, 4, 3)
GAME_SHA256 = '05948d7238e1c9620a1cb9b3125520f1c143ce04a8e5718a3735120c37d7bae0'
TW3SE_FILES = ('bin/x64_dx12/dinput8.dll', 'bin/x64_dx12/tw3se/tw3se.dll')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def external_path(name):
    return name in ('bin/x64_dx12/dinput8.dll', 'bin/x64_dx12/!tw3se.asi') or name.startswith('bin/x64_dx12/tw3se/')


def inspect_dependency(game, *, verify_executable=True):
    game = Path(game)
    try:
        dependency = adapter.inspect_installation(game)
    except (OSError,ValueError) as exc:
        raise ValueError(str(exc)+' Install TW3SE separately from '+TW3SE_URL+
                         '. No TW3SE files were changed.') from exc
    if verify_executable:
        fingerprint = digest(game / 'bin/x64_dx12/witcher3.exe')
        if fingerprint not in (GAME_SHA256, GAME_502_SHA256):
            raise ValueError('Game binary is outside this release. DX12 binaries accepted: '
                             '5.0.16.41566 and 5.0.17.31492. No files changed.')
        if fingerprint == GAME_502_SHA256:
            if adapter.parse_version(dependency['version']) < MIN_TW3SE_502:
                raise ValueError('Game patch 5.02 requires TW3SE 1.4.3 or newer; installed: '
                                 + dependency['version'] + '. ' + TW3SE_URL)
    config = game/'bin/x64_dx12/tw3se/tw3se.config'
    settings = {}
    if config.exists():
        for line in config.read_text(encoding='utf-8-sig').splitlines():
            line = line.split('#', 1)[0].strip()
            if not line or '=' not in line:
                continue
            key, value = line.split('=', 1)
            settings[key.strip().lower()] = value.strip()
    if settings.get('natives', 'on').lower() not in ('on', 'true', '1', 'yes'):
        raise ValueError('TW3SE native functions are disabled (natives = off). Enable them using '
                         'TW3SE instructions before using this reader. Its configuration was not changed. '+TW3SE_URL)
    pipe = settings.get('pipe', 'tw3se')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', pipe):
        raise ValueError('TW3SE pipe name is not supported by this reader. Configuration was preserved.')
    if adapter.parse_version(dependency['version']) < (1,3,1):
        dependency['warnings'].append('Automatic start needs the process API reviewed in TW3SE 1.3.1. '
                                      'Core reader compatibility remains >=1.1.0; START_READER.cmd is retained.')
    if settings.get('safe_mode','off').lower() in ('on','true','1','yes'):
        dependency['warnings'].append('TW3SE safe_mode disables Lua autostart. Its setting was preserved; manual reader start remains available.')
    return dict(dependency, pipe=pipe, source=TW3SE_URL, externally_managed=True)

"""Conservative offline installer for a staged TTS Reader payload.

The payload contains the portable reader and eight accepted UI mod folders.
Optional, explicitly manifested runtime files may accompany local candidates.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid
import sys
import time
from release_dependency import inspect_dependency, external_path
from release_autostart import INIT, CONFIG, OWN_RUNTIME, launch_config

# Numeric VS_FIXEDFILEINFO, verified against the currently tested 5.01 executable.
VERIFIED_GAME_VERSIONS = {(5, 0, 16, 41566)}

MODS = (
    'modW3TTSTW3SEPanel', 'modW3TTSTW3SEBestiary',
    'modW3TTSTW3SEGlossaryBooks', 'modW3TTSTW3SEGlossaryCharacters',
    'modW3TTSTW3SETutorials', 'modW3TTSSearchCrafting',
    'modW3TTSSearchAlchemy', 'modW3TTSSearchInventory',
)

# Runtime state and user settings are not installed program code.
USER_SETTINGS = {'config.json', 'hotkeys.json'}
USER_DATA_MARKER = '.reader-user-data.json'


def safe_relative(name: str) -> str:
    if (not isinstance(name, str) or not name or '\\' in name or ':' in name
            or name.startswith('/') or any(p in ('', '.', '..') for p in name.split('/'))):
        raise ValueError('unsafe manifest path')
    return name


def runtime_path(name: str) -> str:
    safe_relative(name)
    if not (name == 'bin/x64_dx12/dinput8.dll'
            or name.startswith('bin/x64_dx12/tw3se/')
            or name in OWN_RUNTIME):
        raise ValueError('unapproved runtime target')
    return name


def assert_regular_path(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
            raise ValueError(f'linked path refused: {part}')


def preserved_reader_files(app: Path, receipt: dict) -> set[str]:
    actual = files(app)
    actual.pop('install-receipt.json', None)
    expected = receipt['reader']
    for name in expected: safe_relative(name)
    preserved = {name for name in actual if name.startswith('work/')}
    for name in USER_SETTINGS:
        if name in actual and (actual[name] != expected.get(name)
                               or name in receipt.get('preserved_settings', [])):
            preserved.add(name)
    for name in set(actual) | set(expected):
        if name in preserved:
            continue
        if actual.get(name) != expected.get(name):
            raise ValueError(f'reader changed after installation; preserved: {name}')
    return preserved


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def files(root: Path) -> dict[str, str]:
    assert_regular_path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f'missing or linked folder: {root}')
    result = {}
    for path in root.rglob('*'):
        if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
            raise ValueError(f'linked file refused: {path}')
        if path.is_file():
            result[path.relative_to(root).as_posix()] = digest(path)
    return result


def verify_payload(payload: Path) -> dict:
    if payload.is_symlink():
        raise ValueError('linked payload folder refused')
    data = json.loads((payload / 'release-manifest.json').read_text(encoding='utf-8'))
    if not {'mods', 'reader'} <= set(data) <= {'mods', 'reader', 'game_files', 'version'} or set(data['mods']) != set(MODS):
        raise ValueError('release manifest does not contain exactly eight expected UI mods')
    for mapping in [data['reader'], *data['mods'].values()]:
        for name in mapping: safe_relative(name)
    for name, sha in data.get('game_files', {}).items():
        if external_path(name):
            raise ValueError('TW3SE must be external; vendor files are forbidden in this payload')
        runtime_path(name)
        if digest(payload / 'game' / name) != sha:
            raise ValueError('runtime payload hash mismatch: ' + name)
    if (payload / 'game').exists() and files(payload / 'game') != data.get('game_files', {}):
        raise ValueError('unexpected runtime payload file')
    for name in MODS:
        if files(payload / 'mods' / name) != data['mods'][name]:
            raise ValueError(f'mod payload hash mismatch: {name}')
    if files(payload / 'reader') != data['reader']:
        raise ValueError('reader payload hash mismatch')
    if any(name.startswith('work/') or name in
           {USER_DATA_MARKER, 'install-receipt.json', 'release_installer.py', 'UNINSTALL.cmd'}
           for name in data['reader']):
        raise ValueError('reader payload contains reserved installation or user data paths')
    return data


def runtime_payload(data: dict, app: Path):
    bundled=dict(data.get('game_files',{}));generated={}
    if INIT in bundled:
        generated[CONFIG]=launch_config(app)
        bundled[CONFIG]=hashlib.sha256(generated[CONFIG]).hexdigest()
    return bundled,generated


def default_app(game: Path) -> Path:
    return game/'Mods/modSTTSRuntime/reader'


def reinstall_user_data(payload: Path, game: Path, app: Path, require_tw3se: bool) -> None:
    """Reinstall after our uninstall, retaining settings and WAV without copying WAV.

    The sibling backup survives an abrupt process termination for recovery.
    Ordinary exceptions restore the original data folder byte for byte.
    """
    runtime, _ = runtime_payload(verify_payload(payload), app)
    runtime_added = [name for name in runtime if not (game / name).exists()]
    marker = json.loads((app / USER_DATA_MARKER).read_text(encoding='utf-8'))
    actual = files(app)
    if (marker != {'game': str(game), 'status': 'user-data-only'} or
            any(name not in USER_SETTINGS | {USER_DATA_MARKER}
                and not name.startswith('work/') for name in actual)):
        raise ValueError('unrecognized remaining user data; no files changed')
    backup = safe_owned_target(app.with_name(app.name + '.userdata-' + uuid.uuid4().hex), app.parent)
    app.rename(backup)
    try:
        install(payload, game, app, require_tw3se=require_tw3se)
        settings = [name for name in USER_SETTINGS if (backup / name).is_file()]
        for name in settings:
            shutil.copy2(backup / name, app / name)
        if (backup / 'work').exists():
            (backup / 'work').rename(app / 'work')
        receipt_path = app / 'install-receipt.json'
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        receipt['preserved_settings'] = settings
        receipt['reader'] = files(app)
        receipt['reader'].pop('install-receipt.json', None)
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except BaseException:
        expected_mods = verify_payload(payload)['mods']
        present = [game / 'Mods' / name for name in MODS if (game / 'Mods' / name).exists()]
        if any(files(path) != expected_mods[path.name] for path in present):
            raise RuntimeError(f'reinstall rollback stopped on changed mod; user data saved in {backup}')
        for path in present:
            shutil.rmtree(safe_owned_target(path, game / 'Mods'))
        for name in runtime_added:
            target=game/runtime_path(name);assert_regular_path(target)
            if target.exists():
                if digest(target)!=runtime[name]:raise RuntimeError('reinstall rollback requires runtime review; backup retained')
                target.unlink()
        if (app / 'work').exists() and not (backup / 'work').exists():
            (app / 'work').rename(backup / 'work')
        if app.exists():
            shutil.rmtree(safe_owned_target(app, app.parent))
        backup.rename(app)
        raise
    shutil.rmtree(safe_owned_target(backup, app.parent))


def check_game(game: Path, require_tw3se: bool = True) -> None:
    if game.is_symlink() or not (game / 'bin/x64_dx12/witcher3.exe').is_file():
        raise ValueError('select the Witcher 3 folder containing bin and content')
    if require_tw3se:
        if game_version(game / 'bin/x64_dx12/witcher3.exe') not in VERIFIED_GAME_VERSIONS:
            raise ValueError('game executable version has not been verified with this release')
        dependency = inspect_dependency(game)
        for warning in dependency.get('warnings', []):
            print('S+TTS Reader compatibility: '+warning,flush=True)


def game_running() -> bool:
    result = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'],
                            capture_output=True, text=True, check=True)
    return any(line.lower().lstrip().startswith(('"witcher3.exe",', '"witcher3_dx12.exe",'))
               for line in result.stdout.splitlines())


def safe_owned_target(target: Path, parent: Path) -> Path:
    assert_regular_path(target)
    parent = parent.resolve()
    if target.is_symlink() or target.resolve().parent != parent:
        raise ValueError(f'unsafe install target: {target}')
    return target


def game_transaction_folder(game: Path, kind: str) -> Path:
    # Game resources must stay on the game's volume during atomic moves.
    parent=game/'STTS-Backups'
    assert_regular_path(parent)
    target=safe_owned_target(parent/(kind+'-'+uuid.uuid4().hex),parent)
    target.mkdir(parents=True)
    return target


def game_version(exe: Path) -> tuple[int, int, int, int]:
    version = ctypes.WinDLL('version')
    version.GetFileVersionInfoSizeW.argtypes = (ctypes.c_wchar_p, ctypes.c_void_p)
    version.GetFileVersionInfoW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32,
                                           ctypes.c_uint32, ctypes.c_void_p)
    version.VerQueryValueW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p,
                                      ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32))
    size = version.GetFileVersionInfoSizeW(str(exe), None)
    if not size:
        raise ValueError('game executable has no version metadata')
    data = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(str(exe), 0, size, data):
        raise ValueError('cannot read game executable version')
    pointer, length = ctypes.c_void_p(), ctypes.c_uint32()
    if not version.VerQueryValueW(data, '\\', ctypes.byref(pointer), ctypes.byref(length)):
        raise ValueError('cannot query game executable version')
    words = (ctypes.c_uint32 * 4).from_address(pointer.value)
    return words[2] >> 16, words[2] & 0xffff, words[3] >> 16, words[3] & 0xffff


def install(payload: Path, game: Path, app: Path, *, require_tw3se: bool = True) -> None:
    payload, game, app = payload.resolve(), game.resolve(), app.absolute()
    data = verify_payload(payload)
    bundled, generated = runtime_payload(data, app)
    check_game(game, require_tw3se)
    if game_running():
        raise RuntimeError('close Witcher 3 before installation; no files changed')
    if reader_running(app): raise RuntimeError('close S+TTS Reader before installation; no files changed')
    if (game / 'Mods').is_symlink():
        raise ValueError('linked Mods folder refused')
    app = safe_owned_target(app, app.parent)
    if ((app.is_relative_to(game) and app.resolve()!=default_app(game).resolve())
            or game.is_relative_to(app) or app.is_relative_to(payload) or payload.is_relative_to(app)):
        raise ValueError('application, game and payload folders must not overlap')
    runtime_targets = []
    for name, sha in bundled.items():
        target = game / runtime_path(name)
        assert_regular_path(target)
        if target.exists() and (not target.is_file() or digest(target) != sha):
            # Only our receipted helper may change during a recognized upgrade.
            receipt_path = app/'install-receipt.json'
            previous = json.loads(receipt_path.read_text(encoding='utf-8')) if receipt_path.is_file() else {}
            if not (name in OWN_RUNTIME
                    and target.is_file() and previous.get('game') == str(game)
                    and previous.get('status') == 'installed'
                    and name in previous.get('added_game_files', [])
                    and previous.get('game_files', {}).get(name) == digest(target)):
                raise FileExistsError('different existing runtime file; preserved: ' + name)
        if not target.exists(): runtime_targets.append(name)
    for name in MODS:
        safe_owned_target(game / 'Mods' / name, game / 'Mods')
    existing = app.exists() or any((game / 'Mods' / name).exists() for name in MODS)
    if existing:
        if ((app / USER_DATA_MARKER).is_file()
                and not any((game / 'Mods' / name).exists() for name in MODS)):
            reinstall_user_data(payload, game, app, require_tw3se)
            return
        receipt_path = app / 'install-receipt.json'
        if receipt_path.is_file():
            receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
            if (receipt.get('game') == str(game) and receipt.get('status') == 'installed'
                    and receipt.get('mods') == data['mods']
                    and receipt.get('payload_reader') == data['reader']
                    and receipt.get('game_files', {}) == bundled
                    and all(files(game / 'Mods' / name) == data['mods'][name]
                            for name in MODS)):
                preserved_reader_files(app, receipt)
                print('same version already installed; no files changed')
                return
            if receipt.get('game') == str(game) and receipt.get('status') == 'installed':
                upgrade(payload, game, app, receipt, require_tw3se)
                return
        raise FileExistsError('existing installation differs or is incomplete; no files changed')
    (game / 'Mods').mkdir(exist_ok=True)
    app.parent.mkdir(parents=True, exist_ok=True)
    created = []
    added_runtime = []
    try:
        created.append(app)
        shutil.copytree(payload / 'reader', app)
        for name in MODS:
            target = game / 'Mods' / name
            created.append(target)
            shutil.copytree(payload / 'mods' / name, target)
            if files(target) != data['mods'][name]:
                raise ValueError(f'installed hash mismatch: {name}')
        if files(app) != data['reader']:
            raise ValueError('installed reader hash mismatch')
        for name in runtime_targets:
            target = game / name
            target.parent.mkdir(parents=True, exist_ok=True)
            added_runtime.append(target)
            if name in generated:target.write_bytes(generated[name])
            else:shutil.copy2(payload / 'game' / name, target)
            if digest(target) != bundled[name]: raise ValueError('installed runtime mismatch')
        shutil.copy2(Path(__file__), app / 'release_installer.py')
        (app / 'UNINSTALL.cmd').write_text(
            '@echo off\r\nsetlocal\r\ncd /d "%TEMP%"\r\n'
            'set PYTHONDONTWRITEBYTECODE=1\r\n'
            '"%~dp0runtime\\python.exe" "%~dp0release_installer.py" uninstall --app "%~dp0."\r\n'
            'if errorlevel 1 pause\r\n', encoding='utf-8', newline='')
        hotkeys = app / 'hotkeys.json'
        settings = json.loads(hotkeys.read_text(encoding='utf-8'))
        settings['game_exe_paths'] = [str(game / path) for path in ('bin/x64_dx12/witcher3.exe','bin/x64/witcher3.exe') if (game / path).is_file()]
        hotkeys.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (app / 'installation.json').write_text(json.dumps({'game': str(game)}, ensure_ascii=False), encoding='utf-8')
        receipt = {'game': str(game), 'mods': data['mods'], 'payload_reader': data['reader'],
                   'game_files': bundled, 'added_game_files': runtime_targets, 'version': data.get('version', 'legacy'),
                   'reader': files(app), 'status': 'installed'}
        (app / 'install-receipt.json').write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except BaseException:
        for target in reversed(added_runtime):
            assert_regular_path(target)
            target.unlink(missing_ok=True)
        for target in reversed(created):
            if target.exists():
                parent = app.parent if target == app else game / 'Mods'
                shutil.rmtree(safe_owned_target(target, parent))
        raise


def upgrade(payload: Path, game: Path, app: Path, receipt: dict, require_tw3se: bool) -> None:
    """Recognized previous receipt only; preserve settings/WAV and restore on exception."""
    old_mods = receipt.get('mods', {})
    if not old_mods or not set(old_mods) <= set(MODS):
        raise ValueError('unrecognized previous mod set')
    preserved_reader_files(app, receipt)
    for name in MODS:
        target = game / 'Mods' / name
        if name in old_mods:
            if files(target) != old_mods[name]: raise ValueError('changed previous mod: ' + name)
        elif target.exists(): raise FileExistsError('unknown additional mod: ' + name)
    new = verify_payload(payload)
    new['game_files'], _ = runtime_payload(new, app)
    # Shared runtime is not replaced silently, even during a recognized upgrade.
    changed_runtime = []
    for name, sha in receipt.get('game_files', {}).items():
        if external_path(name):
            continue  # A legacy local receipt never confers ownership of TW3SE.
        runtime_path(name)
        if digest(game / name) != sha:
            raise ValueError('changed owned runtime; preserved: ' + name)
        if new.get('game_files', {}).get(name) != sha:
            if (name not in OWN_RUNTIME
                    or name not in receipt.get('added_game_files', [])
                    or name not in new.get('game_files', {})):
                raise ValueError('shared runtime change requires separate review: ' + name)
            changed_runtime.append(name)
    backup = safe_owned_target(app.with_name(app.name + '.upgrade-' + uuid.uuid4().hex), app.parent)
    backup.mkdir()
    game_backup=game_transaction_folder(game,'upgrade')
    moved = []
    moved_runtime = []
    work_moved = False
    app_moved = False
    try:
        app.rename(backup / 'reader')
        app_moved = True
        for name in old_mods:
            target=game_backup/'Mods'/name;target.parent.mkdir(parents=True,exist_ok=True)
            (game / 'Mods' / name).rename(target)
            moved.append(name)
        for name in changed_runtime:
            target = game_backup/name
            target.parent.mkdir(parents=True,exist_ok=True)
            (game/name).rename(target);moved_runtime.append(name)
        install(payload, game, app, require_tw3se=require_tw3se)
        settings = [name for name in USER_SETTINGS if (backup / 'reader' / name).is_file()]
        for name in settings: shutil.copy2(backup / 'reader' / name, app / name)
        if (backup / 'reader/work').exists():
            (backup / 'reader/work').rename(app / 'work'); work_moved = True
        updated = json.loads((app / 'install-receipt.json').read_text(encoding='utf-8'))
        updated['added_game_files'] = sorted(set(updated.get('added_game_files', [])) |
                                            {n for n in receipt.get('added_game_files', []) if not external_path(n)})
        updated['preserved_settings'] = settings
        updated['upgrade_backup'] = str(backup)
        updated['game_upgrade_backup'] = str(game_backup)
        updated['reader'] = files(app);updated['reader'].pop('install-receipt.json', None)
        (app / 'install-receipt.json').write_text(json.dumps(updated,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (backup / 'recovery.json').write_text(json.dumps({'game':str(game),'app':str(app),'game_backup':str(game_backup),'previous':receipt},ensure_ascii=False,indent=2),encoding='utf-8')
    except BaseException:
        if work_moved: (app / 'work').rename(backup / 'reader/work')
        # All newly created targets were preflighted as absent and remain ours.
        if app_moved and app.exists():
            added = json.loads((app/'install-receipt.json').read_text(encoding='utf-8')).get('added_game_files', [])
            for name in MODS:
                target = game / 'Mods' / name
                if target.exists():
                    if files(target) != new['mods'][name]: raise RuntimeError('upgrade rollback requires review; backup retained')
                    shutil.rmtree(safe_owned_target(target, game / 'Mods'))
            for name in (set(added) - set(receipt.get('added_game_files', []))) | set(moved_runtime):
                target=game/name
                if target.exists() and digest(target)==new['game_files'][name]: target.unlink()
            shutil.rmtree(safe_owned_target(app, app.parent))
        for name in reversed(moved): (game_backup/'Mods'/name).rename(game / 'Mods' / name)
        for name in reversed(moved_runtime): (game_backup/name).rename(game/name)
        shutil.rmtree(safe_owned_target(game_backup,game/'STTS-Backups'))
        if (backup / 'reader').exists(): (backup / 'reader').rename(app)
        (backup/'recovery.json').unlink(missing_ok=True)
        backup.rmdir()
        raise



def migrate_location(payload: Path, game: Path, old_app: Path, app: Path, *, require_tw3se=True) -> None:
    """Recognized AppData receipt -> own in-game reader folder; retain both-volume backups."""
    # Resolve the existing reader first: Windows app virtualization can redirect
    # AppData to LocalCache without resolving its nominal parent the same way.
    payload,game,old_app,app=payload.resolve(),game.resolve(),old_app.resolve(),app.absolute()
    if app.resolve()!=default_app(game).resolve() or old_app==app or app.exists():
        raise ValueError('location migration requires an absent own in-game reader folder')
    safe_owned_target(app,app.parent);safe_owned_target(old_app,old_app.parent)
    if old_app.is_relative_to(game) or old_app.is_relative_to(payload) or payload.is_relative_to(old_app):
        raise ValueError('legacy reader folder overlaps game/payload')
    check_game(game,require_tw3se)
    if game_running() or reader_running(old_app):raise RuntimeError('close game and old reader before migration')
    receipt=json.loads((old_app/'install-receipt.json').read_text(encoding='utf-8'))
    if receipt.get('game')!=str(game) or receipt.get('status')!='installed' or set(receipt.get('mods',{}))!=set(MODS):
        raise ValueError('recognized complete legacy receipt required')
    preserved_reader_files(old_app,receipt)
    for name,wanted in receipt['mods'].items():
        if files(game/'Mods'/name)!=wanted:raise ValueError('changed legacy mod: '+name)
    new=verify_payload(payload);runtime,_=runtime_payload(new,app)
    changed=[]
    for name,wanted in receipt.get('game_files',{}).items():
        if external_path(name):continue
        runtime_path(name)
        if digest(game/name)!=wanted:raise ValueError('changed legacy helper: '+name)
        if runtime.get(name)!=wanted:
            if name not in OWN_RUNTIME or name not in receipt.get('added_game_files',[]) or name not in runtime:
                raise ValueError('unowned runtime migration refused: '+name)
            changed.append(name)
    backup=safe_owned_target(old_app.with_name(old_app.name+'.migration-'+uuid.uuid4().hex),old_app.parent)
    game_backup=game_transaction_folder(game,'location')
    moved=[];moved_runtime=[];old_moved=False;installed=False
    try:
        old_app.rename(backup);old_moved=True
        for name in MODS:
            target=game_backup/'Mods'/name;target.parent.mkdir(parents=True,exist_ok=True)
            (game/'Mods'/name).rename(target);moved.append(name)
        for name in changed:
            target=game_backup/name;target.parent.mkdir(parents=True,exist_ok=True)
            (game/name).rename(target);moved_runtime.append(name)
        install(payload,game,app,require_tw3se=require_tw3se);installed=True
        for name in USER_SETTINGS:
            if (backup/name).is_file():shutil.copy2(backup/name,app/name)
        if (backup/'work').is_dir():shutil.copytree(backup/'work',app/'work')
        updated=json.loads((app/'install-receipt.json').read_text(encoding='utf-8'))
        updated['added_game_files']=sorted(set(updated.get('added_game_files',[]))|
                                           {n for n in receipt.get('added_game_files',[]) if not external_path(n)})
        updated['preserved_settings']=[n for n in USER_SETTINGS if (backup/n).is_file()]
        updated.update(migrated_from=str(old_app),upgrade_backup=str(backup),game_upgrade_backup=str(game_backup))
        updated['reader']=files(app);updated['reader'].pop('install-receipt.json',None)
        (app/'install-receipt.json').write_text(json.dumps(updated,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (game_backup/'recovery.json').write_text(json.dumps({'game':str(game),'old_app':str(old_app),
            'app':str(app),'reader_backup':str(backup),'previous':receipt},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    except BaseException:
        if installed:
            for name in MODS:
                target=game/'Mods'/name
                if files(target)!=new['mods'][name]:raise RuntimeError('migration rollback requires review; backups retained')
                shutil.rmtree(safe_owned_target(target,game/'Mods'))
            previous_runtime=receipt.get('game_files',{})
            for name,wanted in runtime.items():
                if name not in previous_runtime or name in moved_runtime:
                    target=game/name
                    if target.exists():
                        if digest(target)!=wanted:raise RuntimeError('migration runtime changed; backups retained')
                        target.unlink()
            shutil.rmtree(safe_owned_target(app,app.parent))
        for name in reversed(moved_runtime):(game_backup/name).rename(game/name)
        for name in reversed(moved):(game_backup/'Mods'/name).rename(game/'Mods'/name)
        if old_moved:backup.rename(old_app)
        shutil.rmtree(safe_owned_target(game_backup,game/'STTS-Backups'))
        raise


def reader_running(app: Path) -> bool:
    import msvcrt
    lock=app/'work/service.lock'
    if not lock.exists(): return False
    with lock.open('r+b') as stream:
        try: msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        except OSError: return True
        msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
    return False


def cleanup_removed_program(folder: Path, parent: Path) -> None:
    """Only a validated quarantine, after transaction commit; never the game tree."""
    safe_owned_target(folder,parent)
    try: shutil.rmtree(folder)
    except OSError:
        # A self-uninstaller's interpreter/DLLs remain mapped until it exits.
        # Retain recoverable quarantine if asynchronous cleanup cannot finish.
        env=os.environ.copy();env['STTS_REMOVE_PATH']=str(folder);env['STTS_REMOVE_PARENT']=str(parent.resolve())
        command=r'''$p=$env:STTS_REMOVE_PATH;$parent=$env:STTS_REMOVE_PARENT
if([IO.Path]::GetFullPath((Split-Path -Parent $p)) -ne [IO.Path]::GetFullPath($parent)){exit 2}
if(!(Split-Path -Leaf $p).Contains('.uninstall-')){exit 2}
for($i=0;$i -lt 20;$i++){Start-Sleep -Seconds 1;try{Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction Stop;exit 0}catch{}};exit 1'''
        powershell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        subprocess.Popen([str(powershell),'-NoProfile','-NonInteractive','-Command',command],env=env,
                         cwd=parent,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def uninstall(game: Path, app: Path) -> None:
    game, app = game.resolve(), app.absolute()
    if game_running():
        raise RuntimeError('close Witcher 3 before uninstallation; no files changed')
    app = safe_owned_target(app, app.parent)
    if reader_running(app): raise RuntimeError('close S+TTS Reader before uninstallation; no files changed')
    receipt = json.loads((app / 'install-receipt.json').read_text(encoding='utf-8'))
    if receipt['game'] != str(game) or receipt['status'] != 'installed':
        raise ValueError('installation receipt does not match this game')
    owned_mods=receipt['mods']
    if not owned_mods or not set(owned_mods)<=set(MODS):raise ValueError('unknown receipt mod set')
    for name in owned_mods:
        target = game / 'Mods' / name
        if target.resolve().parent != (game / 'Mods').resolve() or files(target) != receipt['mods'][name]:
            raise ValueError(f'mod changed after installation; preserved: {name}')
    preserved = preserved_reader_files(app, receipt)
    runtime=receipt.get('game_files',{})
    owned_game_files = [n for n in receipt.get('added_game_files', []) if not external_path(n)]
    for name in owned_game_files:
        runtime_path(name);assert_regular_path(game/name)
        if digest(game/name)!=runtime[name]:raise ValueError('changed runtime; preserved: '+name)
    quarantine=safe_owned_target(app.with_name(app.name+'.uninstall-'+uuid.uuid4().hex),app.parent)
    quarantine.mkdir();moved=[];moved_files=[];app_moved=False;data_moved=[]
    game_quarantine=game_transaction_folder(game,'uninstall')
    try:
        for name in owned_mods:
            target=game_quarantine/'Mods'/name;target.parent.mkdir(parents=True,exist_ok=True)
            (game/'Mods'/name).rename(target);moved.append(name)
        for name in owned_game_files:
            target=game_quarantine/name;target.parent.mkdir(parents=True,exist_ok=True)
            (game/name).rename(target);moved_files.append(name)
        app.rename(quarantine/'reader');app_moved=True
        if preserved:
            app.mkdir()
            for name in preserved:
                target=app/name;target.parent.mkdir(parents=True,exist_ok=True)
                (quarantine/'reader'/name).rename(target);data_moved.append(name)
            (app/USER_DATA_MARKER).write_text(json.dumps({'game':str(game),'status':'user-data-only'})+'\n',encoding='utf-8')
    except BaseException:
        for name in reversed(data_moved): (app/name).rename(quarantine/'reader'/name)
        if app_moved:
            if app.exists():shutil.rmtree(safe_owned_target(app,app.parent))
            (quarantine/'reader').rename(app)
        for name in reversed(moved_files): (game_quarantine/name).rename(game/name)
        for name in reversed(moved): (game_quarantine/'Mods'/name).rename(game/'Mods'/name)
        shutil.rmtree(safe_owned_target(game_quarantine,game/'STTS-Backups'))
        shutil.rmtree(safe_owned_target(quarantine,app.parent))
        raise
    shutil.rmtree(safe_owned_target(game_quarantine,game/'STTS-Backups'))
    cleanup_removed_program(quarantine,app.parent)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'uninstall'))
    parser.add_argument('--game', type=Path)
    parser.add_argument('--app', type=Path)
    parser.add_argument('--payload', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    if args.app is None and args.action=='uninstall' and (Path(__file__).parent/'install-receipt.json').is_file():
        args.app=Path(__file__).resolve().parent
    if args.game is None and args.action=='uninstall' and args.app is not None:
        args.game=Path(json.loads((args.app/'install-receipt.json').read_text(encoding='utf-8'))['game'])
    if args.game is None:
        candidates=discover_games()
        default=candidates[0] if len(candidates)==1 else None
        entered=input('The Witcher 3 folder (bin/content)'+(f' [{default}]' if default else '')+': ').strip().strip('"')
        args.game=Path(entered) if entered else default
        if args.game is None: parser.error('game folder is required')
    if args.app is None:args.app=default_app(args.game)
    if args.action == 'install':
        local=os.environ.get('LOCALAPPDATA')
        legacy=Path(local)/'Witcher3TTSReader' if local else None
        if (args.app.resolve()==default_app(args.game).resolve() and not args.app.exists()
                and legacy is not None and (legacy/'install-receipt.json').is_file()
                and json.loads((legacy/'install-receipt.json').read_text(encoding='utf-8')).get('game')==str(args.game.resolve())):
            migrate_location(args.payload,args.game,legacy,args.app)
        else:install(args.payload, args.game, args.app)
    else:
        uninstall(args.game, args.app)
    print(f'{args.action} completed')


def discover_games() -> list[Path]:
    """Windows installed-app metadata only; never runs or controls a game client."""
    import winreg
    found=set()
    for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try: parent=winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',0,winreg.KEY_READ|view)
            except OSError: continue
            with parent:
                for i in range(winreg.QueryInfoKey(parent)[0]):
                    try:
                        with winreg.OpenKey(parent,winreg.EnumKey(parent,i)) as key:
                            title=winreg.QueryValueEx(key,'DisplayName')[0].lower()
                            if not ('witcher 3' in title or 'ведьмак 3' in title):continue
                            path=Path(winreg.QueryValueEx(key,'InstallLocation')[0])
                            if (path/'bin/x64_dx12/witcher3.exe').is_file(): found.add(path.resolve())
                    except OSError: continue
    return sorted(found,key=str)


if __name__ == '__main__':
    try: main()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'S+TTS Reader: {exc}',file=sys.stderr);raise SystemExit(1)

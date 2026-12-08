"""Conservative offline installer for a staged TTS Reader payload.

The payload contains the portable reader and eight accepted UI mod folders.
Optional, explicitly manifested runtime files may accompany local candidates.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import json
import math
import re
import tempfile
import os
from pathlib import Path
import shutil
import subprocess
import uuid
import sys
import time
from release_dependency import GAME_VERSION, GAME_502_VERSION, inspect_dependency, external_path
from release_autostart import INIT, CONFIG, OWN_RUNTIME, launch_config

# DX12 file versions admitted to preflight. Runtime verification is separate.
CANDIDATE_GAME_VERSIONS = {GAME_VERSION, GAME_502_VERSION}

MODS = (
    'modW3TTSTW3SEPanel', 'modW3TTSTW3SEBestiary',
    'modW3TTSTW3SEGlossaryBooks', 'modW3TTSTW3SEGlossaryCharacters',
    'modW3TTSTW3SETutorials', 'modW3TTSSearchCrafting',
    'modW3TTSSearchAlchemy', 'modW3TTSSearchInventory',
)

# Runtime state and user settings are not installed program code.
USER_SETTINGS = {'config.json', 'hotkeys.json'}
USER_DATA_MARKER = '.reader-user-data.json'
PACK_LANGUAGES = {
    'ru-en': {'ru', 'en'},
    'fr-de-es': {'fr', 'de', 'es'},
    'cn': {'zh'},
    'pl': {'pl'},
    'it': {'it'},
    'it-pl': {'it', 'pl'},
}
PIPER_LANGUAGES = {'pl': 'zlw', 'it': 'roa'}
VOICE_PREFERENCES = Path('work/voice-preferences.json')
PYTHON_SITE = 'runtime/Lib/site-packages/'
SHERPA_LIB = PYTHON_SITE + 'sherpa_onnx/lib/'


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
        if name in preserved or (name in USER_SETTINGS and name not in actual):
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


def read_user_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
    except (FileNotFoundError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def config_models(config: dict) -> dict:
    models = config.get('models', {})
    return ({'ru': config} if 'model_path' in config else {}) | (
        models if isinstance(models, dict) else {})


def voice_id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_]{1,32}', value) is not None


def piper_phonetic_data(code):
    return ('phondata', 'phontab', 'phonindex', 'intonations',
            f'{code}_dict', f'lang/{PIPER_LANGUAGES[code]}/{code}')


def validate_pack_config(config: dict, files_by_name: dict, pack: str) -> None:
    models = config_models(config)
    language = config.get('language', 'auto')
    if (config.get('engine') != 'silero' or not isinstance(config.get('models', {}), dict)
            or set(models) != PACK_LANGUAGES[pack] or language not in ('auto', *models)
            or config.get('preload_language') not in (None, *models)):
        raise ValueError(f'invalid reader configuration for {pack}')
    runtime = {'bin/ffmpeg.exe', 'runtime/python.exe'}
    sherpa = pack == 'cn' or pack in (*PIPER_LANGUAGES, 'it-pl')
    if not sherpa:
        runtime.update(PYTHON_SITE + name for name in (
            'torch/_C.cp312-win_amd64.pyd', 'torch/lib/torch_cpu.dll', 'torch/lib/torch_python.dll'))
    if not runtime <= files_by_name.keys():
        raise ValueError('language pack is missing required reader runtime files')
    if sherpa:
        native = {'_sherpa_onnx.cp312-win_amd64.pyd', 'onnxruntime.dll',
                  'sherpa-onnx-c-api.dll', 'sherpa-onnx-cxx-api.dll'}
        if not {SHERPA_LIB + component for component in native} <= files_by_name.keys():
            raise ValueError('incomplete Sherpa-ONNX runtime')
    speed = config.get('speed', 1)
    if type(speed) not in (int, float) or not .7 <= speed <= 1.7:
        raise ValueError('invalid packaged playback speed')
    for code, entry in models.items():
        if not isinstance(entry, dict):
            raise ValueError(f'invalid model configuration for {code}')
        name = safe_relative(entry.get('model_path'))
        checksum = entry.get('model_sha256')
        if (not name.startswith('models/') or not isinstance(checksum, str)
                or not re.fullmatch(r'[0-9a-fA-F]{64}', checksum)
                or files_by_name.get(name) != checksum.lower()):
            raise ValueError(f'invalid or missing model for {code}')
        default = entry.get('voice')
        choices = entry.get('voices', [default])
        if (not isinstance(choices, list) or not 1 <= len(choices) <= 16
                or not all(voice_id(choice) for choice in choices)
                or len(set(choices)) != len(choices) or default not in choices):
            raise ValueError(f'invalid voice list for {code}')
        backend = 'piper' if code in PIPER_LANGUAGES else ('kokoro' if code == 'zh' else 'silero')
        if entry.get('backend', 'silero') != backend:
            raise ValueError(f'invalid backend for {code}')
        if code == 'zh':
            speakers = entry.get('speaker_ids')
            if (not isinstance(speakers, dict) or set(speakers) != set(choices)
                    or not all(type(sid) is int and 0 <= sid < 103 for sid in speakers.values())):
                raise ValueError('invalid Kokoro speaker mapping')
            model_dir = Path(name).parent.as_posix()
            assets = {'voices.bin', 'tokens.txt', 'lexicon-us-en.txt', 'lexicon-zh.txt',
                      'phone-zh.fst', 'date-zh.fst', 'number-zh.fst', 'espeak-ng-data/phondata'}
            if not {f'{model_dir}/{asset}' for asset in assets} <= files_by_name.keys():
                raise ValueError('incomplete Kokoro assets')
        if backend == 'piper':
            voice_models = entry.get('voice_models')
            data = 'models/espeak-ng-data/' if pack == 'it-pl' else f'models/{code}/espeak-ng-data/'
            assets = piper_phonetic_data(code)
            if not {data + asset for asset in assets} <= files_by_name.keys():
                raise ValueError(f'incomplete {code} phonemizer data')
            if not isinstance(voice_models, dict) or set(voice_models) != set(choices):
                raise ValueError(f'invalid {code} voice model list')
            for voice, model in voice_models.items():
                path = f'models/{code}/{voice}/model.onnx'
                if (not isinstance(model, dict) or model.get('model_path') != path
                        or not isinstance(model.get('model_sha256'), str)
                        or files_by_name.get(path) != model['model_sha256']
                        or f'models/{code}/{voice}/tokens.txt' not in files_by_name):
                    raise ValueError(f'invalid or missing Piper model for {voice}')
                for field in ('noise_scale', 'noise_scale_w', 'length_scale'):
                    value = model.get(field, 1)
                    if type(value) not in (int, float) or not 0 < value <= 2:
                        raise ValueError(f'invalid {field} for {voice}')
            if (voice_models[default]['model_path'] != name
                    or voice_models[default]['model_sha256'] != checksum.lower()):
                raise ValueError(f'default {code} model does not match the voice list')


def restore_settings(previous: Path, app: Path, payload_data: dict) -> tuple[list[str], dict | None]:
    """Merge user settings over the installed payload defaults."""
    settings = [name for name in USER_SETTINGS if (previous / name).is_file()]
    pack = payload_data.get('language_pack')
    if pack is None:
        for name in settings:
            shutil.copy2(previous / name, app / name)
        return settings, None

    config = read_user_object(app / 'config.json')
    old = read_user_object(previous / 'config.json')
    speed = old.get('speed')
    if type(speed) is int or (type(speed) is float and math.isfinite(speed)):
        config['speed'] = round(math.floor(max(.7, min(1.7, speed)) * 10 + .5) / 10, 1)
    language = old.get('language')
    if (config.get('language', 'auto') == 'auto' and isinstance(language, str)
            and language in PACK_LANGUAGES[pack]):
        config['language'] = language
    validate_pack_config(config, payload_data['reader'], pack)
    (app / 'config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    hotkeys = read_user_object(app / 'hotkeys.json')
    old_hotkeys = read_user_object(previous / 'hotkeys.json')
    scans = {}
    for name, default in (('pause_scan', 0x2B), ('stop_scan', 0x1B), ('play_scan', 0x1A)):
        value = old_hotkeys.get(name, hotkeys.get(name, default))
        try:
            value = int(value, 0) if isinstance(value, str) else value
            if type(value) is not int or not 1 <= value <= 0x7f:
                raise ValueError
        except ValueError:
            break
        scans[name] = value
    if len(set(scans.values())) == 3:
        hotkeys.update(scans)
    if type(old_hotkeys.get('require_no_modifiers')) is bool:
        hotkeys['require_no_modifiers'] = old_hotkeys['require_no_modifiers']
    (app / 'hotkeys.json').write_text(json.dumps(hotkeys, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    # The reader already filters saved choices against the active voice list.
    # Import legacy config-only choices once, retaining choices for inactive languages.
    saved_voices = read_user_object(previous / VOICE_PREFERENCES)
    merged = dict(saved_voices)
    receipt = read_user_object(previous / 'install-receipt.json')
    original_config = receipt.get('payload_reader', {}).get('config.json')
    old_path = previous / 'config.json'
    if original_config is not None and old_path.is_file() and digest(old_path) == original_config:
        return sorted(settings), None
    for language, entry in config_models(old).items():
        if isinstance(entry, dict) and any(language in codes for codes in PACK_LANGUAGES.values()):
            voice = entry.get('voice')
            options = entry.get('voices', [voice])
            if voice_id(voice) and isinstance(options, list) and voice in options:
                merged.setdefault(language, voice)
    return sorted(settings), merged if merged != saved_voices else None


def current_pack_config(payload: Path, app: Path, data: dict) -> bool:
    pack = data.get('language_pack')
    if pack is None:
        return True
    installed = read_user_object(app / 'config.json')
    try:
        validate_pack_config(installed, data['reader'], pack)
    except ValueError:
        return False
    packaged = read_user_object(payload / 'reader/config.json')
    for field in ('speed', 'language'):
        installed.pop(field, None)
        packaged.pop(field, None)
    return installed == packaged


def commit_voice_preferences(app: Path, voices: dict | None) -> None:
    """Commit the only edit to moved user data as the last transaction step."""
    if voices is None:
        return
    path = app / VOICE_PREFERENCES
    path.parent.mkdir(parents=True, exist_ok=True)
    assert_regular_path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temporary = Path(staged.name)
    try:
        temporary.write_text(json.dumps(voices, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def verify_payload(payload: Path) -> dict:
    if payload.is_symlink():
        raise ValueError('linked payload folder refused')
    data = json.loads((payload / 'release-manifest.json').read_text(encoding='utf-8'))
    if not {'mods', 'reader'} <= set(data) <= {'mods', 'reader', 'game_files', 'version', 'language_pack'} or set(data['mods']) != set(MODS):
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
    if 'language_pack' in data or data.get('version') == '1.1':
        pack = data.get('language_pack')
        if not isinstance(pack, str) or pack not in PACK_LANGUAGES:
            raise ValueError('unknown or missing language pack')
        validate_pack_config(read_user_object(payload / 'reader/config.json'), data['reader'], pack)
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
    data = verify_payload(payload)
    runtime, _ = runtime_payload(data, app)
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
        settings, voice_preferences = restore_settings(backup, app, data)
        if (backup / 'work').exists():
            (backup / 'work').rename(app / 'work')
        receipt_path = app / 'install-receipt.json'
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        receipt['preserved_settings'] = settings
        receipt['reader'] = files(app)
        receipt['reader'].pop('install-receipt.json', None)
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        commit_voice_preferences(app, voice_preferences)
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
        if game_version(game / 'bin/x64_dx12/witcher3.exe') not in CANDIDATE_GAME_VERSIONS:
            raise ValueError('game executable version is outside this release')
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
    if (((app.is_relative_to(game) or 'language_pack' in data) and app.resolve()!=default_app(game).resolve())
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
                    and receipt.get('language_pack') == data.get('language_pack')
                    and receipt.get('version', 'legacy') == data.get('version', 'legacy')
                    and receipt.get('mods') == data['mods']
                    and receipt.get('payload_reader') == data['reader']
                    and receipt.get('game_files', {}) == bundled
                    and current_pack_config(payload, app, data)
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
        if 'language_pack' in data:
            receipt['language_pack'] = data['language_pack']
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
    fresh_added = []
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
        fresh_added = [name for name in new['game_files'] if not (game / name).exists()]
        install(payload, game, app, require_tw3se=require_tw3se)
        updated = json.loads((app / 'install-receipt.json').read_text(encoding='utf-8'))
        settings, voice_preferences = restore_settings(backup / 'reader', app, new)
        if (backup / 'reader/work').exists():
            (backup / 'reader/work').rename(app / 'work'); work_moved = True
        updated['added_game_files'] = sorted(set(updated.get('added_game_files', [])) |
                                            {n for n in receipt.get('added_game_files', []) if not external_path(n)})
        updated['preserved_settings'] = settings
        updated['upgrade_backup'] = str(backup)
        updated['game_upgrade_backup'] = str(game_backup)
        updated['reader'] = files(app);updated['reader'].pop('install-receipt.json', None)
        (app / 'install-receipt.json').write_text(json.dumps(updated,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (backup / 'recovery.json').write_text(json.dumps({'game':str(game),'app':str(app),'game_backup':str(game_backup),'previous':receipt},ensure_ascii=False,indent=2),encoding='utf-8')
        commit_voice_preferences(app, voice_preferences)
    except BaseException:
        if work_moved: (app / 'work').rename(backup / 'reader/work')
        # All newly created targets were preflighted as absent and remain ours.
        if app_moved and app.exists():
            for name in MODS:
                target = game / 'Mods' / name
                if target.exists():
                    if files(target) != new['mods'][name]: raise RuntimeError('upgrade rollback requires review; backup retained')
                    shutil.rmtree(safe_owned_target(target, game / 'Mods'))
            for name in (set(fresh_added) - set(receipt.get('added_game_files', []))) | set(moved_runtime):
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
        settings, voice_preferences = restore_settings(backup, app, new)
        if (backup/'work').is_dir():shutil.copytree(backup/'work',app/'work')
        updated=json.loads((app/'install-receipt.json').read_text(encoding='utf-8'))
        updated['added_game_files']=sorted(set(updated.get('added_game_files',[]))|
                                           {n for n in receipt.get('added_game_files',[]) if not external_path(n)})
        updated['preserved_settings'] = settings
        updated.update(migrated_from=str(old_app),upgrade_backup=str(backup),game_upgrade_backup=str(game_backup))
        updated['reader']=files(app);updated['reader'].pop('install-receipt.json',None)
        (app/'install-receipt.json').write_text(json.dumps(updated,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (game_backup/'recovery.json').write_text(json.dumps({'game':str(game),'old_app':str(old_app),
            'app':str(app),'reader_backup':str(backup),'previous':receipt},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        commit_voice_preferences(app, voice_preferences)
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


@contextmanager
def installation_lock(game: Path):
    """Serialize installer windows targeting the same game."""
    if os.name != 'nt':
        yield
        return
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel.ReleaseMutex.argtypes = (ctypes.c_void_p,)
    key = hashlib.sha256(os.path.normcase(str(game.resolve())).encode('utf-8')).hexdigest()
    handle = kernel.CreateMutexW(None, True, 'Local\\Witcher3TTSReader-Install-' + key)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise RuntimeError('another S+TTS Reader installer is operating on this game')
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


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
    with installation_lock(args.game):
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

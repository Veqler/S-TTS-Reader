"""Small TW3SE contract boundary. Inspect files; never load vendor DLLs.

Offline checks establish identity/structure, not authenticity or script ABI.
The nonce handshake is only used after the user starts the game.
"""
from pathlib import Path
import ctypes
import re
import struct
import time
import uuid

MIN_VERSION = (1, 1, 0)
REQUIRED_NATIVES = {'TW3SE_SetVar': 2, 'TW3SE_GetVar': 1, 'TW3SE_Emit': 1}


def parse_version(value):
    match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:\.\d+)?', value.strip())
    if not match:
        raise ValueError('Unrecognized TW3SE version: '+value)
    return tuple(map(int, match.groups()))


def inspect_pe(path):
    """Check the on-disk AMD64 DLL layout without invoking the Windows loader."""
    path = Path(path)
    with path.open('rb') as stream:
        size = path.stat().st_size
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b'MZ':
            raise ValueError('Not a valid PE file: '+str(path))
        offset = struct.unpack_from('<I', header, 60)[0]
        if not 64 <= offset <= size-24:
            raise ValueError('Damaged PE header: '+str(path))
        stream.seek(offset)
        pe = stream.read(24)
        if pe[:4] != b'PE\0\0':
            raise ValueError('Damaged PE signature: '+str(path))
        machine, count, _, _, _, optional_size, flags = struct.unpack_from('<HHIIIHH', pe, 4)
        if machine != 0x8664:
            raise ValueError('TW3SE requires AMD64/x64 binaries: '+str(path))
        if not flags & 0x2000 or not 1 <= count <= 96 or optional_size < 112:
            raise ValueError('Not a valid x64 DLL: '+str(path))
        optional = stream.read(optional_size)
        if len(optional) != optional_size or struct.unpack_from('<H', optional)[0] != 0x20b:
            raise ValueError('Damaged PE32+ optional header: '+str(path))
        sections = stream.read(count*40)
        if len(sections) != count*40:
            raise ValueError('Truncated PE sections: '+str(path))
        for n in range(count):
            raw_size, raw_offset = struct.unpack_from('<II', sections, n*40+16)
            if raw_size and (not raw_offset or raw_offset+raw_size > size):
                raise ValueError('Truncated PE section data: '+str(path))
    return {'architecture': 'AMD64', 'bytes': size}


def file_metadata(path):
    """Read VERSIONINFO through system version.dll, not through the vendor DLL."""
    version = ctypes.WinDLL('version', use_last_error=True)
    version.GetFileVersionInfoSizeW.argtypes = (ctypes.c_wchar_p, ctypes.c_void_p)
    version.GetFileVersionInfoW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32,
                                          ctypes.c_uint32, ctypes.c_void_p)
    version.VerQueryValueW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p,
                                      ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32))
    size = version.GetFileVersionInfoSizeW(str(path), None)
    if not size or size > 4*1024*1024:
        raise ValueError('Missing/invalid DLL version resource: '+str(path))
    data = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(str(path), 0, size, data):
        raise ValueError('Unreadable DLL version resource: '+str(path))

    def query(key):
        pointer, length = ctypes.c_void_p(), ctypes.c_uint32()
        if not version.VerQueryValueW(data, key, ctypes.byref(pointer), ctypes.byref(length)):
            return None, 0
        return pointer, length.value

    pointer, length = query('\\')
    if pointer is None or length < 52:
        raise ValueError('Damaged DLL fixed version resource: '+str(path))
    words = (ctypes.c_uint32*13).from_address(pointer.value)
    if words[0] != 0xfeef04bd:
        raise ValueError('Invalid DLL version signature: '+str(path))
    numeric = (words[2] >> 16, words[2] & 65535, words[3] >> 16, words[3] & 65535)
    pointer, length = query('\\VarFileInfo\\Translation')
    translations = [(0x409, 0x4b0)]
    if pointer is not None and length >= 4:
        values = (ctypes.c_ushort*(length//2)).from_address(pointer.value)
        translations = list(zip(values[::2], values[1::2]))
    result = {'numeric_version': numeric}
    for field in ('ProductName', 'FileDescription', 'FileVersion', 'OriginalFilename'):
        for language, codepage in translations:
            pointer, length = query(f'\\StringFileInfo\\{language:04x}{codepage:04x}\\{field}')
            if pointer is not None and 0 < length <= 4096:
                result[field] = ctypes.wstring_at(pointer.value, length).rstrip('\0')
                break
    return result


def inspect_installation(game):
    """A version floor, not a hash allowlist. No vendor files are changed."""
    base = Path(game)/'bin/x64_dx12'
    core, loader = base/'tw3se/tw3se.dll', base/'dinput8.dll'
    for path in (core, loader):
        if not path.is_file():
            raise ValueError('TW3SE >= 1.1.0 installation is incomplete. Missing: '+str(path))
        inspect_pe(path)
    meta = file_metadata(core)
    identity = meta.get('ProductName', '')+' '+meta.get('FileDescription', '')
    if 'tw3se' not in identity.lower() or meta.get('OriginalFilename', '').lower() != 'tw3se.dll':
        raise ValueError('The core DLL is not identified as TW3SE; filename alone is insufficient.')
    version = parse_version(meta.get('FileVersion', ''))
    if tuple(meta['numeric_version'][:3]) != version:
        raise ValueError('TW3SE string and numeric versions disagree; installation needs review.')
    if version < MIN_VERSION:
        raise ValueError('TW3SE >= 1.1.0 is required; installed: '+'.'.join(map(str, version)))
    load_meta = file_metadata(loader)
    loader_identity = (load_meta.get('ProductName', '')+' '+load_meta.get('FileDescription', '')).lower()
    if 'tw3se' in loader_identity:
        if (load_meta.get('OriginalFilename','').lower() != 'dinput8.dll'
                or parse_version(load_meta.get('FileVersion','')) != version
                or tuple(load_meta.get('numeric_version',())[:3]) != version):
            raise ValueError('TW3SE core/loader versions disagree or loader identity is invalid; review the installation.')
    else:
        # Vendor 1.3.1 includes this bootstrap for chaining another ASI loader.
        if 'asi loader' not in loader_identity or not (base/'!tw3se.asi').is_file():
            raise ValueError('Unrecognized dinput8 loader or missing TW3SE ASI bootstrap.')
        inspect_pe(base/'!tw3se.asi')
        bootstrap = file_metadata(base/'!tw3se.asi')
        if ('tw3se' not in bootstrap.get('ProductName','').lower()
                or bootstrap.get('OriginalFilename','').lower() != '!tw3se.asi'
                or parse_version(bootstrap.get('FileVersion','')) != version
                or tuple(bootstrap.get('numeric_version',())[:3]) != version):
            raise ValueError('TW3SE ASI bootstrap identity/version does not match its core.')
    warnings = ['Offline structure/version checks do not prove the native API. '
                'The reader will check the contract after you start the game. '
                'Unknown/missing imports can stop game script compilation before that check; '
                'inspect tw3se.log on a compile error.']
    if version not in ((1, 1, 0), (1, 4, 3)):
        warnings.append('TW3SE '+'.'.join(map(str, version))+
                        ' is outside the tested versions; the runtime contract will be checked at startup.')
    return {'version': '.'.join(map(str, version)), 'warnings': warnings,
            'architecture': 'AMD64', 'compatibility': 'RUNTIME_CONTRACT_PENDING'}


def version_reply(reply):
    match = re.search(r'\bTW3SE\s+(\d+\.\d+\.\d+)\b', reply)
    if not match or parse_version(match[1]) < MIN_VERSION:
        raise RuntimeError('Pipe endpoint does not report TW3SE >= 1.1.0: '+reply[:180])
    return match[1]


def event_lines(reply):
    lines = reply.splitlines()
    match = re.fullmatch(r'seq (\d+)(?: lost (\d+))?', lines[0] if lines else '')
    if not match:
        raise RuntimeError('TW3SE events protocol is not recognized; no API adaptation attempted.')
    return int(match[1]), lines[1:]


def probe_contract(send, pipe, *, expected_version=None, timeout=30, clock=time.monotonic,
                   sleep=time.sleep, nonce=None):
    """Bounded nonce check, no gameplay/state commands or vendor code execution here.

    Only explicit exec rejection is retried during startup. After an exec
    timeout, use the matching event as proof without replaying the command.
    """
    nonce = nonce or uuid.uuid4().hex
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('Invalid internal handshake nonce')
    def request(command):
        try:
            return send(command, pipe=pipe, timeout=2)
        except RuntimeError as exc:
            # The existing subprocess client reports worker I/O errors as RuntimeError.
            raise OSError(str(exc)) from exc
    deadline, last = clock()+timeout, 'TW3SE is not ready'
    exec_timeout = None
    while clock() < deadline:
        exec_started = False
        try:
            if request('ping') != 'pong':
                raise RuntimeError('Unexpected TW3SE ping response')
            installed = version_reply(request('version'))
            if expected_version is not None and installed != expected_version:
                raise RuntimeError('Loaded TW3SE version differs from its installed DLL. Restart/check installation.')
            seq, _ = event_lines(request('events'))
            exec_started = True
            try:
                answer = request('exec w3tts_bridge_probe("'+nonce+'")')
            except TimeoutError as exc:
                # The game may finish executing after the pipe worker stops waiting.
                exec_timeout = exc
                break
            if answer == 'ok 1':
                break
            if not answer.startswith('error '):
                raise RuntimeError('Unexpected exec protocol: '+answer[:180])
            last = answer
        except (OSError, TimeoutError) as exc:
            if exec_started:
                raise RuntimeError('TW3SE pipe/exec did not answer. No failed exec request was replayed. '+str(exc)) from exc
            last = 'TW3SE pipe is not ready/loaded: '+str(exc)
        sleep(.5)
    else:
        raise RuntimeError('TW3SE connection/adapter could not be verified. '
                           'Check script compilation, native signatures and tw3se.log. '+last)
    while clock() < deadline:
        try:
            seq, lines = event_lines(request('events '+str(seq)))
        except OSError as exc:
            if exec_timeout is None:
                raise RuntimeError('TW3SE acknowledgement transport failed; no exec replayed. '+str(exc)) from exc
            sleep(.1)
            continue
        if 'W3TTS_BRIDGE_ERROR|'+nonce in lines:
            raise RuntimeError('TW3SE SetVar/GetVar contract failed.')
        if 'W3TTS_BRIDGE_OK|'+nonce in lines:
            return {'version': installed, 'contract': 'SetVar(bool)/GetVar(string)/Emit + pipe/exec/events',
                    'status': 'PASS', 'scope': 'contract handshake, not full game/UI compatibility'}
        sleep(.1)
    if exec_timeout is not None:
        raise RuntimeError('TW3SE pipe/exec did not answer and no matching event arrived. '
                           'No failed exec request was replayed. '+str(exec_timeout)) from exec_timeout
    raise RuntimeError('No nonce acknowledgement from the game. Emit/API/script compilation may be incompatible.')

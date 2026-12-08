"""Bounded, latest-only player snapshots for the experimental TW3SE UI channel.

Only scalar measurements are serialized: unknown position/duration remain -1.
The UI token binds a snapshot to an opened document; no title/body enters exec.
The default transport bounds each request in a subprocess and never retries it.
"""
from collections.abc import Mapping
import math
import re
import threading
import time

try:
    from .tw3se_client import send as _send
except ImportError:  # Script entrypoints add this directory to sys.path.
    from tw3se_client import send as _send

MAX_INT = 2**31 - 1
STATES = frozenset(('idle', 'preparing', 'playing', 'paused', 'finished', 'unknown'))
ACTIONS = frozenset(('none', 'play', 'pause', 'resume', 'preparing'))
TOKEN = re.compile(r'[0-9]{1,10}-[0-9]{1,10}\Z')
PARAGRAPH_OFFSET_LIMIT = 800_000  # twice the document limit, in UTF-16 units
LOG_STATUSES = frozenset(('missing', 'inaccessible', 'waiting', 'ready', 'model_starting', 'model_error'))


def _integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid '+label)
    return value


def encode_snapshot(snapshot, token, sequence):
    """Return v2, or opt-in v3 with ready-audio seek bounds and generation.

    Missing measurements are represented by None, never estimated. Speed is
    rounded to the nearest percent (the wire's explicit precision).
    """
    if not isinstance(snapshot, Mapping):
        raise ValueError('snapshot must be a mapping')
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise ValueError('invalid UI token')
    _integer(sequence, 1, MAX_INT, 'sequence')
    state = snapshot.get('state')
    action = snapshot.get('selected_action')
    action = 'none' if action is None else action
    if not isinstance(state, str) or state not in STATES:
        raise ValueError('invalid state')
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError('invalid action')
    values = []
    for key in ('position_ms', 'length_ms'):
        value = snapshot.get(key)
        values.append(-1 if value is None else _integer(value, 0, MAX_INT, key))
    speeds = []
    for name in ('configured_speed', 'playback_speed'):
        speed = snapshot.get(name)
        if speed is None:
            speeds.append(-1)
        else:
            if (type(speed) not in (float, int) or not .7 <= speed <= 1.7 or
                    not math.isfinite(speed) or abs(speed * 10 - round(speed * 10)) > 1e-8):
                raise ValueError('invalid '+name)
            speeds.append(int(math.floor(speed * 100 + .5)))
    volume = snapshot.get('volume_percent')
    volume = -1 if volume is None else _integer(volume, 0, 100, 'volume_percent')
    fields = [2, token, sequence, state, action, *values, *speeds, volume]
    if snapshot.get('seek_protocol') is True:
        buffered = snapshot.get('buffered_ms')
        buffered = -1 if buffered is None else _integer(buffered, 0, MAX_INT, 'buffered_ms')
        generation = _integer(snapshot.get('generation'), 0, MAX_INT, 'generation')
        can_seek = snapshot.get('can_seek')
        if type(can_seek) is not bool:
            raise ValueError('invalid can_seek')
        if can_seek and (buffered <= 0 or values[0] < 0 or speeds[1] == -1):
            raise ValueError('seek requires observed audio')
        fields[0] = 3
        fields.extend((buffered, generation, int(can_seek)))
    language = snapshot.get('language')
    if language is not None:
        if not snapshot.get('seek_protocol') or language not in ('ru', 'en', 'fr', 'de', 'es', 'zh', 'pl', 'it'):
            raise ValueError('language requires seek protocol and supported language')
        voice = snapshot.get('voice')
        if not isinstance(voice, str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}', voice):
            raise ValueError('invalid voice')
        fields[0] = 4
        fields.extend((language, voice))
    if 'shortcut_scans' in snapshot:
        if fields[0] != 4:
            raise ValueError('shortcuts require localized snapshot')
        scans = snapshot['shortcut_scans']
        if not isinstance(scans, (tuple, list)) or len(scans) != 2:
            raise ValueError('invalid shortcuts')
        fields[0] = 5
        fields.extend(_integer(v, 1, 255, 'shortcut scan') for v in scans)
    if 'paragraph' in snapshot:
        if fields[0] not in (4, 5) or state not in ('playing', 'paused') or action not in ('pause', 'resume'):
            raise ValueError('paragraph requires localized active audio')
        item = snapshot['paragraph']
        if not isinstance(item, (tuple, list)) or len(item) != 7:
            raise ValueError('invalid paragraph')
        fingerprint, start, end, next_start, next_end, next_ms, wav_end = item
        _integer(fingerprint, 0, 0xFFFFFFFF, 'paragraph fingerprint')
        _integer(start, 0, PARAGRAPH_OFFSET_LIMIT, 'paragraph start')
        _integer(end, start + 1, PARAGRAPH_OFFSET_LIMIT, 'paragraph end')
        _integer(wav_end, values[0] + 1, MAX_INT, 'paragraph WAV end')
        if values[0] < 0 or wav_end != buffered:
            raise ValueError('paragraph requires observed position and WAV length')
        if (next_start, next_end, next_ms) != (-1, -1, -1):
            _integer(next_start, end, PARAGRAPH_OFFSET_LIMIT, 'next paragraph start')
            _integer(next_end, next_start + 1, PARAGRAPH_OFFSET_LIMIT, 'next paragraph end')
            _integer(next_ms, values[0] + 1, wav_end - 1, 'next paragraph time')
        elif any(type(value) is not int for value in (next_start, next_end, next_ms)):
            raise ValueError('invalid absent paragraph')
        if fields[0] == 4:
            fields.extend((0, 0))  # optional shortcut layout
        fields[0] = 6
        fields.extend(item)
    return '|'.join(map(str, fields))


def encode_command(wire):
    """Validate an encoded snapshot again, then wrap it in a fixed exec call."""
    if not isinstance(wire, str) or not wire.isascii() or len(wire) > 220:
        raise ValueError('invalid wire snapshot')
    fields = wire.split('|')
    is_localized = fields[0] in ('4', '5', '6')
    is_seek = fields[0] in ('3', '4', '5', '6')
    if not ((len(fields) == 10 and fields[0] == '2') or
            (len(fields) == 13 and fields[0] == '3') or
            (len(fields) == 15 and fields[0] == '4') or
            (len(fields) == 17 and fields[0] == '5') or
            (len(fields) == 24 and fields[0] == '6')):
        raise ValueError('invalid wire format')
    for index in ((2, 5, 6, 7, 8, 9, 10, 11, 12) if is_seek else (2, 5, 6, 7, 8, 9)):
        if not re.fullmatch(r'(?:0|[1-9][0-9]*|-1)', fields[index]):
            raise ValueError('invalid wire number')
    sequence, position, length, configured, playback, volume = (int(fields[i]) for i in (2, 5, 6, 7, 8, 9))
    for value in (position, length):
        _integer(value, -1, MAX_INT, 'measurement')
    for value in (configured, playback):
        if value != -1:
            _integer(value, 70, 170, 'speed percent')
            if value % 10:
                raise ValueError('invalid speed step')
    if volume != -1:
        _integer(volume, 0, 100, 'volume percent')
    snapshot = {
        'state': fields[3], 'selected_action': fields[4],
        'position_ms': None if position == -1 else position,
        'length_ms': None if length == -1 else length,
        'configured_speed': None if configured == -1 else configured / 100,
        'playback_speed': None if playback == -1 else playback / 100,
        'volume_percent': None if volume == -1 else volume,
    }
    if is_seek:
        buffered, generation, allowed = (int(fields[i]) for i in (10, 11, 12))
        _integer(buffered, -1, MAX_INT, 'buffered_ms')
        _integer(allowed, 0, 1, 'can_seek')
        snapshot.update(seek_protocol=True, buffered_ms=None if buffered == -1 else buffered,
                        generation=generation, can_seek=bool(allowed))
    if is_localized:
        snapshot['language'] = fields[13]
        snapshot['voice'] = fields[14]
    if fields[0] == '5' or (fields[0] == '6' and fields[15:17] != ['0', '0']):
        if not all(re.fullmatch(r'[1-9][0-9]{0,2}', v) for v in fields[15:17]):
            raise ValueError('invalid shortcut scan')
        snapshot['shortcut_scans'] = [int(v) for v in fields[15:17]]
    if fields[0] == '6':
        if not all(re.fullmatch(r'(?:0|[1-9][0-9]{0,9}|-1)', value) for value in fields[17:24]):
            raise ValueError('invalid wire paragraph')
        snapshot['paragraph'] = tuple(map(int, fields[17:24]))
    canonical = encode_snapshot(snapshot, fields[1], sequence)
    if wire != canonical:
        raise ValueError('noncanonical wire snapshot')
    command = 'exec w3tts_player_state("'+wire+'")'
    if len(command) > 256:
        raise ValueError('command exceeds protocol limit')
    return command


class LatestStatePublisher:
    """Publish without blocking the player thread; overwrite unsent snapshots.

    send(command, pipe=..., timeout=2) must honor the timeout; the supplied
    default does so with a bounded subprocess. An injected transport is chiefly
    for tests and has the same contract. on_error receives a diagnostic dict on
    the worker thread and must return promptly. No failed command is replayed.
    """

    def __init__(self, send=None, on_error=None, pipe='tw3se_w3tts_probe'):
        if not isinstance(pipe, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', pipe):
            raise ValueError('invalid pipe')
        self._send = send or _send
        self._on_error = on_error
        self._pipe = pipe
        self._condition = threading.Condition()
        self._pending = None
        self._pending_book = None
        self._pending_log = None
        self._sequence = 0
        self._closed = False
        self._disabled = False
        self._last_error = None
        self._thread = threading.Thread(target=self._work, name='w3tts-state-publisher', daemon=True)
        self._thread.start()

    @property
    def last_error(self):
        with self._condition:
            return None if self._last_error is None else dict(self._last_error)

    def publish(self, snapshot, token):
        """Queue the latest scalar snapshot; return its monotonic sequence."""
        with self._condition:
            if self._closed:
                raise RuntimeError('publisher closed')
            if self._disabled:
                raise OverflowError('publisher sequence exhausted; create a new publisher')
            if self._sequence == MAX_INT:
                self._disabled = True
                self._pending = None
                self._last_error = {'event': 'state_sequence_exhausted', 'sequence': self._sequence}
                self._condition.notify_all()
                raise OverflowError('publisher sequence exhausted; create a new publisher')
            sequence = self._sequence + 1
            # Only the immutable validated wire escapes the caller's thread.
            command = encode_command(encode_snapshot(snapshot, token, sequence))
            self._sequence = sequence
            self._pending = (sequence, command)
            self._condition.notify_all()
            return sequence

    def close(self):
        """Discard unsent data and wait at most three seconds for the worker."""
        with self._condition:
            self._closed = True
            self._pending = None
            self._pending_book = None
            self._pending_log = None
            self._condition.notify_all()
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=3)
        return not self._thread.is_alive()

    def open_book(self, world, item):
        if (type(world) is not int or type(item) is not int
                or not 0 < world <= MAX_INT or not -MAX_INT - 1 <= item <= MAX_INT):
            raise ValueError('invalid book shortcut identifiers')
        with self._condition:
            if self._closed or self._disabled:
                raise RuntimeError('publisher unavailable')
            self._pending_book = f'exec w3tts_book_open({world},{item})'
            self._condition.notify_all()

    def publish_game_log(self, status, epoch):
        if (not isinstance(status, str) or status not in LOG_STATUSES or
                not isinstance(epoch, str) or not re.fullmatch(r'0|[0-9a-f]{16}', epoch)):
            raise ValueError('invalid game log diagnostic')
        with self._condition:
            if self._closed:
                raise RuntimeError('publisher closed')
            self._pending_log = f'exec w3tts_game_log("{status}","{epoch}")'
            self._condition.notify_all()

    def _work(self):
        next_start = 0.0
        while True:
            with self._condition:
                while True:
                    if self._closed or self._disabled:
                        return
                    if self._pending_book is not None:
                        sequence, command = None, self._pending_book
                        self._pending_book = None
                        error_event = 'book_reopen_error'
                        break
                    remaining = next_start - time.monotonic()
                    if self._pending_log is not None and remaining <= 0:
                        sequence, command = None, self._pending_log
                        self._pending_log = None
                        error_event = 'game_log_publish_error'
                        break
                    if self._pending is not None and remaining <= 0:
                        sequence, command = self._pending
                        self._pending = None
                        error_event = 'state_publish_error'
                        break
                    pending = self._pending is not None or self._pending_log is not None
                    self._condition.wait(timeout=max(0, remaining) if pending else None)
                next_start = time.monotonic() + .5
            try:
                reply = self._send(command, pipe=self._pipe, timeout=2)
                if reply != 'ok 1':
                    raise RuntimeError('unexpected state reply: '+str(reply))
            except Exception as exc:
                error = {'event': error_event, 'sequence': sequence, 'error': str(exc)}
                with self._condition:
                    self._last_error = error
                if self._on_error:
                    try:
                        self._on_error(dict(error))
                    except Exception:
                        pass  # Diagnostics must not kill the bounded transport loop.

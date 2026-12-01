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
        if not snapshot.get('seek_protocol') or language not in ('ru', 'en'):
            raise ValueError('language requires seek protocol and ru/en value')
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
    return '|'.join(map(str, fields))


def encode_command(wire):
    """Validate an encoded snapshot again, then wrap it in a fixed exec call."""
    if not isinstance(wire, str) or not wire.isascii() or len(wire) > 220:
        raise ValueError('invalid wire snapshot')
    fields = wire.split('|')
    is_localized = fields[0] in ('4', '5')
    is_seek = fields[0] in ('3', '4', '5')
    if not ((len(fields) == 10 and fields[0] == '2') or
            (len(fields) == 13 and fields[0] == '3') or
            (len(fields) == 15 and fields[0] == '4') or
            (len(fields) == 17 and fields[0] == '5')):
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
    if fields[0] == '5':
        if not all(re.fullmatch(r'[1-9][0-9]{0,2}', v) for v in fields[15:17]):
            raise ValueError('invalid shortcut scan')
        snapshot['shortcut_scans'] = [int(v) for v in fields[15:17]]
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
            self._condition.notify_all()
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=3)
        return not self._thread.is_alive()

    def _work(self):
        next_start = 0.0
        while True:
            with self._condition:
                while True:
                    if self._closed or self._disabled:
                        return
                    remaining = next_start - time.monotonic()
                    if self._pending is not None and remaining <= 0:
                        sequence, command = self._pending
                        self._pending = None
                        break
                    self._condition.wait(timeout=max(0, remaining) if self._pending else None)
                next_start = time.monotonic() + .5
            try:
                reply = self._send(command, pipe=self._pipe, timeout=2)
                if reply != 'ok 1':
                    raise RuntimeError('unexpected state reply: '+str(reply))
            except Exception as exc:
                error = {'event': 'state_publish_error', 'sequence': sequence, 'error': str(exc)}
                with self._condition:
                    self._last_error = error
                if self._on_error:
                    try:
                        self._on_error(dict(error))
                    except Exception:
                        pass  # Diagnostics must not kill the bounded transport loop.

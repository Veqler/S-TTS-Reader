"""Diagnostic V3/V5 log-to-local-speech adapter. No downloads or game writes."""
from __future__ import annotations
import argparse
import codecs
from dataclasses import dataclass
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
from queue import Empty, Full, Queue
import secrets
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

if __package__:
    from .session import BackgroundSession
    from .session_audio_cleanup import SessionAudioLease, cleanup_orphan_audio
    from .tts_language import configured_languages, current_game_text_settings, model_settings
    from .voice_preferences import apply_saved, player_preferences
else:
    from session import BackgroundSession
    from session_audio_cleanup import SessionAudioLease, cleanup_orphan_audio
    from tts_language import configured_languages, current_game_text_settings, model_settings
    from voice_preferences import apply_saved, player_preferences

LIMIT = 400_000
PREFIX = 'W3TTS_M0_'
ORDER = ('TITLE_BEGIN', 'TITLE_END', 'BODY_BEGIN', 'BODY_END', 'END')


class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'): self.hidden += 1
        if tag in ('br', 'p', 'div'): self.parts.append(' ')
    def handle_endtag(self, tag):
        if tag in ('script', 'style'): self.hidden = max(0, self.hidden - 1)
        if tag in ('p', 'div'): self.parts.append(' ')
    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)


def plain(text):
    parser = Plain()
    parser.feed(text)
    parser.close()
    return ' '.join(''.join(parser.parts).split())


def normalize_speed_config(speed):
    """Migrate previous reader settings to the current eleven positions."""
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        raise ValueError('speed must be a finite number')
    if isinstance(speed, float) and not math.isfinite(speed):
        raise ValueError('speed must be a finite number')
    if speed <= .7:
        return .7
    if speed >= 1.7:
        return 1.7
    return round(math.floor(speed * 10 + .5) / 10, 1)


class Frames:
    def __init__(self, emit):
        self.emit = emit
        self.reset()
    def reset(self):
        self.step = None
        self.started = None
        self.title, self.body = [], []
        self.size = 0
    def line(self, line):
        line = line.removeprefix('[Script] ')
        if line.startswith(PREFIX):
            marker = line[len(PREFIX):]
            if marker == 'CLOSE':
                self.reset()
                self.emit('close', None)
            elif marker == 'PLAY':
                if self.step is None:
                    self.emit('play', None)
                else:
                    self.reset()
                    self.emit('invalid', None)
            elif marker == 'BEGIN':
                self.reset()
                self.step = 0
                self.started = time.monotonic()
            elif self.step is not None:
                if marker != ORDER[self.step]:
                    self.reset()
                    self.emit('invalid', None)
                elif marker == 'END':
                    book = ('\n'.join(self.title), '\n'.join(self.body))
                    self.reset()
                    self.emit('book', book)
                else:
                    self.step += 1
                    if marker == 'TITLE_END': self.emit('title', '\n'.join(self.title))
        elif self.step in (1, 3):
            self.size += len(line.encode('utf-8'))
            if self.size > LIMIT:
                self.reset()
                self.emit('invalid', None)
            else:
                (self.title if self.step == 1 else self.body).append(line)


class Lines:
    def __init__(self, emit, discard_partial=False):
        self.emit = emit
        self.discard_partial = discard_partial
        self.decoder = codecs.getincrementaldecoder('utf-8-sig')('strict')
        self.pending = ''
    def feed(self, data):
        if self.discard_partial:
            if b'\n' not in data: return
            data = data.split(b'\n', 1)[1]
            self.discard_partial = False
        self.pending += self.decoder.decode(data)
        while '\n' in self.pending:
            line, self.pending = self.pending.split('\n', 1)
            if len(line.encode('utf-8')) > LIMIT: raise ValueError('log line too large')
            self.emit(line.rstrip('\r'))
        if len(self.pending.encode('utf-8')) > LIMIT: raise ValueError('unfinished line too large')


class Speech:
    def __init__(self, args, folder, popen=subprocess.Popen):
        self.args, self.folder, self.popen = args, folder, popen
        self.last = None
        self.process = None
        self.stage = None
        self.serial = 0
        self.handle = None
    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                print(json.dumps({'event': 'stop', 'stage': self.stage,
                                  'pid': getattr(self.process, 'pid', None)}), flush=True)
                self.process.terminate()
                try: self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            self.process = None
        if self.handle:
            self.handle.close()
            self.handle = None
        self.stage = None
    def event(self, event, value):
        if event in ('close', 'invalid', 'reset'):
            self.stop()
            self.last = None
            print(json.dumps({'event': event}), flush=True)
        elif event == 'title':
            if self.last is not None and value != self.last[0]:
                self.stop()
                self.last = None
                print(json.dumps({'event': 'title_changed', 'title': value}, ensure_ascii=True), flush=True)
        elif event == 'book' and value != self.last:
            self.stop()
            self.last = value
            text = plain(value[1])
            print(json.dumps({'event': 'book', 'title': value[0], 'characters': len(text)}, ensure_ascii=True), flush=True)
            if not text or self.args.dry_run: return
            self.serial += 1
            self.wav = self.folder / f'{self.serial}.wav'
            source = self.folder / f'{self.serial}.txt'
            source.write_text(text, encoding='utf-8')
            self.launch([self.args.python, str(self.args.reader), '--config', str(self.args.config),
                         '--text-file', str(source), '--output', str(self.wav)], 'synthesis')
    def launch(self, command, stage):
        self.handle = (self.folder / f'{self.serial}-{stage}.log').open('wb')
        try:
            self.process = self.popen(command, stdin=subprocess.DEVNULL, stdout=self.handle,
                                      stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except BaseException:
            self.handle.close()
            self.handle = None
            raise
        self.stage = stage
        print(json.dumps({'event': 'launch', 'stage': stage,
                          'pid': getattr(self.process, 'pid', None)}), flush=True)
    def tick(self):
        if self.process is None: return
        code = self.process.poll()
        if code is None: return
        stage = self.stage
        self.stop()
        print(json.dumps({'event': stage, 'exit_code': code}), flush=True)
        if code == 0 and stage == 'synthesis' and self.wav.is_file():
            self.launch([self.args.ffplay, '-nodisp', '-autoexit', '-loglevel', 'error', str(self.wav)], 'playback')


@dataclass(frozen=True)
class LogRead:
    status: str
    reset: bool = False
    discard_partial: bool = False
    data: bytes = b''
    error: str = ''


class GameLog:
    def __init__(self, path, from_start=False):
        self.path = path
        self.stream = None
        self.identity = None
        self.anchor = b''
        self.start_at_end = not from_start

    def close(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None

    def read(self):
        had_stream = self.stream is not None
        try:
            stat = self.path.stat()
            identity = (stat.st_dev, stat.st_ino)
            replaced = self.stream is None or identity != self.identity
            if not replaced:
                cursor = self.stream.tell()
                if stat.st_size < cursor:
                    replaced = True
                elif self.anchor:
                    self.stream.seek(cursor - len(self.anchor))
                    replaced = self.stream.read(len(self.anchor)) != self.anchor
            discard_partial = False
            if replaced:
                self.close()
                self.stream = self.path.open('rb')
                self.identity = identity
                if self.start_at_end:
                    self.stream.seek(0, 2)
                    if self.stream.tell():
                        self.stream.seek(-1, 2)
                        discard_partial = self.stream.read(1) != b'\n'
                self.start_at_end = False
                self.anchor = b''
            data = self.stream.read(65536)
            if data:
                self.anchor = (self.anchor + data)[-64:]
            return LogRead('waiting', replaced, discard_partial, data)
        except OSError as exc:
            was_open = had_stream or self.stream is not None
            self.close()
            if was_open:
                # The game resends the active entry on recovery. Skip any
                # commands written while the reader could not see the journal.
                self.start_at_end = True
            status = 'missing' if isinstance(exc, FileNotFoundError) else 'inaccessible'
            return LogRead(status, reset=was_open, error=str(exc))


def poll_game_log(path, from_start, updates, stop):
    log = GameLog(path, from_start)
    last_status = None
    try:
        while not stop.is_set():
            update = log.read()
            if update.status != last_status or update.reset or update.data:
                while not stop.is_set():
                    try:
                        updates.put(update, timeout=.1)
                        break
                    except Full:
                        pass
                last_status = update.status
            if not update.data:
                stop.wait(.1 if update.status != 'waiting' else .05)
    finally:
        log.close()


def follow(args, speech):
    frames = Frames(speech.event)
    lines = Lines(frames.line)
    updates = Queue(maxsize=8)
    stop_log = Event()
    # Redirected or remote Documents can block on open/read. Keep that I/O
    # away from the synthesis watchdog and the stop request.
    log_thread = Thread(target=poll_game_log, args=(args.log, args.from_start, updates, stop_log),
                        name='w3tts-game-log', daemon=True)
    log_status = None
    speech.game_log_status = 'waiting'
    speech.game_log_epoch = '0'
    started = time.monotonic()
    stop_request = speech.folder / 'stop.request'
    requested_stop = False
    log_thread.start()
    try:
        while args.seconds is None or time.monotonic() - started < args.seconds:
            if stop_request.is_file():
                requested_stop = True
                print(json.dumps({'event': 'reader_stop_requested'}), flush=True)
                break
            try:
                update = updates.get(timeout=.05)
            except Empty:
                update = None
            if update is not None:
                speech.game_log_status = update.status
                if update.status != 'waiting':
                    speech.game_log_epoch = '0'
                if update.status != log_status or update.reset:
                    print(json.dumps({'event': 'game_log', 'state': update.status,
                                      'path': str(args.log), 'error': update.error}), flush=True)
                    log_status = update.status
                if update.reset:
                    speech.event('reset', None)
                    frames.reset()
                    lines = Lines(frames.line, discard_partial=update.discard_partial)
                    if update.status == 'waiting':
                        speech.game_log_epoch = secrets.token_hex(8)
                if update.data:
                    lines.feed(update.data)
            if frames.started is not None and time.monotonic() - frames.started > 5:
                frames.reset()
                speech.event('invalid', None)
            if hasattr(speech, 'poll_controls'):
                speech.poll_controls()
            speech.tick()
    finally:
        stop_log.set()
        log_thread.join(timeout=.2)
        if hasattr(speech, 'close'):
            speech.close()
        else:
            speech.stop()
        if requested_stop:
            (speech.folder / 'stopped.ok').write_text('reader stopped cleanly\n', encoding='utf-8')


def make_background(args, folder):
    project_root = str(Path(__file__).resolve().parents[2])
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from experiments.background_audio.player import Player
    from experiments.hotkeys.hotkeys import Hotkeys, load_config

    if getattr(args, 'warm_stream', False):
        from warm_session import WarmSession
        session = WarmSession(args, folder, plain, Player)
    else:
        session = BackgroundSession(args, folder, plain, Player)
    keys = Hotkeys(load_config(args.hotkeys))
    session.hotkey_config = keys.config
    last_input_issue = None

    def poll_controls():
        nonlocal last_input_issue
        action = keys.poll(suppressed=getattr(session, 'search_focused', False))
        issue = keys.native.last_foreground_error
        if issue and 'failed:' in issue and issue != last_input_issue:
            print(json.dumps({'event': 'input_unavailable', 'reason': issue}), flush=True)
            last_input_issue = issue
        elif not issue and last_input_issue:
            print(json.dumps({'event': 'input_available'}), flush=True)
            last_input_issue = None
        if action and not getattr(session, 'search_focused', False):
            session.command(action)
        # P in this external console is a temporary explicit Play control.
        # Keyboard polling above remains restricted to the foreground game.
        try:
            import msvcrt
            if msvcrt.kbhit():
                key = msvcrt.getwch().lower()
                if key in ('p', 'з'):
                    print(json.dumps({'event': 'console_play_requested',
                                      'selected': session.selected[0] if session.selected else None},
                                     ensure_ascii=False), flush=True)
                    session.command('play')
        except (OSError, ImportError):
            pass

    session.poll_controls = poll_controls
    return session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--game-settings-dir')
    parser.add_argument('--config', type=Path)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--reader', type=Path, default=Path(__file__).resolve().parents[1] / 'tts/reader.py')
    parser.add_argument('--ffplay', default='ffplay')
    parser.add_argument('--work-dir', type=Path, default=Path(__file__).resolve().parents[2] / 'work/bridge')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--manual-play', action='store_true',
                        help='Start reading only after an explicit Play command')
    parser.add_argument('--warm-stream', action='store_true',
                        help='Use a preloaded synthesis worker with progressive playback')
    parser.add_argument('--buffered-seek', action='store_true',
                        help='Enable the player timeline and seeking in generated audio')
    parser.add_argument('--from-start', action='store_true', help='Explicit replay, normally use only with --dry-run')
    parser.add_argument('--seconds', type=float)
    parser.add_argument('--hotkeys', type=Path,
                        default=Path(__file__).resolve().parents[1] / 'hotkeys/config.json')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--trace', type=Path,
                        help='Optional new diagnostic event log, mirrored to console')
    args = parser.parse_args()
    if args.seconds is not None and not 0 < args.seconds < 86400: parser.error('--seconds must be between 0 and 86400')
    if not args.dry_run:
        if args.config is None: parser.error('--config required for speech')
        try:
            config = json.loads(args.config.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError, UnicodeError) as exc:
            parser.error(f'cannot read config: {exc}')
        if not isinstance(config, dict): parser.error('config must be a JSON object')
        if config.get('engine') != 'silero':
            parser.error('background bridge requires local Silero')
        try:
            args.speed = normalize_speed_config(
                player_preferences(args.work_dir).get('speed', config.get('speed', 1)))
        except ValueError as exc:
            parser.error(str(exc))
        args.voice_prefs_file = args.work_dir / 'voice-preferences.json'
        apply_saved(config, args.voice_prefs_file)
        args.voice = config.get('voice', 'xenia')
        args.tts_config = config
        args.language_mode = config.get('language', 'auto')
        args.ui_language_protocol = config.get('ui_language_protocol') == 4
        args.auto_text_settings = not bool(config.get('game_text_language_file'))
        if config.get('game_text_language_file'):
            args.text_language_file = Path(config['game_text_language_file'])
        elif args.game_settings_dir != '':
            directory = Path(args.game_settings_dir) if args.game_settings_dir else args.log.parent
            args.text_language_file = current_game_text_settings(directory)
        if args.language_mode not in ('auto', *configured_languages(config)):
            parser.error('language must be auto or a configured language')
        try:
            for language in configured_languages(config):
                model_settings(config, language)
        except (ValueError, TypeError) as exc:
            parser.error(str(exc))
        args.config = args.config.resolve()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    cleanup = cleanup_orphan_audio(args.work_dir)
    folder = Path(tempfile.mkdtemp(prefix='session-', dir=args.work_dir))
    trace = None
    original_stdout, original_stderr = sys.stdout, sys.stderr
    if args.trace:
        trace = args.trace.open('w', encoding='utf-8', buffering=1)

        class Mirror:
            def __init__(self, original, mirror):
                self.original, self.mirror = original, mirror
            def write(self, value):
                self.original.write(value)
                self.mirror.write(value)
            def flush(self):
                self.original.flush()
                self.mirror.flush()

        sys.stdout = Mirror(original_stdout, trace)
        sys.stderr = Mirror(original_stderr, trace)
    print(json.dumps({'session': str(folder), 'dry_run': args.dry_run,
                      'pid': os.getpid(), 'following_from': 'start' if args.from_start else 'eof'}), flush=True)
    if cleanup['files'] or cleanup['failed']:
        print(json.dumps({'event': 'orphan_audio_cleanup', **cleanup}), flush=True)
    try:
        with SessionAudioLease(folder):
            follow(args, Speech(args, folder) if args.dry_run else make_background(args, folder))
        return 0
    except KeyboardInterrupt: return 130
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as exc:
        print(f'Bridge stopped: {exc}', file=sys.stderr)
        return 1
    finally:
        if trace:
            sys.stdout, sys.stderr = original_stdout, original_stderr
            trace.close()


if __name__ == '__main__':
    raise SystemExit(main())

"""Prepare a pitch-preserving WAV variant without blocking game or audio input."""
from pathlib import Path
import subprocess
import time


class LiveTempo:
    def __init__(self, session, variants):
        self.session = session
        self.variants = variants
        self.process = None
        self.handle = None
        self.output = None
        self.key = None
        self.target = None
        self.pending_target = None
        self.request_due = 0.0

    def cancel(self):
        process = self.process
        self.process = None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)
        if self.handle is not None:
            self.handle.close()
            self.handle = None
        if self.output is not None:
            self.output.unlink(missing_ok=True)
            self.output = None
        self.key = self.target = None
        self.pending_target = None

    def request(self, target):
        self.cancel()
        session = self.session
        if session.active is None or session.player is None:
            return
        key = session.identity(session.active)
        if target == getattr(session, 'ui_playback_speed', session.args.speed):
            return
        cached = self.variants.get((key, target))
        if cached is not None and cached.is_file():
            self._activate(cached, key, target)
            return
        # Coalesce successive clicks; do not launch and cancel FFmpeg for each step.
        self.pending_target = target
        self.request_due = time.monotonic() + .45

    def _begin(self, target):
        session = self.session
        if session.active is None or session.player is None:
            return
        key = session.identity(session.active)
        base = session.base_cache.get(key)
        if base is None or not base.is_file():
            session.emit({'event': 'speed_change_unavailable', 'reason': 'base_wav_missing'})
            return
        output = session.folder / f'{key}.{round(target * 100)}.live-tempo.wav'
        output.unlink(missing_ok=True)
        handle = (session.folder / f'{key}.{round(target * 100)}.live-tempo.log').open('wb')
        command = [getattr(session.args, 'ffmpeg', 'ffmpeg'), '-nostdin', '-hide_banner',
                   '-loglevel', 'error', '-i', str(base), '-af', f'atempo={target}',
                   '-c:a', 'pcm_s16le', str(output)]
        try:
            process = session.popen(command, stdin=subprocess.DEVNULL, stdout=handle,
                                    stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except BaseException:
            handle.close()
            output.unlink(missing_ok=True)
            raise
        self.process, self.handle = process, handle
        self.output, self.key, self.target = output, key, target
        session.emit({'event': 'live_speed_preparing', 'target': target,
                      'pid': getattr(process, 'pid', None)})

    def tick(self):
        if self.pending_target is not None:
            if time.monotonic() < self.request_due:
                return
            target = self.pending_target
            self.pending_target = None
            self._begin(target)
        process = self.process
        if process is None:
            return
        code = process.poll()
        if code is None:
            return
        self.process = None
        if self.handle is not None:
            self.handle.close()
            self.handle = None
        output, key, target = self.output, self.key, self.target
        self.output = self.key = self.target = None
        session = self.session
        if code != 0 or output is None or not output.is_file():
            if output is not None:
                output.unlink(missing_ok=True)
            session.emit({'event': 'live_speed_failed', 'exit_code': code})
            return
        self.variants[(key, target)] = output
        if session.active is not None and session.identity(session.active) == key and session.args.speed == target:
            self._activate(output, key, target)

    def _activate(self, path: Path, key, target):
        session = self.session
        old = session.player
        if old is None:
            return
        observed = old.status()
        mode = observed['mode']
        if mode not in ('playing', 'paused'):
            return
        old_speed = getattr(session, 'ui_playback_speed', 1)
        raw_ms = observed['position_ms'] * old_speed
        replacement = session.player_factory(path)
        length = replacement.status()['length_ms']
        start_ms = min(round(raw_ms / target), max(0, length - 1))
        try:
            if mode == 'playing':
                old.pause()
            replacement.play(start_ms=start_ms)
            if mode == 'paused':
                replacement.pause()
        except BaseException:
            replacement.close()
            if mode == 'playing' and old.status()['mode'] == 'paused':
                old.resume()
            raise
        session.player = replacement
        session.ui_playback_speed = target
        session.stage = mode
        session.cache[key] = path
        old.close()
        session.emit({'event': 'live_speed_applied', 'speed': target,
                      'position_ms': replacement.status()['position_ms'],
                      'length_ms': length})

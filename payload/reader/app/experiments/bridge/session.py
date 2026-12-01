"""Book selection and audio lifetime are separate. No game calls here."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import time


class BackgroundSession:
    def __init__(self, args, folder: Path, plain, player_factory,
                 popen=subprocess.Popen, emit=None):
        self.args = args
        self.folder = folder
        self.plain = plain
        self.player_factory = player_factory
        self.popen = popen
        self.emit = emit or (lambda record: print(json.dumps(record, ensure_ascii=False), flush=True))
        self.selected = None
        self.active = None
        self.manual_play = bool(getattr(args, 'manual_play', False))
        self.autoplay_armed = not self.manual_play  # diagnostic bootstrap only
        self.process = None
        self.player = None
        self.handle = None
        self.pending_output = None
        self.generation = 0
        self.stage = 'idle'
        self.cache: dict[str, Path] = {}
        self.base_cache: dict[str, Path] = {}
        self.last_error = None

    @staticmethod
    def identity(book):
        return hashlib.sha256((book[0] + '\0' + book[1]).encode('utf-8')).hexdigest()

    def _terminate_synthesis(self):
        if self.process is not None:
            process = self.process
            self.process = None
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
            self.emit({'event': 'synthesis_cancelled', 'generation': self.generation})
            if self.pending_output is not None:
                self.pending_output.unlink(missing_ok=True)
                self.pending_output = None
        if self.handle is not None:
            self.handle.close()
            self.handle = None

    def _release_player(self):
        if self.player is not None:
            player = self.player
            self.player = None
            try:
                player.stop()
            finally:
                player.close()

    def _clear_active(self):
        self.generation += 1
        self._terminate_synthesis()
        self._release_player()
        self.active = None
        self.stage = 'idle'

    def stop(self):
        self._clear_active()
        self.autoplay_armed = False
        self.emit({'event': 'stop', 'selected': self.selected[0] if self.selected else None})

    def seekTo(self, position_ms):
        """Buffered Seek in current playback milliseconds, independent of any screen.

        Never starts synthesis or a stopped session. A later checkpoint/tempo swap
        reads this player's observed position, retaining the requested location.
        """
        if type(position_ms) is not int or position_ms < 0:
            raise ValueError('seek position must be nonnegative integer milliseconds')
        if self.active is None or self.player is None:
            return False
        observed = self.player.status()
        if observed['mode'] not in ('playing', 'paused') or position_ms >= observed['length_ms']:
            return False
        try:
            if not self.player.seekTo(position_ms):
                return False
        except OSError as exc:
            self.last_error = 'seek audio device: ' + str(exc)
            self._clear_active()
            self.autoplay_armed = False
            raise
        self.stage = observed['mode']
        self.emit({'event': 'seek', 'position_ms': position_ms, 'mode': self.stage,
                   'buffered_ms': observed['length_ms'], 'generation': self.generation})
        return True

    def close(self):
        self._clear_active()
        # A session gets a private mkdtemp directory. Its in-memory cache cannot
        # be reused after shutdown, so release the large PCM files but retain
        # small diagnostics for post-mortem inspection.
        for wav in self.folder.glob('*.wav'):
            try:
                wav.unlink()
            except OSError as exc:
                self.emit({'event': 'cache_cleanup_failed', 'file': wav.name, 'error': str(exc)})
        self.cache.clear()
        self.base_cache.clear()

    def event(self, event, value):
        if event == 'play':
            self.emit({'event': 'game_play_requested',
                       'selected': self.selected[0] if self.selected else None})
            self.play_selected()
        elif event == 'book':
            self.selected = value
            self.emit({'event': 'selected', 'title': value[0],
                       'active_title': self.active[0] if self.active else None})
            if self.active is None and self.autoplay_armed:
                self.play_selected()
        elif event == 'close':
            self.emit({'event': 'document_closed',
                       'active_title': self.active[0] if self.active else None})
        elif event in ('reset', 'invalid'):
            self.selected = None
            self.emit({'event': 'document_' + event,
                       'active_title': self.active[0] if self.active else None})

    def command(self, name):
        if name == 'play':
            self.play_selected()
        elif name == 'pause_toggle':
            if self.player is None:
                return
            mode = self.player.status()['mode']
            if mode == 'playing':
                self.player.pause()
                self.stage = 'paused'
                self.emit({'event': 'paused', 'position_ms': self.player.status()['position_ms']})
            elif mode == 'paused':
                self.player.resume()
                self.stage = 'playing'
                self.emit({'event': 'resumed', 'position_ms': self.player.status()['position_ms']})
        elif name == 'stop':
            self.stop()
        else:
            raise ValueError('unknown command')

    def play_selected(self):
        if self.selected is None:
            return
        if self.active == self.selected:
            if self.stage == 'paused':
                self.command('pause_toggle')
            return
        self._clear_active()
        self.active = self.selected
        self.autoplay_armed = not self.manual_play
        key = self.identity(self.active)
        wav = self.cache.get(key)
        if wav is not None and wav.is_file():
            self._start_player(wav)
            self.emit({'event': 'cache_hit', 'title': self.active[0]})
            return
        base = self.base_cache.get(key)
        if base is not None and base.is_file():
            self._start_tempo(key, base)
            return
        text = self.plain(self.active[1])
        if not text:
            self.active = None
            return
        source = self.folder / f'{key}.txt'
        wav = self.folder / f'{key}.{self.generation}.wav'
        source.write_text(text, encoding='utf-8')
        self.handle = (self.folder / f'{key}.synthesis.log').open('wb')
        self.pending_output = wav
        command = [self.args.python, str(self.args.reader), '--config', str(self.args.config), '--speed', '1',
                   '--text-file', str(source), '--output', str(wav)]
        try:
            self.process = self.popen(command, stdin=subprocess.DEVNULL,
                                      stdout=self.handle, stderr=subprocess.STDOUT,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except BaseException:
            self.handle.close()
            self.handle = None
            self.active = None
            raise
        self.stage = 'synthesizing'
        self.synthesis_started = time.monotonic()
        self.emit({'event': 'synthesizing', 'title': self.active[0],
                   'generation': self.generation, 'pid': getattr(self.process, 'pid', None)})

    def _start_tempo(self, key, base):
        if getattr(self.args, 'speed', 1) == 1:
            self.cache[key] = base
            self._start_player(base)
            return
        output = self.folder / f'{key}.{self.generation}.tempo.wav'
        self.pending_output = output
        self.handle = (self.folder / f'{key}.tempo.log').open('wb')
        command = [getattr(self.args, 'ffmpeg', 'ffmpeg'), '-nostdin', '-hide_banner',
                   '-loglevel', 'error', '-i', str(base), '-af', f'atempo={self.args.speed}',
                   '-c:a', 'pcm_s16le', str(output)]
        try:
            self.process = self.popen(command, stdin=subprocess.DEVNULL,
                                      stdout=self.handle, stderr=subprocess.STDOUT,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except BaseException:
            self.handle.close()
            self.handle = None
            self.active = None
            raise
        self.stage = 'tempo'
        self.emit({'event': 'tempo', 'speed': self.args.speed,
                   'pid': getattr(self.process, 'pid', None)})

    def _start_player(self, wav):
        player = self.player_factory(wav)
        try:
            player.play()
        except BaseException:
            player.close()
            raise
        self.player = player
        self.stage = 'playing'
        self.emit({'event': 'playing', 'title': self.active[0],
                   'length_ms': player.status()['length_ms']})

    def tick(self):
        if self.process is not None and self.process.poll() is not None:
            process = self.process
            code = process.poll()
            key = self.identity(self.active) if self.active is not None else None
            stage = self.stage
            wav = self.pending_output
            elapsed = time.monotonic() - self.synthesis_started
            self.process = None
            if self.handle is not None:
                self.handle.close()
                self.handle = None
            self.pending_output = None
            if code == 0 and key and wav.is_file():
                if stage == 'synthesizing':
                    self.base_cache[key] = wav
                    self.emit({'event': 'synthesized', 'seconds': round(elapsed, 3),
                               'title': self.active[0]})
                    self._start_tempo(key, wav)
                else:
                    self.cache[key] = wav
                    self.emit({'event': 'tempo_ready', 'speed': self.args.speed})
                    self._start_player(wav)
            else:
                self.last_error = f'{stage} exit {code}'
                self.emit({'event': 'processing_failed', 'stage': stage, 'exit_code': code})
                if wav is not None:
                    wav.unlink(missing_ok=True)
                self.active = None
                self.stage = 'idle'
                self.autoplay_armed = False
        if self.player is not None and self.player.status()['mode'] == 'finished':
            self.player.close()
            self.player = None
            self.emit({'event': 'finished', 'title': self.active[0]})
            self.active = None
            self.stage = 'idle'
            self.autoplay_armed = False

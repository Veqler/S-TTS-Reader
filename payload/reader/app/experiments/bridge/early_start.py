"""Opt-in early playback for long books; the RC1 session remains the default."""
from __future__ import annotations

import subprocess
import time
import wave

if __package__:
    from .session import BackgroundSession
else:
    from session import BackgroundSession


def join_pcm(prefix, tail, destination):
    temporary = destination.with_suffix('.writing')
    try:
        with wave.open(str(prefix), 'rb') as first, wave.open(str(tail), 'rb') as second:
            format_a = (first.getnchannels(), first.getsampwidth(), first.getframerate(), first.getcomptype())
            format_b = (second.getnchannels(), second.getsampwidth(), second.getframerate(), second.getcomptype())
            if format_a != format_b or format_a[1] != 2 or format_a[3] != 'NONE':
                raise ValueError('progressive WAV formats differ')
            with wave.open(str(temporary), 'wb') as output:
                output.setparams(first.getparams())
                output.writeframes(first.readframes(first.getnframes()))
                output.writeframes(second.readframes(second.getnframes()))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


class EarlySession(BackgroundSession):
    PREFIX_CHUNKS = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.early_key = None
        self.early_prefix = None
        self.early_tail = None
        self.early_prefix_ms = 0
        self.early_started = None
        self.early_offset = 0
        self.progressive_total_unknown = False

    def _clear_active(self):
        super()._clear_active()
        self.early_key = None
        self.early_prefix = None
        self.early_tail = None
        self.early_prefix_ms = 0
        self.early_started = None
        self.early_offset = 0
        self.progressive_total_unknown = False

    def play_selected(self):
        if self.selected is None or self.active == self.selected:
            return super().play_selected()
        from experiments.tts.reader import chunks
        text = self.plain(self.selected[1])
        key = self.identity(self.selected)
        if (getattr(self.args, 'speed', 1) != 1 or
                len(chunks(text)) <= self.PREFIX_CHUNKS or
                key in self.base_cache or key in self.cache):
            return super().play_selected()
        self._clear_active()
        self.active = self.selected
        self.autoplay_armed = not self.manual_play
        generation = self.generation
        self.early_key = key
        self.early_prefix = self.folder / f'{key}.{generation}.prefix.wav'
        self.early_tail = self.folder / f'{key}.{generation}.tail.wav'
        source = self.folder / f'{key}.txt'
        source.write_text(text, encoding='utf-8')
        self.handle = (self.folder / f'{key}.early.log').open('wb')
        self.pending_output = self.early_tail
        command = [self.args.python, str(self.args.reader.with_name('early_reader.py')),
                   '--config', str(self.args.config), '--text-file', str(source),
                   '--prefix-output', str(self.early_prefix),
                   '--tail-output', str(self.early_tail),
                   '--prefix-chunks', str(self.PREFIX_CHUNKS)]
        try:
            self.process = self.popen(command, stdin=subprocess.DEVNULL,
                                      stdout=self.handle, stderr=subprocess.STDOUT,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except BaseException:
            self.handle.close()
            self.handle = None
            self.active = None
            self.early_key = None
            raise
        self.stage = 'synthesizing'
        self.early_started = time.monotonic()
        self.progressive_total_unknown = True
        self.emit({'event': 'early_synthesizing', 'title': self.active[0],
                   'generation': generation, 'pid': getattr(self.process, 'pid', None)})

    def _start_full(self, full):
        previous = self.player
        observed = previous.status() if previous is not None else None
        mode = observed['mode'] if observed is not None else 'playing'
        position = observed['position_ms'] if observed is not None else self.early_offset
        player = self.player_factory(full)
        try:
            if previous is not None and mode == 'playing':
                previous.pause()
            player.play(start_ms=position)
            if mode == 'paused':
                player.pause()
        except BaseException:
            player.close()
            if previous is not None and mode == 'playing':
                previous.resume()
            raise
        self.player = player
        self.stage = 'paused' if mode == 'paused' else 'playing'
        self.ui_playback_speed = 1
        self.progressive_total_unknown = False
        if previous is not None:
            previous.close()
        self.emit({'event': 'early_full_ready', 'position_ms': position,
                   'length_ms': player.status()['length_ms'],
                   'seconds_since_play_request': round(time.monotonic() - self.early_started, 3)})
        if getattr(self.args, 'speed', 1) != 1 and hasattr(self, 'live_tempo'):
            self.live_tempo.request(self.args.speed)

    def tick(self):
        if self.early_key is None:
            return super().tick()
        if self.player is None and self.early_prefix is not None and self.early_prefix.is_file():
            player = self.player_factory(self.early_prefix)
            try:
                player.play()
            except BaseException:
                player.close()
                raise
            self.player = player
            self.stage = 'playing'
            self.ui_playback_speed = 1
            self.early_prefix_ms = player.status()['length_ms']
            self.emit({'event': 'early_playing', 'title': self.active[0],
                       'prefix_length_ms': self.early_prefix_ms,
                       'seconds_to_first_audio': round(time.monotonic() - self.early_started, 3)})
            self.early_prefix = None  # never open it twice while tail is pending
        process = self.process
        if process is not None and process.poll() is not None:
            code = process.poll()
            self.process = None
            if self.handle is not None:
                self.handle.close()
                self.handle = None
            self.pending_output = None
            if code != 0 or self.early_tail is None or not self.early_tail.is_file():
                self.last_error = f'early synthesis exit {code}'
                self.emit({'event': 'processing_failed', 'stage': 'early_synthesis', 'exit_code': code})
                self._clear_active()
                self.autoplay_armed = False
                return
            prefix = self.folder / f'{self.early_key}.{self.generation}.prefix.wav'
            full = self.folder / f'{self.early_key}.{self.generation}.wav'
            try:
                join_pcm(prefix, self.early_tail, full)
                self.base_cache[self.early_key] = full
                if self.args.speed == 1:
                    self.cache[self.early_key] = full
                self._start_full(full)
                for fragment in (prefix, self.early_tail):
                    try:
                        fragment.unlink(missing_ok=True)
                    except OSError as exc:
                        self.emit({'event': 'early_fragment_cleanup_failed',
                                   'file': fragment.name, 'error': str(exc)})
            except (OSError, ValueError) as exc:
                self.last_error = str(exc)
                self.emit({'event': 'processing_failed', 'stage': 'early_join', 'error': str(exc)})
                self._clear_active()
                self.autoplay_armed = False
                return
            self.early_key = None
            self.early_tail = None
        if self.early_key is not None and self.player is not None:
            if self.player.status()['mode'] == 'finished':
                self.player.close()
                self.player = None
                self.early_offset = self.early_prefix_ms
                self.stage = 'synthesizing'
                self.emit({'event': 'early_buffering', 'position_ms': self.early_offset})
        if self.early_key is None:
            super().tick()

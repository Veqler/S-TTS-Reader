"""Opt-in persistent Silero session; RC1 and the accepted early mode stay intact."""
from __future__ import annotations

import json
from pathlib import Path
import re
import secrets
import subprocess
import time
import wave

if __package__:
    from .paragraph_alignment import ParagraphLayout, ParagraphTiming
    from .session import BackgroundSession
    from .tts_language import configured_languages, audio_identity, current_game_text_settings, document_language, game_text_language, model_settings
    from .voice_alignment import audio_to_text, text_to_audio, valid_alignment
    from .voice_preferences import save_choice
else:
    from paragraph_alignment import ParagraphLayout, ParagraphTiming
    from session import BackgroundSession
    from tts_language import configured_languages, audio_identity, current_game_text_settings, document_language, game_text_language, model_settings
    from voice_alignment import audio_to_text, text_to_audio, valid_alignment
    from voice_preferences import save_choice


class WarmSession(BackgroundSession):
    """Own one preloaded worker and promote complete cumulative WAV checkpoints."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.worker = None
        self.worker_log = None
        self.service_state = 'Starting'
        self.restart_count = 0
        self.restart_due = 0.0
        self.warm_id = None
        self.warm_key = None
        self.warm_sent = False
        self.warm_stage = None
        self.warm_offset = 0
        self.warm_started = None
        self.warm_speed = 1.0
        self.warm_language = 'ru'
        self.warm_voice = self.args.voice
        self.progressive_total_unknown = False
        self.buffer_count = 0
        self.voice_resume_fraction = None
        self.voice_resume_text_fraction = None
        self.voice_resume_text_chars = None
        self.voice_resume_book = None
        self.voice_resume_due = None
        self.voice_resume_requested = False
        self.alignment_cache = {}
        self.paragraph_cache = {}
        self.paragraph_layout = None
        self.paragraph_timing = None
        self._launch_worker()

    def _launch_worker(self):
        (self.folder / 'ready.json').unlink(missing_ok=True)
        self.worker_log = (self.folder / 'warm-worker.log').open('ab')
        command = [self.args.python, str(self.args.reader.with_name('warm_worker.py')),
                   '--config', str(self.args.config), '--root', str(self.folder),
                   '--ffmpeg', str(getattr(self.args, 'ffmpeg', 'ffmpeg'))]
        config = getattr(self.args, 'tts_config', None)
        if config is not None and config.get('models'):
            preferred = config.get('preload_language')
            if preferred not in configured_languages(config):
                preferred = self._game_text_language()
            if preferred in configured_languages(config):
                command.extend(('--preload-language', preferred))
        try:
            self.worker = self.popen(command, stdin=subprocess.PIPE,
                                     stdout=self.worker_log, stderr=subprocess.STDOUT,
                                     text=True,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except BaseException:
            self.worker_log.close()
            self.worker_log = None
            raise
        self.service_state = 'Starting'
        self.service_started = time.monotonic()
        self.emit({'event': 'warm_service', 'state': 'Starting',
                   'pid': getattr(self.worker, 'pid', None)})

    def _send(self, command):
        if self.worker is None or self.worker.poll() is not None:
            return False
        try:
            self.worker.stdin.write(json.dumps(command, ensure_ascii=False) + '\n')
            self.worker.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def _clear_active(self):
        if self.warm_id is not None and self.warm_sent:
            self._send({'cmd': 'cancel'})
        self.warm_id = None
        self.warm_key = None
        self.warm_sent = False
        self.warm_stage = None
        self.warm_offset = 0
        self.warm_started = None
        self.progressive_total_unknown = False
        self.paragraph_layout = None
        self.paragraph_timing = None
        super()._clear_active()

    def visible_paragraph(self, snapshot):
        if (self.paragraph_layout is not None and self.paragraph_timing is not None and
                snapshot['selected_is_active'] and snapshot['state'] in ('playing', 'paused')):
            return self.paragraph_timing.capture(self.paragraph_layout,
                snapshot['position_ms'], snapshot['buffered_ms'])
        return None

    def _promote_paragraph_timing(self, wav, name):
        self.paragraph_timing = None
        if self.paragraph_layout is None:
            return
        filename = 'paragraphs.json' if name == 'full' else f'{name}.paragraphs.json'
        try:
            data = json.loads(wav.with_name(filename).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return  # Early and legacy workers can supply audio without paragraph markers.
        count = len(self.paragraph_layout.ranges)
        timing = ParagraphTiming.from_sidecar(data, count)
        if timing is None or (name == 'full' and len(timing.starts) != count):
            return
        self.paragraph_timing = timing
        if name == 'full':
            self.paragraph_cache[self.warm_key] = self.paragraph_layout, self.paragraph_timing

    def _game_text_language(self):
        source = getattr(self.args, 'text_language_file', None)
        if source is None:
            return None
        if getattr(self.args, 'auto_text_settings', False):
            source = current_game_text_settings(source.parent)
        return game_text_language(source)

    def _language_for(self, book):
        config = getattr(self.args, 'tts_config', None)
        if config is None:
            return 'ru'
        available = configured_languages(config)
        fallback = self._game_text_language()
        if fallback not in available:
            fallback = available[0]
        language = document_language(self.plain(book[1]),
                                     getattr(self.args, 'language_mode', 'auto'),
                                     fallback=fallback or 'ru')
        return language if language in available else fallback

    def selected_voice(self, language):
        config = getattr(self.args, 'tts_config', None)
        if config is None:
            return self.args.voice
        return model_settings(config, language)['voice']

    def missing_voice_language(self):
        language = self._game_text_language()
        config = getattr(self.args, 'tts_config', None)
        if (language is not None and config is not None and
                language not in configured_languages(config)):
            return language
        return None

    def cycle_voice(self, step):
        if self.selected is None or self.missing_voice_language():
            return False
        language = self._language_for(self.selected)
        config = getattr(self.args, 'tts_config', None)
        if config is None:
            return False
        settings = model_settings(config, language)
        choices = settings.get('voices', [settings['voice']])
        if len(choices) < 2:
            return False
        if self.active is not None:
            if (self.selected != self.active or self.player is None or
                    self.progressive_total_unknown):
                return False
            observed = self.player.status()
            if observed['mode'] != 'paused' or observed['length_ms'] <= 0:
                return False
            fraction = min(1.0, observed['position_ms'] / observed['length_ms'])
            alignment = self.alignment_cache.get(self.identity(self.active))
            self.voice_resume_text_fraction = (
                audio_to_text(fraction, alignment) if alignment else None)
            self.voice_resume_text_chars = (
                round(self.voice_resume_text_fraction * alignment[-1]['characters'])
                if alignment else None)
            tempo = getattr(self, 'live_tempo', None)
            if tempo is not None:
                tempo.cancel()
            self._clear_active()
            self.autoplay_armed = False
            self.voice_resume_fraction = fraction
            self.voice_resume_book = self.selected
        elif self.voice_resume_fraction is None or self.voice_resume_book != self.selected:
            self.voice_resume_fraction = 0.0
            self.voice_resume_text_fraction = 0.0
            self.voice_resume_text_chars = 0
            self.voice_resume_book = self.selected
            self.voice_resume_requested = False
        current = choices.index(settings['voice'])
        settings['voice'] = choices[(current + step) % len(choices)]
        preferences = getattr(self.args, 'voice_prefs_file', None)
        if preferences is not None:
            try:
                save_choice(preferences, language, settings['voice'], config)
            except OSError as exc:
                self.emit({'event': 'voice_preferences_save_failed', 'error': str(exc)})
        self.voice_resume_due = time.monotonic() + 1.5
        self.emit({'event': 'voice_changed', 'language': language,
                   'voice': settings['voice'], 'applies': 'next_play',
                   'resume_fraction': self.voice_resume_fraction,
                   'synthesis_debounce_seconds': 1.5})
        return True

    def stop(self):
        self.voice_resume_fraction = None
        self.voice_resume_text_fraction = None
        self.voice_resume_text_chars = None
        self.voice_resume_book = None
        self.voice_resume_due = None
        self.voice_resume_requested = False
        super().stop()

    def _start_player(self, wav, resume_fraction=None):
        if self.voice_resume_fraction is None:
            return super()._start_player(wav)
        player = self.player_factory(wav)
        try:
            length = player.status()['length_ms']
            if length <= 0:
                raise ValueError('new voice has no playable audio')
            alignment = self.alignment_cache.get(self.identity(self.active))
            fraction = (resume_fraction if resume_fraction is not None else
                        text_to_audio(self.voice_resume_text_fraction, alignment)
                        if alignment and self.voice_resume_text_fraction is not None else
                        self.voice_resume_fraction)
            position = min(max(0, length - 1), round(length * fraction))
            player.play(start_ms=position, start_paused=not self.voice_resume_requested)
        except BaseException:
            player.close()
            raise
        self.player = player
        self.stage = 'playing' if self.voice_resume_requested else 'paused'
        self.voice_resume_fraction = None
        self.voice_resume_text_fraction = None
        self.voice_resume_text_chars = None
        self.voice_resume_book = None
        self.voice_resume_due = None
        self.voice_resume_requested = False
        self.emit({'event': 'voice_resume_playing', 'position_ms': position,
                   'length_ms': length, 'title': self.active[0]})

    def identity(self, book):
        config = getattr(self.args, 'tts_config', None)
        if config is None:
            return super().identity(book)
        language = self._language_for(book)
        return audio_identity(book[0], book[1], language,
                              model_settings(config, language))

    def play_selected(self):
        if self.voice_resume_fraction is not None and self.selected != self.voice_resume_book:
            self.voice_resume_fraction = None
            self.voice_resume_text_fraction = None
            self.voice_resume_text_chars = None
            self.voice_resume_book = None
            self.voice_resume_due = None
            self.voice_resume_requested = False
        elif self.voice_resume_fraction is not None:
            if self.voice_resume_due is not None:
                self.voice_resume_requested = True
                if time.monotonic() < self.voice_resume_due:
                    return
                self.voice_resume_due = None
            elif self.active == self.selected and self.stage in ('synthesizing', 'tempo'):
                self.voice_resume_requested = True
                return
        if self.selected is None or self.active == self.selected:
            return super().play_selected()
        missing_language = self.missing_voice_language()
        if missing_language:
            self.emit({'event': 'voice_pack_missing', 'language': missing_language})
            return
        language = self._language_for(self.selected)
        config = getattr(self.args, 'tts_config', None)
        settings = model_settings(config, language) if config is not None else None
        if language == 'en' and settings is None:
            raise ValueError('English model is not configured')
        key = self.identity(self.selected)
        if (key in self.cache and self.cache[key].is_file()) or (
                key in self.base_cache and self.base_cache[key].is_file()):
            super().play_selected()
            if self.active == self.selected and key in self.paragraph_cache:
                self.paragraph_layout, self.paragraph_timing = self.paragraph_cache[key]
            return
        content = self.plain(self.selected[1])
        if not content:
            return
        self._clear_active()
        self.active = self.selected
        self.autoplay_armed = not self.manual_play
        self.warm_id = secrets.token_hex(8)
        self.warm_key = key
        self.warm_speed = self.args.speed
        self.warm_language = language
        self.warm_voice = settings['voice'] if settings is not None else self.args.voice
        self.warm_started = time.monotonic()
        self.progressive_total_unknown = True
        self.stage = 'synthesizing'
        (self.folder / f'job-{self.warm_id}.txt').write_text(content, encoding='utf-8')
        self.paragraph_layout = ParagraphLayout.from_html(self.active[1], content, by_sentence=True)
        if self.paragraph_layout is not None:
            try:
                (self.folder / f'job-{self.warm_id}.paragraph-input.json').write_text(
                    json.dumps({'sentences': self.paragraph_layout.sentences}, ensure_ascii=False),
                    encoding='utf-8')
            except OSError as exc:
                self.paragraph_layout = None
                self.emit({'event': 'paragraph_input_error', 'error': str(exc)})
        self.emit({'event': 'warm_queued', 'title': self.active[0],
                   'service_state': self.service_state, 'characters': len(content)})
        if self.service_state == 'Ready':
            self._dispatch()

    def _dispatch(self):
        if self.warm_id is None or self.warm_sent or self.service_state != 'Ready':
            return
        command = {'cmd': 'play', 'id': self.warm_id,
                   'speed': self.warm_speed, 'voice': self.warm_voice,
                   'language': self.warm_language}
        if self.voice_resume_text_chars is not None:
            command['resume_character'] = self.voice_resume_text_chars
        self.warm_sent = self._send(command)
        if self.warm_sent:
            self.emit({'event': 'warm_synthesizing', 'title': self.active[0],
                       'speed': self.warm_speed,
                       'queue_wait_seconds': round(time.monotonic() - self.warm_started, 3)})

    def _worker_tick(self):
        worker = self.worker
        if (worker is not None and worker.poll() is None and
                self.service_state == 'Starting' and
                time.monotonic() - self.service_started > 30):
            self.emit({'event': 'warm_service', 'state': 'Error',
                       'error': 'model preload timeout'})
            worker.terminate()
        if worker is not None and worker.poll() is not None:
            code = worker.poll()
            self.worker = None
            if self.worker_log is not None:
                self.worker_log.close()
                self.worker_log = None
            self.service_state = 'Error'
            self.last_error = f'warm worker exit {code}'
            self.emit({'event': 'warm_service', 'state': 'Error', 'exit_code': code})
            if self.warm_id is not None:
                self._clear_active()
                self.autoplay_armed = False
                self.voice_resume_fraction = None
                self.voice_resume_text_fraction = None
                self.voice_resume_text_chars = None
                self.voice_resume_book = None
                self.voice_resume_due = None
                self.voice_resume_requested = False
            if self.restart_count < 2:
                self.restart_count += 1
                self.restart_due = time.monotonic() + self.restart_count
        if self.worker is None and self.restart_due and time.monotonic() >= self.restart_due:
            self.restart_due = 0.0
            try:
                self._launch_worker()
            except OSError as exc:
                self.service_state = 'Error'
                self.last_error = str(exc)
                self.emit({'event': 'warm_service', 'state': 'Error', 'error': str(exc)})
        if (self.service_state == 'Starting' and
                (self.folder / 'ready.json').is_file() and self.worker is not None):
            self.service_state = 'Ready'
            self.last_error = None
            self.emit({'event': 'warm_service', 'state': 'Ready',
                       'startup': json.loads((self.folder / 'ready.json').read_text(encoding='utf-8'))})
        self._dispatch()

    def _promote(self, wav: Path, name: str):
        if name == 'full' and self.warm_key is not None:
            try:
                points = json.loads((wav.parent / 'alignment.json').read_text(encoding='utf-8'))
                if valid_alignment(points):
                    self.alignment_cache[self.warm_key] = points
            except (OSError, ValueError):
                pass  # Older cached WAVs retain the previous time-fraction fallback.
        if self.voice_resume_fraction is not None:
            if name != 'full':
                if self.voice_resume_text_chars is None:
                    return False
                try:
                    points = json.loads((wav.parent / f'{name}.alignment.json').read_text(encoding='utf-8'))
                    if not valid_alignment(points) or points[-1]['characters'] < self.voice_resume_text_chars:
                        return False
                    with wave.open(str(wav), 'rb') as stream:
                        duration_ms = stream.getnframes() * 1000 / stream.getframerate()
                    position_fraction = text_to_audio(
                        self.voice_resume_text_chars / points[-1]['characters'], points)
                    if duration_ms * (1 - position_fraction) < 4000:
                        return False  # Let the worker build enough tail before playback.
                except (OSError, ValueError, EOFError, ZeroDivisionError):
                    return False
                self._start_player(wav, resume_fraction=position_fraction)
            else:
                self._start_player(wav)
            self.ui_playback_speed = self.warm_speed
            self.warm_stage = name
            return True
        previous = self.player
        observed = previous.status() if previous is not None else None
        mode = observed['mode'] if observed is not None else 'playing'
        position = observed['position_ms'] if observed is not None else self.warm_offset
        player = self.player_factory(wav)
        try:
            if previous is not None and mode == 'playing':
                previous.pause()
            player.play(start_ms=position, start_paused=(mode == 'paused'))
        except BaseException:
            player.close()
            if previous is not None and mode == 'playing':
                previous.resume()
            raise
        self.player = player
        if previous is not None:
            previous.close()
        self.stage = 'paused' if mode == 'paused' else 'playing'
        self.ui_playback_speed = self.warm_speed
        self.warm_stage = name
        self.emit({'event': 'warm_checkpoint_playing', 'name': name,
                   'position_ms': position, 'length_ms': player.status()['length_ms'],
                   'seconds_since_play_request': round(time.monotonic() - self.warm_started, 3)})
        return True

    def _ready_checkpoint(self, folder):
        if (folder / 'full.wav').is_file():
            return 'full'
        try:
            data = json.loads((folder / 'progress.json').read_text(encoding='utf-8'))
        except FileNotFoundError:
            # Compatibility with workers that publish only the named checkpoints.
            eligible = ('first', 'middle', 'resume')
            ready = [((folder / f'{name}.wav').stat().st_mtime_ns, index, name)
                     for index, name in enumerate(eligible) if (folder / f'{name}.wav').is_file()]
            return max(ready)[2] if ready else None
        except (OSError, ValueError):
            return None
        name = data.get('checkpoint') if isinstance(data, dict) else None
        if (isinstance(name, str) and
                (name in ('first', 'middle', 'resume') or re.fullmatch(r'progress-[1-9][0-9]{0,6}', name)) and
                (folder / f'{name}.wav').is_file()):
            return name
        return None

    def tick(self):
        self._worker_tick()
        if self.voice_resume_due is not None and time.monotonic() >= self.voice_resume_due:
            self.voice_resume_due = None
            if self.selected == self.voice_resume_book and self.active is None:
                self.play_selected()
            elif self.selected != self.voice_resume_book:
                self.voice_resume_fraction = None
                self.voice_resume_text_fraction = None
                self.voice_resume_text_chars = None
                self.voice_resume_book = None
                self.voice_resume_requested = False
        if self.warm_id is None:
            return super().tick()
        folder = self.folder / f'job-{self.warm_id}'
        error = folder / 'error.json'
        if error.is_file():
            self.last_error = error.read_text(encoding='utf-8')[:500]
            self.emit({'event': 'warm_generation_failed', 'error': self.last_error})
            self._clear_active()
            self.autoplay_armed = False
            self.voice_resume_fraction = None
            self.voice_resume_text_fraction = None
            self.voice_resume_text_chars = None
            self.voice_resume_book = None
            self.voice_resume_due = None
            self.voice_resume_requested = False
            return
        name = self._ready_checkpoint(folder)
        if name is not None and name != self.warm_stage:
            if name.startswith('progress-') and self.player is not None:
                status = self.player.status()
                if (status['mode'] in ('playing', 'paused') and
                        status['length_ms'] - status['position_ms'] > 1200):
                    return  # Keep the current device until its buffer is nearly consumed.
            wav = folder / f'{name}.wav'
            try:
                if not self._promote(wav, name):
                    return
            except FileNotFoundError:
                if not name.startswith('progress-'):
                    raise
                return  # The worker advanced the rolling checkpoints before this read.
            self._promote_paragraph_timing(wav, name)
            if name == 'full':
                self.base_cache[self.warm_key] = folder / 'full.base.wav'
                self.cache[self.warm_key] = folder / 'full.wav'
                self.progressive_total_unknown = False
                self.warm_id = None
                if self.args.speed != self.warm_speed and hasattr(self, 'live_tempo'):
                    self.live_tempo.request(self.args.speed)
                return
        if self.player is not None and self.player.status()['mode'] == 'finished':
            self.warm_offset = self.player.status()['length_ms']
            self.player.close()
            self.player = None
            self.stage = 'synthesizing'
            self.buffer_count += 1
            self.emit({'event': 'warm_buffering', 'position_ms': self.warm_offset,
                       'count': self.buffer_count})

    def close(self):
        self._clear_active()
        if self.worker is not None:
            self._send({'cmd': 'shutdown'})
            try:
                self.worker.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.worker.terminate()
                try:
                    self.worker.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.worker.kill()
                    self.worker.wait(timeout=2)
            self.worker.stdin.close()
            self.worker = None
        if self.worker_log is not None:
            self.worker_log.close()
            self.worker_log = None
        super().close()
        for pattern in ('job-*.txt', 'job-*/*.wav'):
            for file in self.folder.glob(pattern):
                try:
                    file.unlink()
                except OSError as exc:
                    self.emit({'event': 'warm_cleanup_failed', 'file': file.name,
                               'error': str(exc)})

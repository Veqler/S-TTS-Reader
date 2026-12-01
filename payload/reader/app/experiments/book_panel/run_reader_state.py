"""Opt-in live snapshots; accepted command-only reader stays unchanged."""
from command_bridge import PanelFrames
import bridge
from player_controls import PlayerControls
from tw3se_player_state import LatestStatePublisher, TOKEN
from live_speed import LiveTempo
from single_instance import ReaderLock
from queue import SimpleQueue, Empty
import subprocess
import time
import re


def effective_shortcut_scans(snapshot, config):
    """The caption follows the selected document action, including background audio."""
    primary = (config.pause_scan if snapshot.get('selected_action') in ('pause', 'resume')
               else config.play_scan)
    return [primary, config.stop_scan]


class StateFrames(PanelFrames):
    SETTINGS = {'W3TTS_P5_VOLUME_UP': 'volume_up', 'W3TTS_P5_VOLUME_DOWN': 'volume_down',
                'W3TTS_P5_SPEED_UP': 'speed_up', 'W3TTS_P5_SPEED_DOWN': 'speed_down',
                'W3TTS_P5_VOICE_UP': 'voice_up', 'W3TTS_P5_VOICE_DOWN': 'voice_down',
                'W3TTS_SEARCH_FOCUS': 'search_focus', 'W3TTS_SEARCH_BLUR': 'search_blur'}

    def line(self, line):
        marker = line.removeprefix('[Script] ')
        if marker.startswith('W3TTS_SHORTCUT_UI|'):
            token = marker.split('|', 1)[1]
            if TOKEN.fullmatch(token):
                self.emit('shortcut_ui', token)
            return
        marker = line.removeprefix('[Script] ')
        if marker.startswith('W3TTS_P5_SEEK|'):
            parts = marker.split('|')[1:]
            valid = (len(parts) == 4 and TOKEN.fullmatch(parts[0]) and
                     all(re.fullmatch(r'(?:0|[1-9][0-9]{0,9})', p) for p in parts[1:]))
            if self.step is not None or not valid:
                self.reset()
                self.emit('invalid', None)
            else:
                generation, speed, position = map(int, parts[1:])
                if generation > 2**31-1 or position > 2**31-1 or not 70 <= speed <= 170 or speed % 10:
                    self.emit('invalid', None)
                else:
                    self.emit('panel_seek', (parts[0], generation, speed, position))
            return
        if marker in self.SETTINGS:
            if self.step is not None:
                self.reset()
                self.emit('invalid', None)
            else:
                self.emit(self.SETTINGS[marker], None)
            return
        if marker.startswith('W3TTS_P5_UI|'):
            token = marker.split('|', 1)[1]
            if self.step is not None or not TOKEN.fullmatch(token):
                self.reset()
                self.emit('invalid', None)
            else:
                self.emit('panel_ui', token)
            return
        super().line(line)


def attach_state(session, publisher_factory=LatestStatePublisher):
    controls = PlayerControls(session)
    original_event, original_tick, original_close = session.event, session.tick, session.close
    original_command = session.command
    original_player_factory = getattr(session, 'player_factory', None)
    original_start_player = getattr(session, '_start_player', None)
    errors = SimpleQueue()
    publisher = publisher_factory(on_error=errors.put)
    token = None
    last_publish = 0.0
    volume_percent = 100
    speed_cache = {}
    live_tempo = LiveTempo(session, speed_cache)
    session.live_tempo = live_tempo
    session.ui_volume_percent = volume_percent
    session.search_focused = False

    def player_factory(path):
        player = original_player_factory(path)
        player.set_volume(volume_percent / 100)
        return player

    def start_player(path, **kwargs):
        original_start_player(path, **kwargs)
        session.ui_playback_speed = session.args.speed

    if original_player_factory is not None and original_start_player is not None:
        session.player_factory = player_factory
        session._start_player = start_player

    def command(name):
        if name == 'stop' or (name == 'play' and session.selected != session.active):
            live_tempo.cancel()
        return original_command(name)

    session.command = command

    def event(name, value):
        nonlocal token, volume_percent
        if name == 'shortcut_ui':
            session.shortcut_token = value
        elif name == 'search_focus':
            session.search_focused = True
        elif name == 'search_blur':
            session.search_focused = False
        elif name == 'panel_ui':
            token = value if session.selected is not None else None
        elif name == 'panel_seek':
            clicked_token, generation, speed, position = value
            active_speed = getattr(session, 'ui_playback_speed', session.args.speed)
            if (getattr(session.args, 'buffered_seek', False) and token is not None and
                    clicked_token == token and generation == session.generation and
                    session.selected is not None and session.selected == session.active and
                    not getattr(session, 'progressive_total_unknown', False) and
                    speed == round(active_speed * 100)):
                try:
                    if not session.seekTo(position):
                        session.emit({'event': 'seek_rejected', 'reason': 'outside_ready_audio'})
                except (OSError, ValueError) as exc:
                    session.emit({'event': 'seek_failed', 'error': str(exc)})
            else:
                session.emit({'event': 'seek_rejected', 'reason': 'stale_or_inactive'})
        elif name == 'panel_toggle':
            controls.toggle_selected()
        elif name == 'panel_stop':
            controls.stop()
        elif name in ('volume_up', 'volume_down'):
            next_volume = max(0, min(100, volume_percent + (10 if name == 'volume_up' else -10)))
            if next_volume != volume_percent:
                try:
                    if session.player is not None:
                        session.player.set_volume(next_volume / 100)
                    volume_percent = next_volume
                    session.ui_volume_percent = volume_percent
                    session.emit({'event': 'volume_changed', 'percent': volume_percent})
                except OSError as exc:
                    session.emit({'event': 'volume_change_failed', 'error': str(exc)})
        elif name in ('voice_up', 'voice_down'):
            if hasattr(session, 'cycle_voice'):
                session.cycle_voice(1 if name == 'voice_up' else -1)
        elif name in ('speed_up', 'speed_down'):
            if session.stage == 'tempo':
                session.emit({'event': 'speed_change_deferred', 'reason': 'tempo_in_progress'})
            else:
                old_speed = session.args.speed
                new_speed = round(max(7, min(17, round(old_speed * 10) +
                                (1 if name == 'speed_up' else -1))) / 10, 1)
                if new_speed != old_speed:
                    for key, path in session.cache.items():
                        speed_cache[(key, old_speed)] = path
                    session.args.speed = new_speed
                    session.cache = {key: path for (key, speed), path in speed_cache.items() if speed == new_speed}
                    session.emit({'event': 'speed_changed', 'configured_speed': new_speed,
                                  'active_speed': getattr(session, 'ui_playback_speed', None)
                                  if session.active else None})
                    try:
                        if (original_player_factory is not None and original_start_player is not None
                                and not getattr(session, 'progressive_total_unknown', False)):
                            live_tempo.request(new_speed)
                        elif getattr(session, 'progressive_total_unknown', False):
                            session.emit({'event': 'speed_change_deferred', 'reason': 'early_tail_pending'})
                    except (OSError, subprocess.SubprocessError) as exc:
                        session.emit({'event': 'live_speed_failed', 'error': str(exc)})
        else:
            # Bestiary can re-emit the same selected entry after a UI poll.
            # Keep that screen's token; a genuinely different document still
            # invalidates it before the next panel attaches.
            if name in ('close', 'reset', 'invalid') or (name == 'book' and value != session.selected):
                token = None
            if name == 'play' and session.selected != session.active:
                live_tempo.cancel()
            original_event(name, value)

    def tick():
        nonlocal last_publish
        original_tick()
        try:
            live_tempo.tick()
        except OSError as exc:
            session.emit({'event': 'live_speed_failed', 'error': str(exc)})
        while True:
            try:
                session.emit(errors.get_nowait())
            except Empty:
                break
        now = time.monotonic()
        if token is not None and now - last_publish >= .5:
            last_publish = now
            try:
                snapshot = controls.snapshot()
                if getattr(session.args, 'ui_language_protocol', False):
                    selected = getattr(session, 'selected', None)
                    language = (session._language_for(selected) if selected is not None
                                else 'ru')
                    snapshot['language'] = language
                    snapshot['voice'] = session.selected_voice(language)
                    config = getattr(session, 'hotkey_config', None)
                    if config is not None and getattr(session, 'shortcut_token', None) == token:
                        snapshot['shortcut_scans'] = effective_shortcut_scans(snapshot, config)
                publisher.publish(snapshot, token)
            except (ValueError, RuntimeError, OverflowError) as exc:
                session.emit({'event':'state_snapshot_error', 'error':str(exc)})

    def close():
        try:
            live_tempo.cancel()
            if not publisher.close():
                session.emit({'event':'state_worker_close_timeout'})
        finally:
            original_close()

    session.event, session.tick, session.close = event, tick, close
    return session


def main():
    with ReaderLock() as acquired:
        if not acquired:
            print('W3TTS reader is already running; second instance was not started.', flush=True)
            return 3
        original_factory = bridge.make_background
        bridge.Frames = StateFrames
        bridge.make_background = lambda args, folder: attach_state(original_factory(args, folder))
        return bridge.main()


if __name__ == '__main__':
    raise SystemExit(main())

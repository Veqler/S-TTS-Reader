"""Panel-facing controls for the existing BackgroundSession.

The selected document belongs to the book UI; active playback belongs to the
background session. Closing a book is intentionally not a player command.
"""
from __future__ import annotations
import csv
import os
from pathlib import Path
import re
import tempfile
import threading


CSV_FIELDS = (
    "version", "nonce", "sequence", "selected_id", "active_id", "state",
    "selected_action", "position_ms", "length_ms", "configured_speed",
    "can_pause_resume", "can_stop", "can_seek", "can_volume",
    "can_change_speed_live", "can_configure_speed_externally",
)


class CsvSnapshotWriter:
    """Atomically publish a fixed-schema status file for a future game reader.

    This only writes a file. WitcherScript LoadCSVDirect compatibility and a
    reverse channel must be established separately with an actual game test.
    """

    def __init__(self, path: str | Path, nonce: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", nonce):
            raise ValueError("nonce must be 8-64 ASCII letters, digits, _ or -")
        self.path = Path(path)
        self.nonce = nonce
        self.sequence = 0
        self._lock = threading.Lock()

    def publish(self, snapshot: dict) -> int:
        """Return the published sequence; an unknown measurement stays blank."""
        with self._lock:
            sequence = self.sequence + 1
            caps = snapshot["capabilities"]
            row = {
                "version": "1", "nonce": self.nonce, "sequence": str(sequence),
                "selected_id": (snapshot["selected"] or {}).get("id", ""),
                "active_id": (snapshot["active"] or {}).get("id", ""),
                "state": snapshot["state"],
                "selected_action": snapshot["selected_action"] or "",
                "position_ms": snapshot["position_ms"],
                "length_ms": snapshot["length_ms"],
                "configured_speed": snapshot["configured_speed"],
                "can_pause_resume": int(caps["pause_resume"]),
                "can_stop": int(caps["stop"]),
                "can_seek": int(caps["seek"]),
                "can_volume": int(caps["volume"]),
                "can_change_speed_live": int(caps["change_speed_live"]),
                "can_configure_speed_externally": int(caps["speed_from_external_config"]),
            }
            temp_path = None
            try:
                fd, temp_name = tempfile.mkstemp(prefix=".w3tts-state-", suffix=".tmp",
                                                 dir=self.path.parent)
                temp_path = Path(temp_name)
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\r\n")
                    writer.writeheader()
                    writer.writerow({key: "" if value is None else value
                                     for key, value in row.items()})
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_path, self.path)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
            self.sequence = sequence
            return sequence


class PlayerControls:
    def __init__(self, session):
        self.session = session

    @staticmethod
    def _book_ref(book):
        if book is None:
            return None
        from hashlib import sha256
        title, body = book
        return {"id": sha256((title + "\0" + body).encode("utf-8")).hexdigest(),
                "title": title}

    def toggle_selected(self):
        """Play selected book, or pause/resume if it is already playing."""
        session = self.session
        if session.selected is None:
            return self.snapshot()
        if session.selected == session.active:
            if session.player is not None:
                mode = session.player.status()["mode"]
                if mode in ("playing", "paused"):
                    session.command("pause_toggle")
                    return self.snapshot()
                if mode == "finished":
                    session.tick()  # reconcile natural completion before new Play
            elif session.stage in ("synthesizing", "tempo"):
                if getattr(session, 'voice_resume_fraction', None) is not None:
                    session.command('play')  # arm one start after the new voice is ready
                return self.snapshot()  # another click must not duplicate synthesis
        session.command("play")
        return self.snapshot()

    def stop(self):
        self.session.command("stop")
        return self.snapshot()

    def snapshot(self):
        """Read observed state; unknown duration/position are null, never guessed."""
        session = self.session
        selected = self._book_ref(session.selected)
        active = self._book_ref(session.active)
        current = selected is not None and active is not None and selected["id"] == active["id"]
        player_status = session.player.status() if session.player is not None else None
        if player_status is not None:
            state = player_status["mode"]
            position = player_status["position_ms"]
            length = (None if getattr(session, 'progressive_total_unknown', False)
                      else player_status["length_ms"])
        elif session.active is None:
            state, position, length = "idle", None, None
        elif session.stage in ("synthesizing", "tempo"):
            state, position, length = "preparing", None, None
        else:
            state, position, length = "unknown", None, None

        if current and state == "playing":
            action = "pause"
        elif current and state == "paused":
            action = "resume"
        elif current and state == "preparing":
            action = "preparing"
        elif selected is not None:
            action = "play"
        else:
            action = None

        speed = getattr(session.args, "speed", 1)
        speed = speed if (isinstance(speed, (int, float)) and not isinstance(speed, bool)
                          and 0.7 <= speed <= 1.7 and abs(speed * 10 - round(speed * 10)) < 1e-8) else None
        playback_speed = getattr(session, "ui_playback_speed", speed) if session.active is not None else speed
        volume_percent = getattr(session, "ui_volume_percent", None)
        seek_ready = bool(current and player_status is not None and
                          player_status['mode'] in ('playing', 'paused') and
                          not getattr(session, 'progressive_total_unknown', False))
        return {
            "selected": selected,
            "active": active,
            "selected_is_active": current,
            "state": state,
            "selected_action": action,
            "position_ms": position,
            "length_ms": length,
            "configured_speed": speed,
            "playback_speed": playback_speed,
            "volume_percent": volume_percent,
            "seek_protocol": bool(getattr(session.args, 'buffered_seek', False)),
            "buffered_ms": player_status['length_ms'] if player_status is not None else None,
            "generation": getattr(session, 'generation', 0),
            "can_seek": seek_ready,
            "capabilities": {
                "pause_resume": True,
                "stop": True,
                "seek": seek_ready,
                "volume": volume_percent is not None,
                "change_speed_live": False,
                "speed_from_external_config": speed is not None,
            },
            "error": session.last_error,
        }

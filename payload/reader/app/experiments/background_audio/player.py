"""Background PCM WAV playback with device-level pause and resume on Windows.

waveOut is used here because it retains the exact device position when paused.
The caller owns one Player per audio fragment and must close it after use.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import sys
import threading
import wave

WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
TIME_MS = 1
TIME_SAMPLES = 2
TIME_BYTES = 4
WHDR_DONE = 1
MAX_WAV_BYTES = 256 * 1024 * 1024


class WaveFormat(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
                ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
                ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                ("cbSize", wintypes.WORD)]


class WaveHeader(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


class MMTime(ctypes.Structure):
    _fields_ = [("wType", wintypes.UINT), ("value", wintypes.DWORD),
                ("extra", wintypes.DWORD)]


class Player:
    """One WAV fragment. Methods are safe to call from separate control threads."""

    def __init__(self, path: str | Path):
        if sys.platform != "win32":
            raise OSError("Windows audio device required")
        self.path = Path(path).resolve(strict=True)
        with wave.open(str(self.path), "rb") as source:
            if source.getcomptype() != "NONE" or source.getsampwidth() != 2:
                raise ValueError("Only uncompressed PCM16 WAV is supported")
            self.channels = source.getnchannels()
            self.rate = source.getframerate()
            self.frames = source.getnframes()
            if self.channels not in (1, 2) or not 8000 <= self.rate <= 192000:
                raise ValueError("Unsupported channel count or sample rate")
            if self.frames * self.channels * 2 > MAX_WAV_BYTES:
                raise ValueError("WAV fragment exceeds 256 MiB; split it into fragments")
            data = source.readframes(self.frames)
        if len(data) != self.frames * self.channels * 2 or not data:
            raise ValueError("Empty or incomplete WAV")
        self._data = ctypes.create_string_buffer(data)
        self._pcm_bytes = len(data)
        self._start_frame = 0
        self._format = WaveFormat(WAVE_FORMAT_PCM, self.channels, self.rate,
                                  self.rate * self.channels * 2, self.channels * 2, 16, 0)
        self._header = WaveHeader(ctypes.cast(self._data, ctypes.c_void_p), len(data),
                                  0, 0, 0, 0, None, 0)
        self._dll = ctypes.WinDLL("winmm")
        self._bind()
        self._device = ctypes.c_void_p()
        self._prepared = False
        self._mode = "stopped"
        self._volume = 1.0
        self._lock = threading.RLock()

    def _bind(self):
        handle = ctypes.c_void_p
        mm = self._dll
        mm.waveOutOpen.argtypes = [ctypes.POINTER(handle), wintypes.UINT,
                                    ctypes.POINTER(WaveFormat), ctypes.c_size_t,
                                    ctypes.c_size_t, wintypes.DWORD]
        mm.waveOutOpen.restype = wintypes.UINT
        for name in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
            fn = getattr(mm, name)
            fn.argtypes = [handle, ctypes.POINTER(WaveHeader), wintypes.UINT]
            fn.restype = wintypes.UINT
        for name in ("waveOutPause", "waveOutRestart", "waveOutReset", "waveOutClose"):
            fn = getattr(mm, name)
            fn.argtypes = [handle]
            fn.restype = wintypes.UINT
        mm.waveOutGetPosition.argtypes = [handle, ctypes.POINTER(MMTime), wintypes.UINT]
        mm.waveOutGetPosition.restype = wintypes.UINT
        mm.waveOutSetVolume.argtypes = [handle, wintypes.DWORD]
        mm.waveOutSetVolume.restype = wintypes.UINT
        mm.waveOutGetErrorTextW.argtypes = [wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        mm.waveOutGetErrorTextW.restype = wintypes.UINT

    def _check(self, code, action):
        if code:
            message = ctypes.create_unicode_buffer(256)
            self._dll.waveOutGetErrorTextW(code, message, len(message))
            raise OSError(f"{action}: waveOut error {code}: {message.value}")

    def play(self, start_ms: int = 0, *, start_paused: bool = False):
        """Start at a WAV position; repeated calls while playing are no-ops."""
        if isinstance(start_ms, bool) or not isinstance(start_ms, (int, float)) or not math.isfinite(start_ms) or start_ms < 0:
            raise ValueError("start_ms must be a nonnegative position")
        with self._lock:
            if self._mode in ("playing", "paused"):
                return
            if self._device.value:
                self._release()
            self._start_frame = min(self.frames - 1, round(start_ms * self.rate / 1000))
            offset = self._start_frame * self.channels * 2
            self._header.lpData = ctypes.addressof(self._data) + offset
            self._header.dwBufferLength = self._pcm_bytes - offset
            self._header.dwFlags = 0
            self._check(self._dll.waveOutOpen(ctypes.byref(self._device), WAVE_MAPPER,
                                              ctypes.byref(self._format), 0, 0, 0), "open")
            try:
                if self._volume != 1.0:
                    self._apply_volume(self._volume)
                self._check(self._dll.waveOutPrepareHeader(self._device,
                            ctypes.byref(self._header), ctypes.sizeof(self._header)), "prepare")
                self._prepared = True
                if start_paused:
                    self._check(self._dll.waveOutPause(self._device), "pause before play")
                self._check(self._dll.waveOutWrite(self._device,
                            ctypes.byref(self._header), ctypes.sizeof(self._header)), "play")
                self._mode = "paused" if start_paused else "playing"
            except BaseException:
                self._release()
                raise

    def seekTo(self, position_ms: int):
        """Seek within loaded PCM; retain paused/playing mode and this device's volume."""
        if type(position_ms) is not int or not 0 <= position_ms < round(self.frames * 1000 / self.rate):
            raise ValueError("seek position must be inside ready audio")
        with self._lock:
            observed = self.status()
            if observed['mode'] not in ('playing', 'paused'):
                return False
            paused = observed['mode'] == 'paused'
            self._release()
            self._mode = 'stopped'
            self.play(position_ms, start_paused=paused)
            return True

    def _apply_volume(self, value):
        level = round(value * 0xFFFF)
        self._check(self._dll.waveOutSetVolume(self._device, level | (level << 16)),
                    "volume")

    def set_volume(self, value: float):
        """Change only this open waveOut instance; keep value for its next play."""
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("volume must be between 0 and 1")
        with self._lock:
            if self._device.value:
                self._apply_volume(value)
            self._volume = float(value)

    @property
    def volume(self):
        with self._lock:
            return self._volume

    def pause(self):
        with self._lock:
            if self._mode != "playing":
                return
            self._check(self._dll.waveOutPause(self._device), "pause")
            self._mode = "paused"

    def resume(self):
        with self._lock:
            if self._mode != "paused":
                return
            self._check(self._dll.waveOutRestart(self._device), "resume")
            self._mode = "playing"

    def _position_ms(self):
        clock = MMTime(TIME_BYTES, 0, 0)
        self._check(self._dll.waveOutGetPosition(self._device,
                    ctypes.byref(clock), ctypes.sizeof(clock)), "position")
        if clock.wType == TIME_BYTES:
            return round(self._start_frame * 1000 / self.rate + clock.value * 1000 / self._format.nAvgBytesPerSec)
        if clock.wType == TIME_SAMPLES:
            return round((self._start_frame + clock.value) * 1000 / self.rate)
        if clock.wType == TIME_MS:
            return round(self._start_frame * 1000 / self.rate + clock.value)
        raise OSError(f"Unsupported waveOut clock type {clock.wType}")

    def status(self):
        with self._lock:
            length = round(self.frames * 1000 / self.rate)
            if not self._device.value:
                position = length if self._mode == "finished" else 0
                return {"mode": self._mode, "position_ms": position, "length_ms": length}
            position = min(length, max(0, self._position_ms()))
            if self._mode == "playing" and self._header.dwFlags & WHDR_DONE:
                self._mode = "finished"
                position = length
                self._release()
            return {"mode": self._mode, "position_ms": position, "length_ms": length}

    def _release(self):
        if not self._device.value:
            return
        handle = self._device
        self._check(self._dll.waveOutReset(handle), "reset")
        if self._prepared:
            self._check(self._dll.waveOutUnprepareHeader(handle,
                        ctypes.byref(self._header), ctypes.sizeof(self._header)), "unprepare")
            self._prepared = False
        self._check(self._dll.waveOutClose(handle), "close")
        self._device = ctypes.c_void_p()

    def stop(self):
        with self._lock:
            self._release()
            self._mode = "stopped"

    def close(self):
        self.stop()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

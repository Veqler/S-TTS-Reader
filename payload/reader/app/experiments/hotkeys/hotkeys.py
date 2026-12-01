"""Foreground-only Windows game hotkeys; no system hook or game injection."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import json
import ntpath
from pathlib import Path

PAUSE_TOGGLE = "pause_toggle"
STOP = "stop"
PLAY = "play"
MAPVK_VSC_TO_VK_EX = 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MODIFIERS = (0x11, 0x12, 0x5B, 0x5C)  # Ctrl, Alt, left/right Windows


@dataclass(frozen=True)
class HotkeyConfig:
    game_exe_paths: tuple[str, ...]
    pause_scan: int = 0x2B  # US physical backslash/pipe position
    stop_scan: int = 0x1B   # US physical right bracket position
    play_scan: int = 0x1A   # US physical left bracket position
    require_no_modifiers: bool = True

    def __post_init__(self) -> None:
        if not self.game_exe_paths or any(not p or not ntpath.isabs(p) for p in self.game_exe_paths):
            raise ValueError("game_exe_paths must contain absolute Windows paths")
        scans = (self.pause_scan, self.stop_scan, self.play_scan)
        for scan in scans:
            if type(scan) is not int or not 1 <= scan <= 0x7F:
                raise ValueError("scan codes must be integers from 0x01 to 0x7f")
        if len(set(scans)) != len(scans):
            raise ValueError("play, pause and stop must use distinct scan codes")
        if type(self.require_no_modifiers) is not bool:
            raise ValueError("require_no_modifiers must be boolean")


def load_config(path: str | Path) -> HotkeyConfig:
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or set(raw) - {
        "game_exe_paths", "pause_scan", "stop_scan", "play_scan", "require_no_modifiers"
    }:
        raise ValueError("unknown hotkey config property")
    paths = raw.get("game_exe_paths")
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise ValueError("game_exe_paths must be a list of absolute Windows paths")

    def scan(name: str, default: int) -> int:
        value = raw.get(name, default)
        if isinstance(value, str):
            try:
                value = int(value, 0)
            except ValueError as exc:
                raise ValueError(f"invalid {name}") from exc
        return value

    return HotkeyConfig(tuple(paths), scan("pause_scan", 0x2B),
                        scan("stop_scan", 0x1B), scan("play_scan", 0x1A),
                        raw.get("require_no_modifiers", True))


class Win32Keyboard:
    def __init__(self) -> None:
        if not hasattr(ctypes, "WinDLL"):
            raise RuntimeError("Windows keyboard API is unavailable")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user32.GetForegroundWindow.argtypes = []
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self.user32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
        self.user32.GetKeyboardLayout.restype = wintypes.HANDLE
        self.user32.MapVirtualKeyExW.argtypes = [wintypes.UINT, wintypes.UINT, wintypes.HANDLE]
        self.user32.MapVirtualKeyExW.restype = wintypes.UINT
        self.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user32.GetAsyncKeyState.restype = wintypes.SHORT
        self.kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.kernel32.OpenProcess.restype = wintypes.HANDLE
        self.kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                            wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        self.kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel32.CloseHandle.restype = wintypes.BOOL
        self._cached_hwnd = None
        self._cached_path = None
        self.last_foreground_error = None

    def foreground(self) -> tuple[str, int] | None:
        hwnd = self.user32.GetForegroundWindow()
        if not hwnd:
            self._cached_hwnd = None
            self.last_foreground_error = "no foreground window"
            return None
        pid = wintypes.DWORD()
        tid = self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not tid or not pid.value:
            self.last_foreground_error = "GetWindowThreadProcessId failed"
            return None
        if hwnd != self._cached_hwnd:
            handle = self.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if not handle:
                self._cached_hwnd = None
                self.last_foreground_error = f"OpenProcess failed: {ctypes.get_last_error()}"
                return None
            try:
                size = wintypes.DWORD(32768)
                buffer = ctypes.create_unicode_buffer(size.value)
                if not self.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    self._cached_hwnd = None
                    self.last_foreground_error = f"QueryFullProcessImageNameW failed: {ctypes.get_last_error()}"
                    return None
                self._cached_path = buffer.value
                self._cached_hwnd = hwnd
            finally:
                self.kernel32.CloseHandle(handle)
        self.last_foreground_error = None
        return self._cached_path, self.user32.GetKeyboardLayout(tid)

    def is_down(self, vk: int) -> bool:
        return bool(self.user32.GetAsyncKeyState(vk) & 0x8000)

    def scan_to_vk(self, scan: int, layout: int) -> int:
        return self.user32.MapVirtualKeyExW(scan, MAPVK_VSC_TO_VK_EX, layout) & 0xFF


class Hotkeys:
    """One action per physical press. Call poll every ~25-50 ms from a worker."""

    def __init__(self, config: HotkeyConfig, native: Win32Keyboard | None = None):
        self.config = config
        self.native = native if native is not None else Win32Keyboard()
        self._allowed = {ntpath.normcase(ntpath.normpath(p)) for p in config.game_exe_paths}
        self._armed = {PAUSE_TOGGLE: False, STOP: False, PLAY: False}

    def poll(self, *, suppressed: bool = False) -> str | None:
        if suppressed:
            self._disarm()
            return None
        target = self.native.foreground()
        if target is None or ntpath.normcase(ntpath.normpath(target[0])) not in self._allowed:
            self._disarm()
            return None
        layout = target[1]
        pause_vk = self.native.scan_to_vk(self.config.pause_scan, layout)
        stop_vk = self.native.scan_to_vk(self.config.stop_scan, layout)
        play_vk = self.native.scan_to_vk(self.config.play_scan, layout)
        if not all((pause_vk, stop_vk, play_vk)) or len({pause_vk, stop_vk, play_vk}) != 3:
            self._disarm()
            return None
        if self.config.require_no_modifiers and any(self.native.is_down(vk) for vk in MODIFIERS):
            self._disarm()
            return None
        pause_down = self.native.is_down(pause_vk)
        stop_down = self.native.is_down(stop_vk)
        play_down = self.native.is_down(play_vk)
        pause_fire = pause_down and self._armed[PAUSE_TOGGLE]
        stop_fire = stop_down and self._armed[STOP]
        play_fire = play_down and self._armed[PLAY]
        self._armed[PAUSE_TOGGLE] = not pause_down
        self._armed[STOP] = not stop_down
        self._armed[PLAY] = not play_down
        # A simultaneous Stop takes priority and must not toggle Pause afterwards.
        if stop_fire:
            self._armed[PAUSE_TOGGLE] = False
            self._armed[PLAY] = False
            return STOP
        if play_fire and not stop_down:
            self._armed[PAUSE_TOGGLE] = False
            return PLAY
        if pause_fire and not stop_down and not play_down:
            return PAUSE_TOGGLE
        return None

    def _disarm(self) -> None:
        self._armed[PAUSE_TOGGLE] = False
        self._armed[STOP] = False
        self._armed[PLAY] = False

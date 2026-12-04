"""Small persistent voice choices, kept outside versioned reader configuration."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

if __package__:
    from .tts_language import configured_languages, model_settings
else:
    from tts_language import configured_languages, model_settings

DEFAULTS = {'ru': 'kseniya', 'en': 'en_0'}
LEGACY_DEFAULTS = {'ru': 'xenia', 'en': 'en_21'}


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return {}
    return value if isinstance(value, dict) else {}


def apply_saved(config: dict, path: Path) -> dict:
    """Apply only currently supported voices; never trust stale preference data."""
    saved = _read(path)
    for language in configured_languages(config):
        settings = model_settings(config, language)
        choice = saved.get(language)
        if isinstance(choice, str) and choice in settings.get('voices', [settings['voice']]):
            settings['voice'] = choice
        elif settings['voice'] == LEGACY_DEFAULTS.get(language) and DEFAULTS[language] in settings.get('voices', []):
            # The previous default was not a saved choice. Migrate it only
            # when no explicit per-language preference has been recorded.
            settings['voice'] = DEFAULTS[language]
    return config


def save_choice(path: Path, language: str, voice: str, config: dict) -> None:
    if language not in configured_languages(config):
        raise ValueError('unsupported language')
    settings = model_settings(config, language)
    if voice not in settings.get('voices', [settings['voice']]):
        raise ValueError('unsupported voice')
    saved = _read(path)
    saved[language] = voice
    _write(path, saved)


def _write(path: Path, saved: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    try:
        temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + '\n',
                             encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def player_preferences(work_dir: Path) -> dict:
    saved = _read(work_dir / 'player-preferences.json')
    preferences = {}
    volume = saved.get('volume_percent')
    speed = saved.get('speed')
    if type(volume) is int and 0 <= volume <= 100:
        preferences['volume_percent'] = volume
    if (type(speed) in (int, float) and .7 <= speed <= 1.7
            and math.isfinite(speed)):
        preferences['speed'] = speed
    return preferences


def save_player_preferences(work_dir: Path, preferences: dict) -> None:
    _write(work_dir / 'player-preferences.json', preferences)

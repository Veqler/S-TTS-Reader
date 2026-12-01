"""Small persistent voice choices, kept outside versioned reader configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path

if __package__:
    from .tts_language import model_settings
else:
    from tts_language import model_settings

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
    for language in ('ru', 'en'):
        if language == 'en' and 'en' not in config.get('models', {}):
            continue
        settings = model_settings(config, language)
        choice = saved.get(language)
        if isinstance(choice, str) and choice in settings.get('voices', [settings['voice']]):
            settings['voice'] = choice
        elif settings['voice'] == LEGACY_DEFAULTS[language] and DEFAULTS[language] in settings.get('voices', []):
            # The previous default was not a saved choice. Migrate it only
            # when no explicit per-language preference has been recorded.
            settings['voice'] = DEFAULTS[language]
    return config


def save_choice(path: Path, language: str, voice: str, config: dict) -> None:
    if language not in ('ru', 'en'):
        raise ValueError('unsupported language')
    settings = model_settings(config, language)
    if voice not in settings.get('voices', [settings['voice']]):
        raise ValueError('unsupported voice')
    saved = _read(path)
    saved[language] = voice
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    try:
        temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + '\n',
                             encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)

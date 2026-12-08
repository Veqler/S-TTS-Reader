"""Conservative routing of a complete localized document to a local voice."""
from __future__ import annotations

import hashlib
from pathlib import Path
import unicodedata


LANGUAGES = ('ru', 'en', 'fr', 'de', 'es', 'zh', 'pl', 'it')


def configured_languages(config):
    models = config.get('models', {})
    if not isinstance(models, dict):
        raise ValueError('models must be an object')
    if any(code not in LANGUAGES for code in models):
        raise ValueError('unsupported model language')
    legacy_ru = 'model_path' in config or set(models).issubset({'en'})
    return tuple(dict.fromkeys((('ru',) if legacy_ru else ()) + tuple(models)))


def game_text_language(settings_path: Path) -> str | None:
    """Read the game's saved [Localization] TextLanguage, never SpeechLanguage."""
    try:
        lines = settings_path.read_text(encoding='utf-8-sig', errors='replace').splitlines()
    except OSError:
        return None
    section = ''
    for raw in lines:
        line = raw.strip()
        if line.startswith('[') and line.endswith(']'):
            section = line[1:-1].strip().lower()
        elif section == 'localization' and '=' in line:
            key, value = line.split('=', 1)
            if key.strip().lower() == 'textlanguage':
                code = value.strip().lower().replace('_', '-')
                if code in ('cn', 'zh-cn', 'zh-tw', 'zh-hans', 'zh-hant', 'zhcn', 'zhtw'):
                    return 'zh'
                if code in ('pl-pl', 'it-it'):
                    return code[:2]
                return code if code in LANGUAGES else None
    return None


def current_game_text_settings(directory: Path) -> Path:
    """Prefer the newest valid next-gen settings file over a stale legacy file."""
    candidates = (directory / 'dx12user.settings', directory / 'dx11user.settings',
                  directory / 'user.settings')
    available = []
    for path in candidates:
        try:
            if game_text_language(path) in LANGUAGES:
                available.append((path.stat().st_mtime_ns, path))
        except OSError:
            pass
    return max(available, key=lambda item: item[0])[1] if available else candidates[-1]


def document_language(text: str, mode: str = 'auto', fallback: str = 'ru') -> str:
    if mode in LANGUAGES:
        return mode
    if mode != 'auto' or fallback not in LANGUAGES:
        raise ValueError('unsupported language mode or fallback')
    if fallback in ('fr', 'de', 'es', 'zh', 'pl', 'it'):
        return fallback
    # No confirmed WitcherScript text-locale API is used by the four adapters.
    # Require overwhelming evidence from the entire description; a name, a
    # Latin abbreviation, or a short mixed passage must not change the voice.
    latin = cyrillic = 0
    for char in text:
        if not char.isalpha():
            continue
        name = unicodedata.name(char, '')
        latin += name.startswith('LATIN ')
        cyrillic += name.startswith('CYRILLIC ')
    total = latin + cyrillic
    if total < 64:
        return fallback
    if latin / total >= .85:
        return 'en'
    if cyrillic / total >= .85:
        return 'ru'
    return fallback


def model_settings(config: dict, language: str) -> dict:
    if language not in LANGUAGES:
        raise ValueError('unsupported text language')
    models = config.get('models', {})
    if not isinstance(models, dict):
        raise ValueError('models must be an object')
    if language == 'ru':
        item = models.get('ru', config)
    else:
        item = models.get(language)
        if item is None:
            raise ValueError(f'{language} model is not configured')
    if not isinstance(item, dict):
        raise ValueError('model settings must be an object')
    for field in ('model_path', 'model_sha256', 'voice'):
        if not isinstance(item.get(field), str) or not item[field]:
            raise ValueError(f'{language} model requires {field}')
    digest = item['model_sha256'].lower()
    if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('invalid model SHA256')
    options = item.get('voices', [item['voice']])
    if not isinstance(options, list) or not options or len(options) > 16 or \
            any(not isinstance(voice, str) or not voice or
                not voice.replace('_', '').isalnum() for voice in options) or \
            len(set(options)) != len(options) or item['voice'] not in options:
        raise ValueError('invalid voice options')
    return item


def audio_identity(title: str, body: str, language: str, settings: dict) -> str:
    voice = settings['voice']
    model = settings['voice_models'][voice] if settings.get('backend') == 'piper' else settings
    key = '\0'.join((title, body, language, model['model_sha256'].lower(), voice))
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def resolve_model_path(config_path: Path, configured_path: str) -> Path:
    """Resolve a bundled model beside its config, preserving legacy absolute paths."""
    model = Path(configured_path)
    return model if model.is_absolute() else config_path.resolve().parent / model

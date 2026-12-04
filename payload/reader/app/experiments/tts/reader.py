"""Independent, offline WAV experiment; not a game integration."""
from __future__ import annotations

import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave


def normalize(text: str) -> str:
    # Plain text only. Markup interpretation belongs to the verified game adapter.
    text = unicodedata.normalize('NFC', text).replace('\ufeff', '').replace('\u00ad', '')
    text = ''.join(c if c in '\n\r\t' or unicodedata.category(c) != 'Cc' else ' ' for c in text)
    return re.sub(r'\s+', ' ', text).strip()


def chunks(text: str, limit: int = 400) -> list[str]:
    if limit < 32:
        raise ValueError('chunk limit must be at least 32')
    remaining = normalize(text)
    result = []
    while len(remaining) > limit:
        boundary = list(re.finditer(r'[.!?…][»”\"]?\s+', remaining[:limit + 1]))
        boundary.extend(re.finditer(r'[。！？][」』”]?', remaining[:limit + 1]))
        boundary.sort(key=lambda match: match.end())
        cut = boundary[-1].end() if boundary else remaining.rfind(' ', 0, limit + 1)
        if cut <= 0:
            cut = limit
        result.append(remaining[:cut].strip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        result.append(remaining)
    return result


def validate_speed(speed: float) -> float:
    """Clamp existing settings to one of 0.7, 0.8, ..., 1.7."""
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        raise ValueError('speed must be a finite number')
    if isinstance(speed, float) and not math.isfinite(speed):
        raise ValueError('speed must be a finite number')
    if speed <= .7:
        return .7
    if speed >= 1.7:
        return 1.7
    return round(math.floor(speed * 10 + .5) / 10, 1)


def run(command: list[str], timeout: int = 180) -> None:
    subprocess.run(command, check=True, timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def synthesize(parts: list[str], destination: Path, config: dict, scratch: Path) -> None:
    engine = config.get('engine', 'sapi')
    if engine == 'sapi':
        try:
            from comtypes.client import CreateObject
            from comtypes import COMError
        except ImportError as exc:
            raise ValueError('SAPI requires comtypes; see README.md') from exc
        stage = 'creating voice'
        try:
            voice = CreateObject('SAPI.SpVoice')
            wanted = config.get('voice', 'Microsoft Irina Desktop')
            stage = 'enumerating installed voices (GetVoices)'
            candidates = voice.GetVoices()
            selected = None
            for index in range(candidates.Count):
                token = candidates.Item(index)
                if token.GetDescription() == wanted:
                    selected = token
                    break
            if selected is None:
                raise ValueError(f'SAPI voice is not available: {wanted}')
            stage = 'selecting voice'
            voice.Voice = selected
            stage = 'opening output WAV'
            stream = CreateObject('SAPI.SpFileStream')
            stream.Open(str(destination), 3, False)  # SSFMCreateForWrite
            try:
                stage = 'synthesizing speech'
                voice.AudioOutputStream = stream
                for part in parts:
                    voice.Speak(part, 16)  # SVSFIsNotXML: game text is plain text
            finally:
                stream.Close()
        except COMError as exc:
            code = getattr(exc, 'hresult', exc.args[0])
            raise RuntimeError(f'SAPI failed while {stage}; HRESULT {code}. '
                               'Voice access must work in the local Windows environment; '
                               'no security policy was changed.') from exc
        return
    if engine != 'silero':
        raise ValueError('supported engines: sapi, silero')
    model_path = Path(config.get('model_path', '')).expanduser()
    if not model_path.is_file():
        raise ValueError('Silero requires an explicit existing model_path (trusted local .pt)')
    expected_hash = config.get('model_sha256')
    if expected_hash and hashlib.sha256(model_path.read_bytes()).hexdigest() != expected_hash:
        raise ValueError('Silero model SHA256 does not match the configured trusted model')
    try:
        import torch
    except ImportError as exc:
        raise ValueError('Silero requires CPU PyTorch; see README.md') from exc
    torch.set_num_threads(4)
    model = torch.package.PackageImporter(str(model_path)).load_pickle('tts_models', 'model')
    model.to(torch.device('cpu'))
    sample_rate = 24000
    with wave.open(str(destination), 'wb') as wav:
        wav.setparams((1, 2, sample_rate, 0, 'NONE', 'not compressed'))
        with torch.inference_mode():
            for part in parts:
                audio = model.apply_tts(text=part, speaker=config.get('voice', 'xenia'), sample_rate=sample_rate)
                pcm = array('h', (int(max(-1, min(1, x)) * 32767) for x in audio.detach().cpu().tolist()))
                if sys.byteorder != 'little':
                    pcm.byteswap()
                wav.writeframes(pcm.tobytes())


def generate(text: str, output: Path, config: dict) -> dict:
    started = time.perf_counter()
    if not isinstance(config, dict):
        raise ValueError('config must be a JSON object')
    speed = validate_speed(config.get('speed', 1))
    parts = chunks(text)
    if not parts:
        raise ValueError('text is empty')
    if len(normalize(text)) > 200_000:
        raise ValueError('prototype text limit is 200000 characters')
    ffmpeg = config.get('ffmpeg', 'ffmpeg')
    if speed != 1 and not shutil.which(ffmpeg):
        raise ValueError('ffmpeg is required for pitch-preserving speed changes')
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError('output already exists; choose a new filename')
    with tempfile.TemporaryDirectory(prefix='tts-', dir=output.parent) as temp:
        scratch = Path(temp)
        original = scratch / 'original.wav'
        synthesize(parts, original, config, scratch)
        final = original
        if speed != 1:
            final = scratch / 'tempo.wav'
            run([ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(original),
                 '-af', f'atempo={speed}', '-c:a', 'pcm_s16le', str(final)])
        with wave.open(str(final), 'rb') as wav:
            info = dict(sample_rate=wav.getframerate(), channels=wav.getnchannels(),
                        seconds=wav.getnframes() / wav.getframerate(), chunks=len(parts),
                        engine=config.get('engine', 'sapi'), speed=speed)
            if wav.getnframes() == 0:
                raise ValueError('engine returned empty audio')
        shutil.copyfile(final, output)
    info['generation_seconds'] = round(time.perf_counter() - started, 3)
    info['realtime_factor'] = round(info['generation_seconds'] / info['seconds'], 4)
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path(__file__).with_name('config.json'))
    parser.add_argument('--text-file', type=Path, required=True, help='UTF-8 plain text')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--speed', type=float)
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding='utf-8-sig'))
        if not isinstance(config, dict):
            raise ValueError('config must be a JSON object')
        if args.speed is not None:
            config['speed'] = args.speed
        if args.output.resolve() in (args.text_file.resolve(), args.config.resolve()):
            raise ValueError('output cannot overwrite input/config')
        info = generate(args.text_file.read_text(encoding='utf-8-sig'), args.output, config)
        print(json.dumps(info, ensure_ascii=False))
        return 0
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'TTS error: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('Cancelled', file=sys.stderr)
        return 130


if __name__ == '__main__':
    raise SystemExit(main())

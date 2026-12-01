"""Persistent trusted Silero worker with cancellable progressive WAV checkpoints.

One model is loaded at startup. Commands arrive as JSON lines on stdin; each
job writes only under its private session directory. Complete WAV checkpoints
are atomically published, so the game reader never sees partial PCM.
"""
from __future__ import annotations

import argparse
from array import array
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import wave

from reader import chunks, validate_speed
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge.tts_language import model_settings, resolve_model_path


def atomic_json(path: Path, value: dict):
    temporary = path.with_suffix('.writing')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)


def write_pcm(path: Path, data: bytes):
    temporary = path.with_suffix('.writing')
    try:
        with wave.open(str(temporary), 'wb') as stream:
            stream.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
            stream.writeframes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def tempo(source: Path, target: Path, speed: float, ffmpeg: str,
          cancelled: threading.Event, preserve_source=False):
    if speed == 1:
        if preserve_source:
            shutil.copyfile(source, target)
        else:
            os.replace(source, target)
        return
    temporary = target.with_suffix('.writing.wav')
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(source),
               '-af', f'atempo={speed}', '-c:a', 'pcm_s16le', str(temporary)]
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        while process.poll() is None:
            if cancelled.wait(.025):
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=1)
                raise InterruptedError('tempo cancelled')
        error = process.stderr.read().decode('utf-8', errors='replace')
        if process.returncode:
            raise RuntimeError(f'ffmpeg exit {process.returncode}: {error[-500:]}')
        if cancelled.is_set():
            raise InterruptedError('tempo cancelled')
        os.replace(temporary, target)
    finally:
        process.stderr.close()
        temporary.unlink(missing_ok=True)


def generate(model, torch, command: dict, root: Path, cancelled: threading.Event,
             ffmpeg: str, emit=print):
    job_id = command['id']
    folder = (root / f'job-{job_id}').resolve()
    if not folder.is_relative_to(root.resolve()):
        raise ValueError('job path escaped session')
    folder.mkdir(parents=True, exist_ok=True)
    text_path = (root / f'job-{job_id}.txt').resolve()
    if not text_path.is_file() or not text_path.is_relative_to(root.resolve()):
        raise ValueError('job text missing')
    speed = validate_speed(command['speed'])
    pieces = chunks(text_path.read_text(encoding='utf-8'), limit=180)
    if not pieces:
        raise ValueError('empty text')
    all_pcm = bytearray()
    characters = 0
    alignment = []
    started = time.perf_counter()
    first_done = False
    middle_done = False
    resume_done = False
    resume_character = command.get('resume_character')
    if type(resume_character) is not int or resume_character <= 0:
        resume_character = None
    try:
        with torch.inference_mode():
            for index, part in enumerate(pieces):
                if cancelled.is_set():
                    return
                audio = model.apply_tts(text=part, speaker=command['voice'], sample_rate=24000)
                if cancelled.is_set():
                    return
                pcm = array('h', (int(max(-1, min(1, x)) * 32767)
                                  for x in audio.detach().cpu().tolist()))
                if sys.byteorder != 'little':
                    pcm.byteswap()
                all_pcm.extend(pcm.tobytes())
                characters += len(part)
                alignment.append({'characters': characters,
                                  'samples': len(all_pcm) // 2})
                checkpoint = None
                if not first_done and index + 1 == len(pieces):
                    checkpoint = 'full'
                    first_done = True
                elif not first_done:
                    checkpoint = 'first'
                    first_done = True
                elif (not middle_done and characters >= 700 and
                      index + 1 < len(pieces)):
                    checkpoint = 'middle'
                    middle_done = True
                elif (resume_character is not None and not resume_done and
                      characters >= resume_character + 80 and
                      index + 1 < len(pieces)):
                    checkpoint = 'resume'
                    resume_done = True
                elif index + 1 == len(pieces):
                    checkpoint = 'full'
                if checkpoint is None:
                    continue
                raw = folder / f'{checkpoint}.base.wav'
                output = folder / f'{checkpoint}.wav'
                write_pcm(raw, all_pcm)
                if cancelled.is_set():
                    return
                if checkpoint != 'full':
                    atomic_json(folder / f'{checkpoint}.alignment.json', alignment)
                if checkpoint == 'full':
                    atomic_json(folder / 'alignment.json', alignment)
                tempo(raw, output, speed, ffmpeg, cancelled,
                      preserve_source=(checkpoint == 'full'))
                if checkpoint != 'full':
                    raw.unlink(missing_ok=True)
                if cancelled.is_set():
                    return
                emit(json.dumps({'event': 'checkpoint', 'id': job_id,
                                 'name': checkpoint, 'characters': characters,
                                 'ready_seconds': round(time.perf_counter()-started, 3)},
                                ensure_ascii=False), flush=True)
        if not cancelled.is_set():
            atomic_json(folder / 'done.json', {'id': job_id, 'chunks': len(pieces),
                                               'characters': characters})
    except InterruptedError:
        return
    except BaseException as exc:
        atomic_json(folder / 'error.json', {'id': job_id, 'error': str(exc)[:500]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--preload-language', choices=('ru', 'en'))
    args = parser.parse_args()
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    import torch
    torch.set_num_threads(4)
    if args.device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable in this PyTorch build')

    def load_model(language):
        settings = model_settings(config, language)
        model_path = resolve_model_path(args.config, settings['model_path'])
        digest = hashlib.sha256()
        with model_path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() != settings['model_sha256'].lower():
            raise ValueError(f'{language} Silero model hash mismatch')
        # Windows PyTorch's narrow fopen rejects non-ASCII installation paths.
        # Its documented file-like input avoids that path conversion and retains
        # the buffer for any lazy package reads. Keep the existing ASCII path.
        package = (str(model_path) if str(model_path).isascii()
                   else io.BytesIO(model_path.read_bytes()))
        loaded = torch.package.PackageImporter(package).load_pickle('tts_models', 'model')
        loaded.to(torch.device(args.device))
        return loaded

    configured_preload = args.preload_language or config.get('preload_language',
                                                             config.get('language', 'ru'))
    loaded_language = configured_preload if configured_preload in ('ru', 'en') else 'ru'
    model = load_model(loaded_language)
    atomic_json(root / 'ready.json', {'device': args.device,
                                     'startup_seconds': round(time.perf_counter()-started, 3)})
    print(json.dumps({'event': 'worker_ready', 'seconds': round(time.perf_counter()-started, 3)}),
          flush=True)
    active_thread = None
    cancelled = None
    for line in sys.stdin:
        try:
            command = json.loads(line)
            action = command.get('cmd')
            if action not in ('play', 'cancel', 'shutdown'):
                continue
            if cancelled is not None:
                cancelled.set()
            if active_thread is not None:
                active_thread.join(timeout=3)
                if active_thread.is_alive():
                    raise RuntimeError('previous generation did not stop')
            active_thread = None
            if action == 'shutdown':
                break
            if action == 'play':
                language = command.get('language', 'ru')
                if language != loaded_language:
                    previous_language = loaded_language
                    switch_started = time.perf_counter()
                    model = load_model(language)
                    loaded_language = language
                    print(json.dumps({'event': 'model_switched',
                                      'from': previous_language, 'to': language,
                                      'seconds': round(time.perf_counter() - switch_started, 3)}),
                          flush=True)
                cancelled = threading.Event()
                active_thread = threading.Thread(target=generate,
                    args=(model, torch, command, root, cancelled, args.ffmpeg), daemon=True)
                active_thread.start()
        except (ValueError, KeyError, TypeError, RuntimeError) as exc:
            if isinstance(command, dict) and command.get('cmd') == 'play':
                job = str(command.get('id', ''))
                if len(job) == 16 and all(c in '0123456789abcdef' for c in job):
                    folder = root / f'job-{job}'
                    folder.mkdir(exist_ok=True)
                    atomic_json(folder / 'error.json', {'id': job, 'error': str(exc)[:500]})
            print(json.dumps({'event': 'worker_command_error', 'error': str(exc)[:500]}),
                  flush=True)
    if cancelled is not None:
        cancelled.set()
    if active_thread is not None:
        active_thread.join(timeout=3)


if __name__ == '__main__':
    main()

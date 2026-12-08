"""Persistent trusted Silero worker with cancellable progressive WAV checkpoints.

One model is loaded at startup. Commands arrive as JSON lines on stdin; each
job writes only under its private session directory. Complete WAV checkpoints
are atomically published, so the game reader never sees partial PCM.
"""
from __future__ import annotations

import argparse
from array import array
from collections import deque
from contextlib import nullcontext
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
from bridge.paragraph_alignment import SAMPLE_RATE, SENTENCE_PAUSE_SAMPLES
from bridge.tts_language import LANGUAGES, configured_languages, model_settings, resolve_model_path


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


def document_parts(text: str, paragraph_path: Path):
    """Keep the original chunking unless verified text boundaries are supplied."""
    try:
        payload = json.loads(paragraph_path.read_text(encoding='utf-8'))
        by_sentence = 'sentences' in payload
        units = payload['sentences' if by_sentence else 'paragraphs']
        if isinstance(units, list) and units and all(isinstance(unit, str) and unit.strip() for unit in units):
            valid = (''.join(unit.replace(' ', '') for unit in units) == text.replace(' ', '')
                     if by_sentence else ' '.join(units) == text)
            if valid:
                split = [chunks(unit, limit=180) for unit in units]
                if all(split):
                    return by_sentence, [(ordinal, fragment) for ordinal, group in enumerate(split)
                                         for fragment in group]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return False, [(None, part) for part in chunks(text, limit=180)]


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
    paragraph_path = (root / f'job-{job_id}.paragraph-input.json').resolve()
    if not paragraph_path.is_relative_to(root.resolve()):
        raise ValueError('paragraph input path escaped session')
    by_sentence, pieces = document_parts(text_path.read_text(encoding='utf-8'), paragraph_path)
    if not pieces:
        raise ValueError('empty text')
    all_pcm = bytearray()
    characters = 0
    alignment = []
    unit_starts = []
    silence = bytes(SENTENCE_PAUSE_SAMPLES * 2) if by_sentence else b''
    started = time.perf_counter()
    first_done = False
    middle_done = False
    resume_done = False
    published_samples = 0
    rolling = deque()
    resume_character = command.get('resume_character')
    if type(resume_character) is not int or resume_character <= 0:
        resume_character = None
    cancellable_synthesis = getattr(model, 'apply_tts_cancellable', None)
    try:
        with torch.inference_mode() if torch is not None else nullcontext():
            for index, (unit, part) in enumerate(pieces):
                if cancelled.is_set():
                    return
                arguments = {'text': part, 'speaker': command['voice'], 'sample_rate': 24000}
                if cancellable_synthesis is None:
                    audio = model.apply_tts(**arguments)
                else:
                    audio = cancellable_synthesis(**arguments, cancelled=cancelled)
                if cancelled.is_set():
                    return
                samples_out = audio.detach().cpu().tolist() if torch is not None else audio
                pcm = array('h', (int(max(-1, min(1, x)) * 32767) for x in samples_out))
                if sys.byteorder != 'little':
                    pcm.byteswap()
                if unit is not None and (not unit_starts or unit_starts[-1][0] != unit):
                    if unit_starts:
                        all_pcm.extend(silence)
                    unit_starts.append([unit, len(all_pcm) // 2])
                all_pcm.extend(pcm.tobytes())
                characters += len(part)
                alignment.append({'characters': characters,
                                  'samples': len(all_pcm) // 2})
                checkpoint = None
                samples = len(all_pcm) // 2
                if index + 1 == len(pieces):
                    checkpoint = 'full'
                elif not first_done:
                    if not by_sentence or samples >= 4 * speed * SAMPLE_RATE:
                        checkpoint = 'first'
                        first_done = True
                elif not middle_done and (characters >= 700 or
                                          (by_sentence and samples >= 14 * speed * SAMPLE_RATE)):
                    checkpoint = 'middle'
                    middle_done = True
                elif (resume_character is not None and not resume_done and
                      characters >= resume_character + 80 and
                      index + 1 < len(pieces)):
                    checkpoint = 'resume'
                    resume_done = True
                elif samples - published_samples >= SAMPLE_RATE * speed:
                    checkpoint = f'progress-{index + 1}'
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
                if unit_starts:
                    sidecar = 'paragraphs.json' if checkpoint == 'full' else f'{checkpoint}.paragraphs.json'
                    atomic_json(folder / sidecar, {'sample_rate': 24000,
                                                  'total_samples': len(all_pcm) // 2,
                                                  'starts': unit_starts})
                tempo(raw, output, speed, ffmpeg, cancelled,
                      preserve_source=(checkpoint == 'full'))
                if checkpoint != 'full':
                    raw.unlink(missing_ok=True)
                if cancelled.is_set():
                    return
                published_samples = samples
                if checkpoint != 'full':
                    for _ in range(3):
                        try:
                            atomic_json(folder / 'progress.json', {'checkpoint': checkpoint})
                            break
                        except PermissionError:
                            if cancelled.wait(.015):
                                return
                expired = []
                if checkpoint == 'full':
                    expired = list(rolling)
                    rolling.clear()
                elif checkpoint.startswith('progress-'):
                    rolling.append(checkpoint)
                    if len(rolling) > 2:
                        expired.append(rolling.popleft())
                for obsolete in expired:
                    for suffix in ('.wav', '.alignment.json', '.paragraphs.json'):
                        try:
                            (folder / f'{obsolete}{suffix}').unlink(missing_ok=True)
                        except OSError:
                            pass  # The reader may still be opening the previous checkpoint.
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


def load_kokoro(model_path, torch, settings):
    # Sherpa's native callback creates NumPy arrays. Load NumPy before
    # starting ONNX inference so BLAS loads outside the callback.
    import numpy
    import sherpa_onnx

    directory = model_path.parent
    def asset(name):
        return str(directory / name)

    model = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(model_path), voices=asset('voices.bin'), tokens=asset('tokens.txt'),
        lexicon=','.join(asset(name) for name in ('lexicon-us-en.txt', 'lexicon-zh.txt')),
        data_dir=asset('espeak-ng-data'),
    )
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(kokoro=model, num_threads=4),
        rule_fsts=','.join(asset(name) for name in
                           ('phone-zh.fst', 'date-zh.fst', 'number-zh.fst')),
    )
    if not config.validate():
        raise ValueError('invalid Kokoro model files')
    engine = sherpa_onnx.OfflineTts(config)
    speakers = settings['speaker_ids']

    class Kokoro:
        def apply_tts(self, text, speaker, sample_rate):
            audio = engine.generate(text, sid=speakers[speaker])
            return self._samples(audio, sample_rate)

        def apply_tts_cancellable(self, text, speaker, sample_rate, cancelled):
            # Sherpa calls back between native batches. The current ONNX
            # call can finish, but later batches of a cancelled job can stop.
            audio = engine.generate(text, sid=speakers[speaker],
                                    callback=lambda _samples, _progress: int(not cancelled.is_set()))
            if cancelled.is_set():
                raise InterruptedError('Kokoro synthesis cancelled')
            return self._samples(audio, sample_rate)

        def _samples(self, audio, sample_rate):
            if audio.sample_rate != sample_rate or len(audio.samples) == 0:
                raise ValueError('Kokoro returned missing or incompatible audio')
            return torch.tensor(audio.samples) if torch is not None else array('f', audio.samples)

    return Kokoro()


def verified_model(config_path, settings, language):
    path = resolve_model_path(config_path, settings['model_path'])
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != settings['model_sha256'].lower():
        raise ValueError(f'{language} model hash mismatch')
    return path


def load_piper(config_path, settings, language):
    if os.name == 'nt':
        site = Path(sys.executable).parent/'Lib/site-packages'
        if (site/'sherpa_onnx').is_dir():
            native_path = str(site.resolve())
            prefix = '\\\\?\\'
            if native_path.startswith('\\\\'):
                native_path = 'UNC' + native_path[1:]
            # The Windows DLL loader rejects some ordinary absolute paths
            # near MAX_PATH, even when Python can read the module itself.
            sys.path.insert(0, prefix + native_path)
    import numpy
    import sherpa_onnx

    # eSpeak keeps its first data directory for the process. Both languages share it.
    shared_data = 'models/espeak-ng-data'
    data = shared_data if Path(shared_data).is_dir() else f'models/{language}/espeak-ng-data'
    engines = {}

    def voice_engine(speaker):
        if speaker not in engines:
            voice = settings['voice_models'][speaker]
            path = verified_model(config_path, voice, language)
            path = path.relative_to(config_path.parent)
            vits = sherpa_onnx.OfflineTtsVitsModelConfig(
                model=str(path), tokens=str(path.with_name('tokens.txt')),
                data_dir=data, noise_scale=voice.get('noise_scale', .5),
                noise_scale_w=voice.get('noise_scale_w', .333),
                length_scale=voice.get('length_scale', 1),
            )
            config = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=4),
            )
            if not config.validate():
                raise ValueError(f'invalid Piper model files for {speaker}')
            engines[speaker] = sherpa_onnx.OfflineTts(config)
        return engines[speaker]

    voice_engine(settings['voice'])

    class Piper:
        def apply_tts(self, text, speaker, sample_rate):
            audio = voice_engine(speaker).generate(text, sid=0)
            samples = numpy.asarray(audio.samples, dtype=numpy.float32)
            if not samples.size or audio.sample_rate <= 0:
                raise ValueError('Piper returned no audio')
            # Keep the existing 24 kHz timeline and timing markers.
            if audio.sample_rate != sample_rate:
                ratio = audio.sample_rate / sample_rate
                positions = numpy.arange(round(samples.size / ratio)) * ratio
                samples = numpy.interp(positions, numpy.arange(samples.size), samples)
            return samples

    return Piper()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--preload-language', choices=LANGUAGES)
    args = parser.parse_args()
    root = args.root.resolve()
    args.config = args.config.resolve()
    root.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    available = configured_languages(config)
    if all(model_settings(config, code).get('backend') == 'piper' for code in available):
        # Sherpa checks paths with narrow Windows APIs. Its ASCII relative paths
        # work from this dedicated worker's Unicode installation directory.
        if Path(args.ffmpeg).is_file():
            args.ffmpeg = str(Path(args.ffmpeg).resolve())
        os.chdir(args.config.parent)
    torch = None
    if any(model_settings(config, code).get('backend', 'silero') == 'silero' for code in available):
        import torch

        torch.set_num_threads(4)
        if 'ru' in available:
            # The Russian model imports SciPy. Initialize it before the first
            # Torch inference so its native BLAS loader cannot stall a switch.
            import scipy.signal
    if args.device == 'cuda' and (torch is None or not torch.cuda.is_available()):
        raise RuntimeError('CUDA unavailable in this PyTorch build')

    def load_model(language):
        settings = model_settings(config, language)
        if settings.get('backend') == 'piper':
            return load_piper(args.config, settings, language)
        model_path = verified_model(args.config, settings, language)
        if settings.get('backend') == 'kokoro':
            return load_kokoro(model_path, torch, settings)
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
    loaded_language = configured_preload if configured_preload in available else available[0]
    model = load_model(loaded_language)
    atomic_json(root / 'ready.json', {'device': args.device,
                                     'startup_seconds': round(time.perf_counter()-started, 3)})
    print(json.dumps({'event': 'worker_ready', 'seconds': round(time.perf_counter()-started, 3)}),
          flush=True)
    def run(command, cancelled):
        nonlocal loaded_language, model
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
        if not cancelled.is_set():
            generate(model, torch, command, root, cancelled, args.ffmpeg)

    def report_error(command, exc):
        job = str(command.get('id', ''))
        if len(job) == 16 and all(c in '0123456789abcdef' for c in job):
            folder = root / f'job-{job}'
            folder.mkdir(exist_ok=True)
            atomic_json(folder / 'error.json', {'id': job, 'error': str(exc)[:500]})
        print(json.dumps({'event': 'worker_command_error', 'error': str(exc)[:500]}),
              flush=True)

    run_commands(sys.stdin, run, report_error)


def run_commands(lines, run, report_error):
    """Keep reading commands while a native synthesis call finishes."""
    ready = threading.Condition()
    pending = active = None
    shutdown = False

    def consume():
        nonlocal pending, active
        while True:
            with ready:
                ready.wait_for(lambda: pending is not None or shutdown)
                if shutdown:
                    return
                command, pending = pending, None
                active = cancelled = threading.Event()
            try:
                run(command, cancelled)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                if not cancelled.is_set():
                    report_error(command, exc)
            finally:
                with ready:
                    active = None

    worker = threading.Thread(target=consume, daemon=True)
    worker.start()
    try:
        for line in lines:
            try:
                command = json.loads(line)
            except ValueError as exc:
                report_error({}, exc)
                continue
            action = command.get('cmd') if isinstance(command, dict) else None
            if action == 'shutdown':
                break
            if action in ('play', 'cancel'):
                with ready:
                    if active is not None:
                        active.set()
                    pending = command if action == 'play' else None
                    ready.notify()
    finally:
        with ready:
            shutdown = True
            pending = None
            if active is not None:
                active.set()
            ready.notify()
        worker.join(timeout=3)


if __name__ == '__main__':
    main()

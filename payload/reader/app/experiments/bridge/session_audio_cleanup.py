"""Recover only orphaned temporary audio from marked reader sessions.

This is not a persistent audio cache. A held byte lock protects the current
session; unmarked legacy folders and non-audio files are never touched.
"""
from __future__ import annotations

import errno
import msvcrt
from pathlib import Path
import re

MARKER = 'audio-session.lock'
SESSION_NAME = re.compile(r'session-[a-z0-9_-]+\Z')


def _lock(stream) -> bool:
    stream.seek(0)
    try:
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EDEADLK):
            return False
        raise
    return True


def _unlock(stream) -> None:
    stream.seek(0)
    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


class SessionAudioLease:
    def __init__(self, folder: Path):
        self.marker = Path(folder) / MARKER
        self.stream = None

    def __enter__(self):
        stream = self.marker.open('x+b')
        try:
            stream.write(b'\0')
            stream.flush()
            if not _lock(stream):
                raise RuntimeError('new session audio lock is already held')
        except BaseException:
            stream.close()
            raise
        self.stream = stream
        return self

    def __exit__(self, *_):
        if self.stream is not None:
            try:
                _unlock(self.stream)
            finally:
                self.stream.close()
                self.stream = None


def cleanup_orphan_audio(work_dir: Path) -> dict[str, int]:
    """Remove generated WAV/partial files only from unlocked marked sessions."""
    work_dir = Path(work_dir)
    result = {'sessions': 0, 'files': 0, 'bytes': 0, 'failed': 0}
    for folder in work_dir.iterdir():
        if not SESSION_NAME.fullmatch(folder.name) or folder.is_symlink() or not folder.is_dir():
            continue
        marker = folder / MARKER
        if marker.is_symlink() or not marker.is_file():
            continue
        try:
            stream = marker.open('r+b')
        except OSError:
            result['failed'] += 1
            continue
        with stream:
            try:
                acquired = _lock(stream)
            except OSError:
                result['failed'] += 1
                continue
            if not acquired:
                continue
            try:
                result['sessions'] += 1
                candidates = list(folder.glob('*.wav')) + list(folder.glob('*.writing'))
                for job in folder.glob('job-*'):
                    if job.is_symlink() or not job.is_dir():
                        continue
                    candidates.extend(job.glob('*.wav'))
                    candidates.extend(job.glob('*.writing'))
                for path in candidates:
                    if path.is_symlink() or not path.is_file():
                        continue
                    try:
                        size = path.stat().st_size
                        path.unlink()
                        result['files'] += 1
                        result['bytes'] += size
                    except OSError:
                        result['failed'] += 1
            finally:
                _unlock(stream)
    return result

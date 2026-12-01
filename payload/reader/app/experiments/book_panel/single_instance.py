"""Prevent concurrent readers, including processes in different Windows sessions."""
import errno
import msvcrt
from pathlib import Path


DEFAULT_LOCK = Path(__file__).resolve().parents[2] / 'work/bridge/reader.lock'


class ReaderLock:
    def __init__(self, path=DEFAULT_LOCK):
        self.path = Path(path)
        self.stream = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = self.path.open('a+b')
        try:
            if self.path.stat().st_size == 0:
                stream.write(b'\0')
                stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EDEADLK):
                    stream.close()
                    return False
                raise
        except BaseException:
            if not stream.closed:
                stream.close()
            raise
        self.stream = stream
        return True

    def __exit__(self, *_):
        if self.stream is not None:
            try:
                self.stream.seek(0)
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self.stream.close()
                self.stream = None

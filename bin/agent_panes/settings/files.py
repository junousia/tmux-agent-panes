"""Private atomic configuration edits with stale editor detection."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import tempfile


def read(path):
    if path.is_symlink():
        raise ValueError(f"Edit the symlink target directly. {path}")
    return path.read_bytes() if path.exists() else None


@contextmanager
def editing(path, original):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _directory_lock(path.parent):
        if read(path) != original:
            raise ValueError("Settings changed elsewhere. Reopen this page.")
        yield


@contextmanager
def _directory_lock(folder):
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def replace(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

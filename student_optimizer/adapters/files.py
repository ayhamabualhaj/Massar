"""Write an output file safely: a run that stops halfway never leaves a half-written file."""
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def replace_safely(path, encoding="utf-8"):
    """Write into a temporary file next to ``path``, then put it in place in one step.

    Each writer has its own temporary file, so two runs writing at once (two website requests)
    never mix their rows; the last complete file wins. The file is a normal readable file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.",
                                         encoding=encoding, newline="", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            yield stream
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)

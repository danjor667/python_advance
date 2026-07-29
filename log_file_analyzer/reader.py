"""Memory-efficient file reading with generators.

These helpers stream a log file line-by-line so arbitrarily large files can be
processed without loading everything into memory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Iterator


def read_lines(path: str | Path) -> Iterator[str]:
    """Yield each stripped line from a log file, one at a time.

    TODO: open the file lazily and `yield` each line (skip blank lines).
    """
    raise NotImplementedError


def read_many(paths: Iterable[str | Path]) -> Iterator[str]:
    """Chain multiple log files into a single line stream.

    TODO: use itertools.chain over read_lines(p) for each path.
    """
    raise NotImplementedError
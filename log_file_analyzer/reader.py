"""Memory-efficient file reading with generators.

These helpers stream a log file line-by-line so arbitrarily large files can be
processed without loading everything into memory. Nothing here ever builds a
list of lines: `read_lines` is a generator, and every combinator below consumes
and produces iterators lazily.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Iterable, Iterator, TypeVar

T = TypeVar("T")


def read_lines(path: str | Path, encoding: str = "utf-8") -> Iterator[str]:
    """Yield each non-blank, stripped line from a log file, one at a time.

    The file handle stays open only while the generator is being consumed, and
    exactly one line is resident in memory at a time.

    >>> from pathlib import Path
    >>> gen = read_lines("access.log")   # doctest: +SKIP
    >>> next(gen)                        # doctest: +SKIP
    '127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET / HTTP/1.0" 200 2326'
    """
    with open(path, "r", encoding=encoding, errors="replace") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                yield stripped


def read_many(paths: Iterable[str | Path], encoding: str = "utf-8") -> Iterator[str]:
    """Chain multiple log files into a single continuous line stream.

    Uses `itertools.chain.from_iterable` with a generator expression so files
    are opened lazily — the second file is not touched until the first is
    exhausted.
    """
    return itertools.chain.from_iterable(
        read_lines(path, encoding=encoding) for path in paths
    )


def batched(iterable: Iterable[T], size: int) -> Iterator[tuple[T, ...]]:
    """Group an iterable into tuples of at most `size` items.

    Built on `itertools.islice`, so it works on infinite streams and never
    materializes more than one batch at a time. The final batch may be short.

    >>> list(batched(range(5), 2))
    [(0, 1), (2, 3), (4,)]
    """
    if size < 1:
        raise ValueError("batch size must be at least 1")
    iterator = iter(iterable)
    while batch := tuple(itertools.islice(iterator, size)):
        yield batch


def paginate(iterable: Iterable[T], page: int, per_page: int) -> list[T]:
    """Return one zero-indexed page of `iterable` without consuming the rest.

    `itertools.islice` skips ahead lazily, so paginating a 10 GB file costs
    memory proportional to `per_page`, not to the file.

    >>> paginate(range(100), page=2, per_page=10)
    [20, 21, 22, 23, 24, 25, 26, 27, 28, 29]
    """
    if page < 0 or per_page < 1:
        raise ValueError("page must be >= 0 and per_page >= 1")
    start = page * per_page
    return list(itertools.islice(iterable, start, start + per_page))


class LogBatcher:
    """A custom iterator that yields fixed-size batches of log lines.

    Functionally equivalent to `batched()`, written as an explicit
    `__iter__`/`__next__` pair to demonstrate the iterator protocol rather than
    relying on generator sugar.

    >>> list(LogBatcher(["a", "b", "c"], size=2))
    [('a', 'b'), ('c',)]
    """

    def __init__(self, lines: Iterable[str], size: int = 100) -> None:
        if size < 1:
            raise ValueError("batch size must be at least 1")
        self._lines = iter(lines)
        self._size = size

    def __iter__(self) -> "LogBatcher":
        return self

    def __next__(self) -> tuple[str, ...]:
        batch = tuple(itertools.islice(self._lines, self._size))
        if not batch:
            raise StopIteration
        return batch
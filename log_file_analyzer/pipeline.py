"""Functional transformation pipeline over parsed log entries.

Composable map / filter / reduce operations for readable analytics pipelines.
"""

from __future__ import annotations

from functools import partial
from typing import Callable, Iterable, Iterator

from .parser import LogEntry


def filter_by_status(entries: Iterable[LogEntry], status: int) -> Iterator[LogEntry]:
    """Keep only entries with the given HTTP status code.

    TODO: implement with filter().
    """
    raise NotImplementedError


def filter_errors(entries: Iterable[LogEntry]) -> Iterator[LogEntry]:
    """Keep only entries with a 4xx or 5xx status code.

    TODO: implement with filter() (status >= 400).
    """
    raise NotImplementedError


def select_fields(entries: Iterable[LogEntry], *fields: str) -> Iterator[tuple]:
    """Project each entry down to the requested fields.

    TODO: implement with map().
    """
    raise NotImplementedError


def total_bytes(entries: Iterable[LogEntry]) -> int:
    """Sum the response sizes across all entries.

    TODO: implement with functools.reduce over entry["size"].
    """
    raise NotImplementedError


# Example of functools.partial specialization (fill in once filter_by_status works):
# only_404 = partial(filter_by_status, status=404)
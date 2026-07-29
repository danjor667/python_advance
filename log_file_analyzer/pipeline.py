"""Functional transformation pipeline over parsed log entries.

Composable map / filter / reduce operations for readable analytics pipelines.

Every function here takes the entry stream as its *first* positional argument
and returns a lazy iterator. That shape is what makes `functools.partial`
specialization work — binding the remaining arguments by keyword leaves a
one-argument callable that `pipe()` can chain:

    from functools import partial

    report = pipe(
        entries,
        only_404,                              # partial(filter_by_status, status=404)
        partial(filter_by_method, method="GET"),
        partial(select_fields, "ip", "url"),
    )
"""

from __future__ import annotations

import itertools
from datetime import datetime, timezone
from functools import partial, reduce
from typing import Callable, Iterable, Iterator

from parser import LogEntry, parse_timestamp

# A pipeline stage: one stream in, one stream out.
Stage = Callable[[Iterable[LogEntry]], Iterable]

# Stand-in ordering key for entries with an unparseable timestamp.
_EPOCH_SENTINEL = datetime.min.replace(tzinfo=timezone.utc)


# --- filter() operations ----------------------------------------------------

def filter_by_status(entries: Iterable[LogEntry], status: int) -> Iterator[LogEntry]:
    """Keep only entries with the given HTTP status code."""
    return filter(lambda entry: entry["status"] == status, entries)


def filter_errors(entries: Iterable[LogEntry]) -> Iterator[LogEntry]:
    """Keep only entries with a 4xx or 5xx status code."""
    return filter(lambda entry: entry["status"] >= 400, entries)


def filter_by_method(entries: Iterable[LogEntry], method: str) -> Iterator[LogEntry]:
    """Keep only entries using the given HTTP method (case-insensitive)."""
    wanted = method.upper()
    return filter(lambda entry: entry["method"] == wanted, entries)


def filter_by_prefix(entries: Iterable[LogEntry], prefix: str) -> Iterator[LogEntry]:
    """Keep only entries whose request path starts with `prefix`."""
    return filter(lambda entry: entry["path"].startswith(prefix), entries)


# --- map() operations -------------------------------------------------------

def select_fields(entries: Iterable[LogEntry], *fields: str) -> Iterator[tuple]:
    """Project each entry down to a tuple of the requested fields.

    >>> list(select_fields([{"ip": "1.1.1.1", "status": 200}], "ip", "status"))
    [('1.1.1.1', 200)]
    """
    return map(lambda entry: tuple(entry.get(field) for field in fields), entries)


def project(*fields: str) -> Stage:
    """Build a one-argument `select_fields` stage for use in `pipe()`.

    `functools.partial` can't bind `*fields` while leaving `entries` open, so
    this closure fills that gap.
    """
    return lambda entries: select_fields(entries, *fields)


def add_field(entries: Iterable[LogEntry], name: str, func: Callable) -> Iterator[LogEntry]:
    """Map each entry to a copy carrying an extra derived field."""
    return map(lambda entry: {**entry, name: func(entry)}, entries)


# --- itertools.takewhile time-range filtering -------------------------------
# These assume the stream is in chronological order, which access logs are.
# `takewhile` then stops reading at the first out-of-range entry instead of
# scanning the remainder of the file — the whole point of using it over
# `filter`, which would have to walk every remaining line.

def take_until(entries: Iterable[LogEntry], end: datetime) -> Iterator[LogEntry]:
    """Yield entries up to (excluding) the first one at or after `end`."""
    return itertools.takewhile(lambda entry: _at(entry) < end, entries)


def drop_before(entries: Iterable[LogEntry], start: datetime) -> Iterator[LogEntry]:
    """Skip entries before `start`, then yield the rest."""
    return itertools.dropwhile(lambda entry: _at(entry) < start, entries)


def in_time_range(
    entries: Iterable[LogEntry], start: datetime, end: datetime
) -> Iterator[LogEntry]:
    """Yield entries in the half-open window [start, end)."""
    return take_until(drop_before(entries, start), end)


# --- reduce() aggregations --------------------------------------------------

def total_bytes(entries: Iterable[LogEntry]) -> int:
    """Sum the response sizes across all entries."""
    return reduce(lambda acc, entry: acc + entry["size"], entries, 0)


def count(entries: Iterable[LogEntry]) -> int:
    """Count entries without materializing them."""
    return reduce(lambda acc, _: acc + 1, entries, 0)


def max_response(entries: Iterable[LogEntry]) -> LogEntry | None:
    """Return the single largest response, or None for an empty stream."""
    return reduce(
        lambda best, entry: entry if best is None or entry["size"] > best["size"] else best,
        entries,
        None,
    )


# --- composition ------------------------------------------------------------

def pipe(source: Iterable[LogEntry], *stages: Stage):
    """Thread `source` through each stage left to right.

    Purely lazy while the stages are lazy: nothing is read from the underlying
    file until the result is iterated, and a terminal stage like `count` pulls
    entries through one at a time.

    >>> list(pipe([{"status": 404, "path": "/x"}], filter_errors, project("path")))
    [('/x',)]
    """
    return reduce(lambda stream, stage: stage(stream), stages, source)


def compose(*stages: Stage) -> Stage:
    """Return a reusable stage that applies `stages` in order."""
    return lambda source: pipe(source, *stages)


def _at(entry: LogEntry) -> datetime:
    """Entry timestamp as an aware datetime; unparseable stamps sort first.

    The sentinel carries a UTC tzinfo on purpose — combined-log timestamps are
    always offset-aware, and mixing an aware value with a naive one in a `<`
    comparison raises TypeError. Callers must pass aware `start`/`end` bounds
    for the same reason.
    """
    return parse_timestamp(entry["timestamp"]) or _EPOCH_SENTINEL


# --- functools.partial specializations --------------------------------------
# Ready-made one-argument stages for the most common filters.
only_404: Stage = partial(filter_by_status, status=404)
only_500: Stage = partial(filter_by_status, status=500)
only_ok: Stage = partial(filter_by_status, status=200)
only_get: Stage = partial(filter_by_method, method="GET")
only_post: Stage = partial(filter_by_method, method="POST")
only_api: Stage = partial(filter_by_prefix, prefix="/api")
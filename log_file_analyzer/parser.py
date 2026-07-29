"""Turn raw log lines into structured records using the compiled patterns."""

from __future__ import annotations

from typing import Iterable, Iterator, Optional, TypedDict


class LogEntry(TypedDict, total=False):
    ip: str
    user: str
    timestamp: str
    method: str
    url: str
    protocol: str
    status: int
    size: int
    referer: str
    agent: str


def parse_line(line: str) -> Optional[LogEntry]:
    """Parse a single log line into a LogEntry dict, or None if it doesn't match.

    TODO: match against COMBINED_LOG_PATTERN, pull `.groupdict()`, and coerce
    `status`/`size` to ints ("-" size -> 0).
    """
    raise NotImplementedError


def parse_lines(lines: Iterable[str]) -> Iterator[LogEntry]:
    """Map parse_line over a stream of lines, dropping unparseable ones.

    TODO: yield each successfully parsed entry (generator, not a list).
    """
    raise NotImplementedError
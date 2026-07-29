"""Turn raw log lines into structured records using the compiled patterns."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Iterator, Optional, TypedDict

from decorators import cache
from patterns import (
    COMBINED_LOG_PATTERN,
    TIMESTAMP_FORMAT,
    clean_line,
    is_valid_ip,
    strip_query,
)


class LogEntry(TypedDict, total=False):
    ip: str
    user: str
    timestamp: str
    method: str
    url: str
    path: str
    protocol: str
    status: int
    size: int
    referer: str
    agent: str


@cache
def parse_timestamp(timestamp: str) -> Optional[datetime]:
    """Convert a combined-log timestamp into a timezone-aware `datetime`.

    Memoized with `functools.lru_cache`: a busy server emits thousands of hits
    per second, so the same timestamp string recurs constantly and `strptime`
    is comparatively expensive.

    >>> parse_timestamp("10/Oct/2000:13:55:36 -0700").hour
    13
    >>> parse_timestamp("not a date") is None
    True
    """
    try:
        return datetime.strptime(timestamp, TIMESTAMP_FORMAT)
    except ValueError:
        return None


def parse_line(line: str, strict: bool = False) -> Optional[LogEntry]:
    """Parse a single log line into a `LogEntry`, or `None` if it doesn't match.

    The line is normalized with `clean_line()` first, then matched against
    `COMBINED_LOG_PATTERN`. Named groups become dict keys directly via
    `.groupdict()`; `status` and `size` are coerced to `int` (a "-" size, which
    Apache writes for 304s, becomes 0).

    With `strict=True` an entry whose client address fails IPv4 validation is
    rejected, which is useful for spotting corrupted or spoofed lines.

    >>> entry = parse_line(
    ...     '127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] '
    ...     '"GET /index.html?a=1 HTTP/1.0" 200 2326'
    ... )
    >>> entry["status"], entry["size"], entry["path"]
    (200, 2326, '/index.html')
    """
    match = COMBINED_LOG_PATTERN.match(clean_line(line))
    if match is None:
        return None

    fields = match.groupdict()
    if strict and not is_valid_ip(fields["ip"]):
        return None

    size = fields["size"]
    entry: LogEntry = {
        "ip": fields["ip"],
        "user": fields["user"],
        "timestamp": fields["timestamp"],
        "method": fields["method"],
        "url": fields["url"],
        "path": strip_query(fields["url"]),
        "protocol": fields["protocol"],
        "status": int(fields["status"]),
        "size": 0 if size == "-" else int(size),
        # The referer/agent group is optional — plain "common" format omits it.
        "referer": fields["referer"] or "-",
        "agent": fields["agent"] or "-",
    }
    return entry


def parse_lines(lines: Iterable[str], strict: bool = False) -> Iterator[LogEntry]:
    """Map `parse_line` over a stream of lines, dropping the unparseable ones.

    A generator, never a list: pairing it with `read_lines()` gives an
    end-to-end streaming pipeline whose peak memory is one line plus one entry,
    regardless of file size.
    """
    for entry in map(lambda line: parse_line(line, strict=strict), lines):
        if entry is not None:
            yield entry


def parse_file_stats(lines: Iterable[str]) -> tuple[list[LogEntry], int]:
    """Parse a stream eagerly, also returning how many lines failed to match.

    Materializes its results, so prefer `parse_lines` for large files. Exists
    for the CLI's `malformed_lines` diagnostic, where the count matters.
    """
    entries: list[LogEntry] = []
    malformed = 0
    for line in lines:
        entry = parse_line(line)
        if entry is None:
            malformed += 1
        else:
            entries.append(entry)
    return entries, malformed
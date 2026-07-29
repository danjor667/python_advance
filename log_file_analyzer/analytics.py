"""Aggregation and grouping using itertools and functools."""

from __future__ import annotations

import itertools
from collections import Counter
from functools import reduce
from operator import itemgetter
from typing import Any, Iterable

from parser import LogEntry, parse_timestamp

STATUS_CLASSES = {
    2: "success",
    3: "redirect",
    4: "client_error",
    5: "server_error",
}


def count_by_status(entries: Iterable[LogEntry]) -> dict[int, int]:
    """Return a {status_code: count} mapping, ordered by status code.

    Uses `itertools.groupby`, which only groups *consecutive* equal keys — so
    the input must be sorted by that key first. Sorting means materializing the
    stream, which is the cost of using `groupby` on an arbitrarily-ordered
    field. There are only a handful of distinct status codes in practice, so
    `count_by_hour` (below) shows the streaming case where no sort is needed.

    >>> count_by_status([{"status": 200}, {"status": 404}, {"status": 200}])
    {200: 2, 404: 1}
    """
    ordered = sorted(entries, key=itemgetter("status"))
    return {
        status: sum(1 for _ in group)
        for status, group in itertools.groupby(ordered, key=itemgetter("status"))
    }


def count_by_status_class(entries: Iterable[LogEntry]) -> dict[str, int]:
    """Return counts bucketed into 2xx/3xx/4xx/5xx families.

    >>> count_by_status_class([{"status": 200}, {"status": 503}])
    {'success': 1, 'server_error': 1}
    """
    counter: Counter[str] = Counter(
        STATUS_CLASSES.get(entry["status"] // 100, "other") for entry in entries
    )
    return dict(counter)


def count_by_ip(entries: Iterable[LogEntry]) -> dict[str, int]:
    """Return a {ip: request_count} mapping.

    Implemented with `functools.reduce` over a `Counter` accumulator: a single
    streaming pass whose memory grows with the number of *distinct* clients,
    not with the number of log lines.
    """
    return dict(
        reduce(
            lambda counter, entry: counter.update((entry["ip"],)) or counter,
            entries,
            Counter(),
        )
    )


def count_by_hour(entries: Iterable[LogEntry]) -> dict[str, int]:
    """Return a {'YYYY-MM-DD HH': count} mapping of traffic per hour.

    This is `groupby` used the way it's meant to be used: access logs are
    already in chronological order, so hours arrive as contiguous runs and no
    sort — and therefore no buffering of the whole file — is required.

    Entries whose timestamp fails to parse are grouped under "unknown".
    """
    keyed = map(lambda entry: (_hour_key(entry), entry), entries)
    counts: dict[str, int] = {}
    for hour, group in itertools.groupby(keyed, key=itemgetter(0)):
        # `+=` rather than `=` so an out-of-order file still totals correctly.
        counts[hour] = counts.get(hour, 0) + sum(1 for _ in group)
    return counts


def top_urls(entries: Iterable[LogEntry], n: int = 10) -> list[tuple[str, int]]:
    """Return the `n` most requested paths as (path, count) pairs.

    Query strings are already stripped by the parser, so `/search?q=a` and
    `/search?q=b` aggregate together under `/search`.
    """
    counter = Counter(entry["path"] for entry in entries)
    return list(itertools.islice(counter.most_common(), n))


def top_ips(entries: Iterable[LogEntry], n: int = 10) -> list[tuple[str, int]]:
    """Return the `n` busiest client IPs as (ip, count) pairs."""
    counter = Counter(entry["ip"] for entry in entries)
    return list(itertools.islice(counter.most_common(), n))


def build_report(entries: Iterable[LogEntry], top_n: int = 10) -> dict[str, Any]:
    """Assemble a full analytics report in a single streaming pass.

    Calling the helpers above one after another would need one pass each, and a
    generator can only be walked once — so this folds every counter at the same
    time with `functools.reduce`. Peak memory stays proportional to the number
    of distinct keys, so a 10 GB log reports in the same footprint as a 10 MB
    one.
    """
    acc = reduce(_accumulate, entries, _empty_accumulator())

    total = acc["total_requests"]
    errors = acc["error_count"]
    return {
        "summary": {
            "total_requests": total,
            "unique_ips": len(acc["by_ip"]),
            "unique_paths": len(acc["by_path"]),
            "total_bytes": acc["total_bytes"],
            "average_bytes": round(acc["total_bytes"] / total, 2) if total else 0,
            "error_count": errors,
            "error_rate": round(errors / total, 4) if total else 0.0,
            "first_seen": acc["first_seen"],
            "last_seen": acc["last_seen"],
        },
        "by_status": dict(sorted(acc["by_status"].items())),
        "by_status_class": dict(sorted(acc["by_status_class"].items())),
        "by_method": dict(acc["by_method"].most_common()),
        "by_hour": dict(acc["by_hour"]),
        "top_paths": list(itertools.islice(acc["by_path"].most_common(), top_n)),
        "top_ips": list(itertools.islice(acc["by_ip"].most_common(), top_n)),
        "top_error_paths": list(itertools.islice(acc["by_error_path"].most_common(), top_n)),
    }


def _empty_accumulator() -> dict[str, Any]:
    return {
        "total_requests": 0,
        "total_bytes": 0,
        "error_count": 0,
        "first_seen": None,
        "last_seen": None,
        "by_status": Counter(),
        "by_status_class": Counter(),
        "by_ip": Counter(),
        "by_path": Counter(),
        "by_method": Counter(),
        "by_hour": Counter(),
        "by_error_path": Counter(),
    }


def _accumulate(acc: dict[str, Any], entry: LogEntry) -> dict[str, Any]:
    """Fold one entry into the running accumulator (mutates and returns `acc`)."""
    status = entry["status"]
    acc["total_requests"] += 1
    acc["total_bytes"] += entry["size"]
    acc["by_status"][status] += 1
    acc["by_status_class"][STATUS_CLASSES.get(status // 100, "other")] += 1
    acc["by_ip"][entry["ip"]] += 1
    acc["by_path"][entry["path"]] += 1
    acc["by_method"][entry["method"]] += 1
    acc["by_hour"][_hour_key(entry)] += 1

    if status >= 400:
        acc["error_count"] += 1
        acc["by_error_path"][entry["path"]] += 1

    stamp = entry["timestamp"]
    if acc["first_seen"] is None:
        acc["first_seen"] = stamp
    acc["last_seen"] = stamp
    return acc


def _hour_key(entry: LogEntry) -> str:
    """Bucket key for an entry's hour, e.g. '2026-07-27 13'."""
    moment = parse_timestamp(entry["timestamp"])
    return moment.strftime("%Y-%m-%d %H") if moment else "unknown"

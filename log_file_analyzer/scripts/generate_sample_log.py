"""Generate a deterministic sample access log for tests, demos, and benchmarks.

    python scripts/generate_sample_log.py --lines 1200 -o data/access.log

Timestamps increase monotonically, because the streaming parts of the analyzer
(`itertools.takewhile` time-range filtering, `itertools.groupby` hourly
grouping) assume a chronologically ordered file — the same assumption a real
web server satisfies.

A small share of lines are deliberately malformed so the parser's
drop-and-continue behaviour has something to exercise.
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=-7))
START = datetime(2026, 3, 14, 0, 0, 0, tzinfo=TZ)

# (path, weight) — a plausible traffic mix for a small site with an API.
PATHS = [
    ("/", 90),
    ("/index.html", 60),
    ("/about", 25),
    ("/contact", 18),
    ("/pricing", 22),
    ("/blog", 40),
    ("/blog/python-generators", 30),
    ("/blog/regex-basics", 26),
    ("/blog/functional-python", 24),
    ("/static/css/main.css", 70),
    ("/static/js/app.js", 68),
    ("/static/img/logo.png", 55),
    ("/favicon.ico", 45),
    ("/robots.txt", 8),
    ("/api/v1/users", 35),
    ("/api/v1/users/42", 20),
    ("/api/v1/orders", 30),
    ("/api/v1/search", 28),
    ("/api/v1/health", 50),
    ("/login", 30),
    ("/logout", 12),
    ("/admin", 6),
    ("/wp-admin.php", 5),      # scanner noise -> 404
    ("/.env", 4),              # scanner noise -> 403
]

QUERIES = ["", "", "", "?page=2", "?page=3", "?sort=desc", "?q=python", "?token=s3cr3t"]

METHODS = [("GET", 82), ("POST", 12), ("PUT", 3), ("DELETE", 2), ("HEAD", 1)]

AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
    "curl/8.4.0",
    "python-requests/2.31.0",
    "Googlebot/2.1 (+http://www.google.com/bot.html)",
]

REFERERS = ["-", "-", "https://example.com/", "https://news.ycombinator.com/",
            "https://www.google.com/", "https://example.com/blog"]

# Malformed shapes the parser must reject without blowing up.
MALFORMED = [
    "this is not a log line at all",
    '10.0.0.1 - - [garbled timestamp] "GET /x HTTP/1.1" 200 12',
    '192.168.1.1 - - [14/Mar/2026:03:12:44 -0700] "GET /truncated',
    "",
    '203.0.113.9 - - [14/Mar/2026:04:01:02 -0700] "get /lowercase HTTP/1.1" 200 55',
]


def weighted(items: list[tuple[str, int]], rng: random.Random) -> str:
    values, weights = zip(*items)
    return rng.choices(values, weights=weights, k=1)[0]


def pick_status(path: str, method: str, rng: random.Random) -> int:
    """Status codes correlated with the path, so reports show real patterns."""
    if path in ("/wp-admin.php",):
        return 404
    if path == "/.env":
        return 403
    if path == "/admin":
        return rng.choices([200, 401, 403], weights=[3, 5, 2])[0]
    if path == "/login":
        return rng.choices([200, 302, 401], weights=[5, 3, 2])[0]
    if path.startswith("/static") or path == "/favicon.ico":
        return rng.choices([200, 304], weights=[7, 3])[0]
    if path.startswith("/api"):
        return rng.choices([200, 201, 400, 404, 500, 503], weights=[70, 8, 6, 8, 5, 3])[0]
    if method == "POST":
        return rng.choices([200, 201, 302, 400, 500], weights=[50, 20, 15, 10, 5])[0]
    return rng.choices([200, 301, 304, 404, 500], weights=[80, 4, 8, 6, 2])[0]


def pick_size(status: int, path: str, rng: random.Random) -> str:
    if status == 304:
        return "-"
    if status >= 400:
        return str(rng.randint(120, 900))
    if path.startswith("/static"):
        return str(rng.randint(1_200, 180_000))
    return str(rng.randint(400, 24_000))


def client_ip(rng: random.Random) -> str:
    """Mostly a small pool of regulars, occasionally a fresh visitor."""
    if rng.random() < 0.70:
        return rng.choice(REGULARS)
    return f"198.51.100.{rng.randint(1, 254)}"


def generate(lines: int, seed: int = 1337, day_offset: int = 0) -> list[str]:
    """Build `lines` log lines starting `day_offset` days after START.

    The offset exists so a second file can continue where the first left off —
    chaining rotated logs with `read_many()` then still yields one
    chronologically ordered stream.
    """
    rng = random.Random(seed)
    moment = START + timedelta(days=day_offset)
    out: list[str] = []

    for index in range(lines):
        # A real page view fires several requests in the same second (the HTML
        # plus its CSS, JS, and images), so ~40% of lines reuse the previous
        # timestamp. That repetition is what makes caching parse_timestamp
        # worthwhile — with one unique stamp per line the cache never hits.
        if rng.random() > 0.4:
            # Otherwise advance the clock, with a nightly lull and a daytime peak.
            gap = 8 if 9 <= moment.hour <= 17 else 45
            moment += timedelta(seconds=rng.randint(1, gap))

        if index and index % 220 == 0:
            out.append(rng.choice(MALFORMED))
            continue

        path = weighted(PATHS, rng)
        method = weighted(METHODS, rng)
        url = path + (rng.choice(QUERIES) if path.startswith(("/api", "/blog")) else "")
        status = pick_status(path, method, rng)
        size = pick_size(status, path, rng)
        user = "frank" if path == "/admin" and status == 200 else "-"

        out.append(
            f"{client_ip(rng)} - {user} "
            f"[{moment.strftime('%d/%b/%Y:%H:%M:%S %z')}] "
            f'"{method} {url} HTTP/1.1" {status} {size} '
            f'"{rng.choice(REFERERS)}" "{rng.choice(AGENTS)}"'
        )

    return out


REGULARS = [
    "192.0.2.10", "192.0.2.11", "192.0.2.12", "192.0.2.25",
    "203.0.113.7", "203.0.113.8", "203.0.113.42",
    "198.51.100.3", "198.51.100.17", "10.0.0.5",
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", "--lines", type=int, default=1200)
    parser.add_argument("-s", "--seed", type=int, default=1337)
    parser.add_argument("-o", "--output", default="data/access.log")
    parser.add_argument(
        "-d", "--day-offset", type=int, default=0,
        help="Start this many days after the base date (for rotated files).",
    )
    args = parser.parse_args(argv)

    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = generate(args.lines, args.seed, args.day_offset)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {args.lines} lines to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
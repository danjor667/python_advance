# Usage Guide

Practical recipes for the Log File Analyzer. For *why* things are built the way
they are — regex breakdowns, pipeline design, benchmark methodology — see
[README.md](README.md).

Every output below is real, produced against the committed `data/access.log`
(1,200 lines, 1,196 of them parseable).

**Contents**

1. [Setup](#1-setup)
2. [Command line](#2-command-line)
3. [Python API](#3-python-api)
4. [Cookbook](#4-cookbook)
5. [Working with large files](#5-working-with-large-files)
6. [Extending the analyzer](#6-extending-the-analyzer)
7. [Troubleshooting](#7-troubleshooting)

---

## 1. Setup

There is nothing to install. The modules live at the project root, so run
everything from there:

```bash
cd log_file_analyzer
python cli.py data/access.log
```

Requires Python 3.11+. There are no runtime dependencies — everything comes from
the standard library. Only the tests need anything extra:

```bash
pip install pytest pytest-cov
```

Verify it works:

```bash
pytest                            # 300 passed
python cli.py data/access.log -n 3   # prints a JSON report
```

To use the modules from a script of your own, put it in this directory too, or
point Python at the directory:

```bash
PYTHONPATH=/path/to/log_file_analyzer python your_script.py
```

### Getting a log to analyze

The repo ships two sample logs. To make more:

```bash
# 5,000 lines, different seed, starting two days after the base date
python scripts/generate_sample_log.py --lines 5000 --seed 7 --day-offset 2 \
    -o data/big.log
```

Real Apache/Nginx logs work directly — the parser expects **combined** format
and also accepts **common** format (no referer/user-agent).

---

## 2. Command line

```
python cli.py LOGFILE [LOGFILE ...] [options]
```

| Option | Effect |
| --- | --- |
| `-o, --output PATH` | Write JSON to a file instead of stdout |
| `-n, --top N` | Rows in each top-N list (default `10`) |
| `--errors-only` | Keep only 4xx/5xx responses |
| `--status CODE` | Keep only one status code |
| `--prefix PATH` | Keep only paths starting with this prefix |
| `--strict` | Drop entries whose client address isn't valid IPv4 |
| `-v, --verbose` | Timings and call traces to **stderr** |
| `-h, --help` | Full help |

Exit codes: `0` success, `1` a log file was missing, `2` bad arguments.

### The report structure

```jsonc
{
  "summary":         { /* totals, uniques, error rate, time span */ },
  "by_status":       { "200": 862, "404": 64, ... },
  "by_status_class": { "success": 862, "client_error": 102, ... },
  "by_method":       { "GET": 981, "POST": 134, ... },
  "by_hour":         { "2026-03-14 00": 237, ... },
  "top_paths":       [ ["/", 120], ... ],
  "top_ips":         [ ["192.0.2.11", 103], ... ],
  "top_error_paths": [ ["/api/v1/health", 19], ... ],
  "sources":         [ "data/access.log" ]
}
```

### Worked examples

**Full report:**

```bash
$ python cli.py data/access.log
{
  "summary": {
    "total_requests": 1196,
    "unique_ips": 201,
    "unique_paths": 25,
    "total_bytes": 27658502,
    "average_bytes": 23125.84,
    "error_count": 134,
    "error_rate": 0.112,
    "first_seen": "14/Mar/2026:00:00:35 -0700",
    "last_seen": "14/Mar/2026:04:51:39 -0700"
  },
  ...
}
```

**Only failures, top 3:**

```bash
$ python cli.py data/access.log --errors-only -n 3
```
```jsonc
"summary":  { "total_requests": 134, "error_rate": 1.0, "unique_paths": 20 },
"by_status": { "400": 18, "401": 15, "403": 5, "404": 64, "500": 24, "503": 8 },
"top_error_paths": [ ["/api/v1/health", 19], ["/api/v1/users", 17],
                     ["/api/v1/orders", 13] ]
```

**Just the API surface:**

```bash
$ python cli.py data/access.log --prefix /api -n 3
# 252 requests
# top_paths: /api/v1/health (79), /api/v1/users (63), /api/v1/orders (45)
```

**Combine filters** — they intersect, applied in the order errors → status →
prefix:

```bash
python cli.py data/access.log --errors-only --status 500 --prefix /api
```

**Chain rotated logs** into one report:

```bash
python cli.py data/access.log data/access-secondary.log     # 1,495 requests
python cli.py /var/log/nginx/access.log*                    # shell glob
```

Files are opened lazily and in order, so keep them chronological if you plan to
use time-window filtering.

**Save to a file** (stdout stays empty):

```bash
python cli.py data/access.log -o report.json
```

**Timings on stderr, JSON on stdout** — so you can pipe and profile at once:

```bash
$ python cli.py data/access.log -v 2>timings.log | jq '.summary.error_rate'
0.112
$ cat timings.log
INFO decorators: build_report took 0.020051s
```

**Reject corrupted client addresses:**

```bash
python cli.py data/access.log --strict
```

### Piping to `jq`

The output is plain JSON, so `jq` handles the slicing:

```bash
python cli.py data/access.log | jq '.top_paths[] | "\(.[1])\t\(.[0])"' -r
python cli.py data/access.log | jq '.by_hour | to_entries | max_by(.value)'
python cli.py data/access.log --errors-only | jq '.top_error_paths[0]'
```

---

## 3. Python API

### The three-line version

```python
from analytics import build_report
from parser import parse_lines
from reader import read_lines

report = build_report(parse_lines(read_lines("data/access.log")))
print(report["summary"]["error_rate"])       # 0.112
```

Read that inside-out: `read_lines` yields strings, `parse_lines` turns each into
a dict, `build_report` folds them into counters. Nothing is held in memory but
the current line and the counters.

### The building blocks

Each layer is one module — import from whichever you need.

| Layer | Module | Functions |
| --- | --- | --- |
| **Read** | `reader` | `read_lines(path)`, `read_many(paths)`, `batched(it, size)`, `paginate(it, page, per_page)`, `LogBatcher` |
| **Parse** | `parser` | `parse_line(line, strict=False)`, `parse_lines(lines)`, `parse_timestamp(str)` |
| **Filter** | `pipeline` | `filter_by_status`, `filter_errors`, `filter_by_method`, `filter_by_prefix`, `in_time_range` |
| **Transform** | `pipeline` | `select_fields`, `project`, `add_field` |
| **Reduce** | `pipeline` | `total_bytes`, `count`, `max_response` |
| **Compose** | `pipeline` | `pipe`, `compose`, and the `partial` presets `only_404` / `only_500` / `only_ok` / `only_get` / `only_post` / `only_api` |
| **Aggregate** | `analytics` | `build_report`, `count_by_status`, `count_by_status_class`, `count_by_ip`, `count_by_hour`, `top_urls`, `top_ips` |
| **Validate/clean** | `patterns` | `is_valid_ip`, `is_valid_email`, `is_valid_url`, `clean_line`, `redact`, `strip_query` |
| **Decorate** | `decorators` | `timer`, `log_call`, `cache` |

### What a parsed entry looks like

```python
>>> parse_line(
...     '192.0.2.10 - frank [14/Mar/2026:09:15:32 -0700] '
...     '"GET /blog?page=2 HTTP/1.1" 200 4821 "https://example.com/" "Mozilla/5.0"'
... )
{'ip': '192.0.2.10',
 'user': 'frank',
 'timestamp': '14/Mar/2026:09:15:32 -0700',
 'method': 'GET',
 'url': '/blog?page=2',        # as requested
 'path': '/blog',              # query stripped — this is what reports group on
 'protocol': 'HTTP/1.1',
 'status': 200,                # int, not str
 'size': 4821,                 # int; a "-" size becomes 0
 'referer': 'https://example.com/',
 'agent': 'Mozilla/5.0'}
```

A line that doesn't match returns `None`; `parse_lines` drops those silently.
Use `parse_file_stats` when you want the count:

```python
>>> from parser import parse_file_stats
>>> entries, malformed = parse_file_stats(read_lines("data/access.log"))
>>> len(entries), malformed
(1196, 4)
```

### Building pipelines

Every stage takes the stream first and returns a lazy iterator, so `pipe`
threads them left to right:

```python
from functools import partial

from parser import parse_lines
from pipeline import filter_errors, pipe, project
from reader import read_lines

entries = parse_lines(read_lines("data/access.log"))

failures = pipe(entries,
                filter_errors,
                project("status", "path"))

next(failures)        # (404, '/api/v1/users')
```

Bind arguments with `functools.partial` to turn any filter into a stage:

```python
api_500s = pipe(parse_lines(read_lines("data/access.log")),
                partial(filter_by_prefix, prefix="/api"),
                partial(filter_by_status, status=500))

build_report(api_500s)["summary"]["total_requests"]     # 14
```

The common ones are pre-bound:

```python
count(only_404(parse_lines(read_lines("data/access.log"))))    # 64
```

Save a chain for reuse with `compose`:

```python
error_paths = compose(filter_errors, project("path"))

list(itertools.islice(error_paths(entries), 3))
# [('/api/v1/users',), ('/login',), ('/admin',)]
```

> **One stream, one pass.** `parse_lines(...)` returns a generator, and a
> generator is consumed once. Re-parse for each independent question, or call
> `list()` once if the data is small enough to hold:
>
> ```python
> entries = list(parse_lines(read_lines("data/access.log")))   # now reusable
> ```

---

## 4. Cookbook

### Which endpoints fail the most?

```python
report = build_report(parse_lines(read_lines("data/access.log")))
report["top_error_paths"][:3]
# [('/api/v1/health', 19), ('/api/v1/users', 17), ('/api/v1/orders', 13)]
```

### What are the busiest pages?

```python
top_urls(parse_lines(read_lines("data/access.log")), n=5)
# [('/', 120), ('/static/css/main.css', 115), ('/index.html', 98),
#  ('/static/img/logo.png', 96), ('/static/js/app.js', 95)]
```

### Who is sending the most requests?

```python
top_ips(parse_lines(read_lines("data/access.log")), n=3)
# [('192.0.2.11', 103), ('198.51.100.3', 92), ('203.0.113.8', 90)]
```

### How is traffic split across status families?

```python
count_by_status_class(parse_lines(read_lines("data/access.log")))
# {'redirect': 200, 'success': 862, 'client_error': 102, 'server_error': 32}
```

### When is the site busiest?

```python
hours = count_by_hour(parse_lines(read_lines("data/access.log")))
# {'2026-03-14 00': 237, '2026-03-14 01': 216, 'unknown': 1, ...}

max(((h, c) for h, c in hours.items() if h != "unknown"), key=lambda kv: kv[1])
```

`"unknown"` collects entries whose timestamp didn't parse.

### Requests in a specific hour

`in_time_range` is half-open — `[start, end)` — and needs **timezone-aware**
bounds, because log timestamps carry an offset:

```python
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=-7))
start = datetime(2026, 3, 14, 1, 0, tzinfo=TZ)
end   = datetime(2026, 3, 14, 2, 0, tzinfo=TZ)

count(in_time_range(parse_lines(read_lines("data/access.log")), start, end))   # 217
```

This assumes the file is chronological, which lets it **stop reading** at `end`
instead of scanning to EOF. A naive datetime raises `TypeError`.

### How much bandwidth did errors cost?

```python
total_bytes(pipe(parse_lines(read_lines("data/access.log")), filter_errors))
# 67066
```

### What was the single largest response?

```python
biggest = max_response(parse_lines(read_lines("data/access.log")))
biggest["path"], biggest["size"]
# ('/static/css/main.css', 179983)
```

### Export a flat table

```python
rows = select_fields(parse_lines(read_lines("data/access.log")),
                     "ip", "status", "path")
next(iter(rows))
# ('198.51.100.86', 304, '/favicon.ico')
```

Straight to CSV:

```python
import csv

with open("requests.csv", "w", newline="") as fh:
    writer = csv.writer(fh)
    writer.writerow(["ip", "status", "path"])
    writer.writerows(select_fields(parse_lines(read_lines("access.log")),
                                   "ip", "status", "path"))
```

Streams row by row — the CSV can be far larger than RAM.

### Add a derived column

```python
sized = pipe(parse_lines(read_lines("data/access.log")),
             only_ok,
             partial(add_field, name="kb", func=lambda e: round(e["size"] / 1024, 1)))

next(iter(sized))["kb"]     # 20.7
```

`add_field` copies each entry rather than mutating it, so the source stream is
untouched.

### Scrub secrets before sharing a report

```python
redact("/api/v1/search?token=abc123&q=x")
# '/api/v1/search?token=REDACTED&q=x'
```

Handles `token`, `session`, `api_key`, and `password`, case-insensitively.

### Validate fields

```python
is_valid_ip("192.0.2.10")      # True
is_valid_ip("999.1.1.1")       # False — octet out of range
is_valid_url("https://a.com")  # True
is_valid_email("a@b.co")       # True
```

Pass `strict=True` to drop bad-IP entries during parsing:

```python
parse_lines(read_lines("access.log"), strict=True)
```

### Merge rotated logs

```python
count(parse_lines(read_many(["data/access.log", "data/access-secondary.log"])))
# 1495
```

```python
from pathlib import Path
count(parse_lines(read_many(sorted(Path("/var/log/nginx").glob("access.log*")))))
```

Sort the paths — `read_many` preserves the order you give it.

### Time a slow step

```python
timed_report = timer(build_report)
timed_report(parse_lines(read_lines("data/access.log")))
timed_report.last_duration       # 0.0132
```

Or trace calls while debugging:

```python
import logging
logging.basicConfig(level=logging.DEBUG)

traced = log_call(parse_line)
traced('192.0.2.1 - - [14/Mar/2026:09:00:00 -0700] "GET / HTTP/1.1" 200 1')
# DEBUG:decorators:-> parse_line('192.0.2.1 - - [14/Mar/2026:09:00:00 -0700] "GET / HTTP/1.1"…)
# DEBUG:decorators:<- parse_line = {'ip': '192.0.2.1', 'user': '-', 'timestamp': '14/Mar/2026:0…
```

Arguments and results are truncated at 60 characters — at log-processing volume
an untruncated `repr` would swamp the output.

### Check the timestamp cache

```python
parse_timestamp.cache_clear()
build_report(parse_lines(read_lines("data/access.log")))
parse_timestamp.cache_info()
# CacheInfo(hits=439, misses=757, maxsize=None, currsize=757)
```

A 37% hit rate on this log. Requests sharing a second (a page plus its assets)
are what produce hits — on a log with one unique stamp per line it would be 0%.

---

## 5. Working with large files

Everything up to a `reduce` is lazy, so a 10 GB log costs about the same memory
as a 10 MB one (~1,200× less than the list-based equivalent — see the
[benchmark](README.md#3-generators-memory-efficiency)).

### Do

```python
build_report(parse_lines(read_lines(path)))                 # streams
count(filter_errors(parse_lines(read_lines(path))))         # streams
```

### Don't

```python
lines   = open(path).readlines()                            # whole file in RAM
entries = list(parse_lines(read_lines(path)))               # every entry in RAM
sorted(parse_lines(read_lines(path)), key=...)              # sorting must buffer
```

`count_by_status` also sorts internally, so it buffers. `build_report` doesn't —
prefer it on big inputs.

### Process in chunks

For work that needs a window rather than a single line — bulk inserts, batched
API calls:

```python
from reader import batched

for chunk in batched(parse_lines(read_lines(path)), 1000):
    database.insert_many(chunk)       # 1,000 entries in memory at a time
```

`LogBatcher` does the same with an explicit iterator class:

```python
for batch in LogBatcher(read_lines(path), size=500):
    print(len(batch))                 # 500, 500, ..., 200
```

### Peek without reading it all

```python
paginate(parse_lines(read_lines(path)), page=1, per_page=3)
# entries 3-5 only; the rest of the file is never read
```

```python
import itertools
first_ten = list(itertools.islice(parse_lines(read_lines(path)), 10))
```

### Stop early

Use `in_time_range` or `take_until` rather than filtering by hand — they abandon
the stream at the boundary instead of walking to EOF:

```python
from pipeline import take_until

count(take_until(parse_lines(read_lines(path)), end))   # stops at `end`
```

---

## 6. Extending the analyzer

### Add a filter

Follow the convention — stream first, extra arguments by keyword — and it works
with `partial`, `pipe`, and `compose` for free:

```python
# pipeline.py

def filter_by_agent(entries, substring: str):
    """Keep only entries whose user-agent contains `substring`."""
    return filter(lambda entry: substring in entry["agent"], entries)


only_bots = partial(filter_by_agent, substring="bot")
```

```python
count(only_bots(parse_lines(read_lines("data/access.log"))))
```

### Add a report section

Report building is one `reduce`, so extend the accumulator, not the caller:

```python
# analytics.py — 1. add the counter
def _empty_accumulator():
    return { ..., "by_agent": Counter() }

# 2. fold each entry into it
def _accumulate(acc, entry):
    ...
    acc["by_agent"][entry["agent"]] += 1
    return acc

# 3. expose it
def build_report(entries, top_n=10):
    ...
    return { ..., "top_agents": list(itertools.islice(acc["by_agent"].most_common(), top_n)) }
```

Still one pass over the stream, still bounded memory.

### Support another log format

Add a pattern with the same named groups and swap it in `parse_line`:

```python
# patterns.py
NGINX_ERROR_PATTERN = re.compile(
    r"(?P<timestamp>\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}) "
    r"\[(?P<level>\w+)\] .*?client: (?P<ip>\S+?),"
)
```

Keeping the group names identical means every downstream stage keeps working
unchanged — that's the payoff of `groupdict()`-driven parsing.

### Add a decorator

```python
def retry(times: int = 3):
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(times):
                try:
                    return func(*args, **kwargs)
                except OSError:
                    if attempt == times - 1:
                        raise
        return wrapper
    return decorator
```

Use `functools.wraps` so it stacks cleanly with `@timer` and `@log_call`.

### Run the tests

```bash
pytest                          # everything
pytest tests/test_pipeline.py   # one module
pytest -k "takewhile" -v        # by name
pytest --doctest-modules src    # docstring examples only
```

New code needs a test — `--doctest-modules` is enabled, so even a docstring
example is enforced.

---

## 7. Troubleshooting

**`ModuleNotFoundError: No module named 'reader'` (or `parser`, `pipeline`, …)**
You're not in `log_file_analyzer/`. Either `cd` there first, or set
`PYTHONPATH=/path/to/log_file_analyzer`.

**Report says `total_requests: 0`**
The lines aren't matching. Check one directly:

```python
>>> from parser import parse_line
>>> parse_line(open("access.log").readline())
None                       # -> format mismatch
```

Most common causes: a JSON-format log, a custom `log_format`, or lowercase HTTP
verbs (the pattern requires uppercase, since a real client never sends
lowercase). Compare against a known-good line:

```
127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET /a HTTP/1.0" 200 2326 "-" "Mozilla/5.0"
```

**Fewer requests than lines in the file**
Blank lines are skipped and unparseable lines are dropped. Count them:

```python
entries, malformed = parse_file_stats(read_lines("access.log"))
```

**Second question returns nothing**
The generator was already consumed. Re-parse, or `list()` it once:

```python
entries = list(parse_lines(read_lines(path)))
```

**`TypeError: can't compare offset-naive and offset-aware datetimes`**
`in_time_range` / `take_until` need aware bounds:

```python
datetime(2026, 3, 14, 9, tzinfo=timezone(timedelta(hours=-7)))   # not datetime(2026, 3, 14, 9)
```

**Time-window filter returns too few results**
`takewhile` stops at the first entry past the window, so an out-of-order file
truncates early. Confirm the file is chronological, or fall back to `filter`:

```python
filter(lambda e: start <= parse_timestamp(e["timestamp"]) < end, entries)
```

**Everything grouped under `"unknown"` in `by_hour`**
Timestamps aren't parsing. The expected format is
`%d/%b/%Y:%H:%M:%S %z` (`14/Mar/2026:09:15:32 -0700`); adjust
`TIMESTAMP_FORMAT` in `patterns.py` for anything else.

**Memory still climbing on a big file**
Something is materializing. Look for `list(...)`, `sorted(...)`,
`count_by_status` (it sorts), or holding entries in a local list. `build_report`
on a raw `parse_lines(read_lines(...))` chain never buffers.

**`TypeError: unhashable type` from a cached function**
`@cache` is `lru_cache`, so arguments must be hashable — no lists or dicts.

**Verbose output polluting a pipe**
It doesn't — `-v` writes to stderr. Redirect it if it's cluttering the terminal:

```bash
python cli.py access.log -v 2>/dev/null | jq .
```

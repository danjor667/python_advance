# Log File Analyzer

Parses Apache/Nginx **combined**-format access logs with regular expressions and
turns them into analytics reports — built on generators, `itertools`,
`functools`, and a functional map/filter/reduce pipeline.

The design goal is that peak memory is independent of file size: a 10 GB log
reports in roughly the same footprint as a 10 MB one.

```
$ python cli.py data/access.log -n 5
{
  "summary": {
    "total_requests": 1196,
    "unique_ips": 201,
    "unique_paths": 25,
    "total_bytes": 27658502,
    "error_count": 134,
    "error_rate": 0.112,
    "first_seen": "14/Mar/2026:00:00:35 -0700",
    "last_seen": "14/Mar/2026:04:51:39 -0700"
  },
  ...
}
```

> **Looking for how to *use* it?** [USAGE.md](USAGE.md) is the task-oriented
> guide — CLI recipes, API cookbook, large-file patterns, and troubleshooting.
> This document explains how it works and why it's built this way.

---

## Quick start

Nothing to install — the modules sit at the project root and depend only on the
standard library.

```bash
cd log_file_analyzer

# analyze the committed sample log
python cli.py data/access.log

# chain rotated files, filter, and write to disk
python cli.py data/*.log --errors-only -o report.json

# narrow to one route prefix
python cli.py data/access.log --prefix /api -n 5
```

### CLI flags

| Flag | Effect |
| --- | --- |
| `-o, --output PATH` | Write JSON to a file instead of stdout |
| `-n, --top N` | Rows in each top-N list (default 10) |
| `--errors-only` | Keep only 4xx/5xx responses |
| `--status CODE` | Keep only one status code |
| `--prefix PATH` | Keep only paths under a prefix (e.g. `/api`) |
| `--strict` | Drop entries whose client address is not valid IPv4 |
| `-v, --verbose` | Timing and call traces on stderr (stdout stays pure JSON) |

---

## Project layout

```
log_file_analyzer/
├── patterns.py          compiled regexes, validators, re.sub cleaning
├── reader.py            generators: read_lines, read_many, batching, pagination
├── parser.py            line -> LogEntry, cached timestamp parsing
├── pipeline.py          map / filter / reduce stages, partial, takewhile, compose
├── analytics.py         groupby, islice, single-pass reduce report
├── decorators.py        @timer, @log_call, @cache
├── cli.py               argparse entry point
├── tests/               300 pytest tests (incl. 14 doctests)
├── data/                sample logs — 1200 + 300 lines
├── scripts/             deterministic sample-log generator
├── benchmarks/          generator-vs-list memory and time comparison
├── README.md            this file — design and rationale
└── USAGE.md             recipes, cookbook, troubleshooting
```

---

## 1. Regular expression patterns

### The combined-log pattern

Every field is a **named group**, so `match.groupdict()` becomes the record
directly — no positional indexing to get out of sync.

```python
COMBINED_LOG_PATTERN = re.compile(
    r"(?P<ip>\S+)\s+"                                             # 1
    r"\S+\s+"                                                     # 2
    r"(?P<user>\S+)\s+"                                           # 3
    r"\[(?P<timestamp>[^\]]+)\]\s+"                               # 4
    r'"(?P<method>[A-Z]+)\s+(?P<url>\S+)\s+(?P<protocol>[^"]+)"\s+'  # 5
    r"(?P<status>\d{3})\s+"                                       # 6
    r"(?P<size>\d+|-)"                                            # 7
    r'(?:\s+"(?P<referer>[^"]*)"\s+"(?P<agent>[^"]*)")?'           # 8
)
```

Matching this line:

```
192.0.2.10 - frank [14/Mar/2026:09:15:32 -0700] "GET /blog?page=2 HTTP/1.1" 200 4821 "https://example.com/" "Mozilla/5.0"
└────┬───┘ │ └─┬─┘ └───────────┬─────────────┘  └┬┘ └────┬───┘ └───┬──┘  └┬┘ └─┬┘ └─────────┬──────────┘ └─────┬────┘
     1     2   3               4                 5a     5b        5c     6    7            8a                 8b
```

| # | Fragment | Why it's written that way |
| --- | --- | --- |
| 1 | `(?P<ip>\S+)` | `\S+` not `\d+\.\d+…` — the field can legitimately be a hostname or `-`. Strict IPv4 validation is a separate, opt-in step (`--strict`). |
| 2 | `\S+` | The RFC 1413 identity field. Captured by nothing — it is always `-` in practice, and an unnamed group keeps `groupdict()` clean. |
| 3 | `(?P<user>\S+)` | HTTP-auth username, or `-`. |
| 4 | `\[(?P<timestamp>[^\]]+)\]` | **Negated character class, not `.+`.** `.+` is greedy and would run past the closing `]` all the way to the last one on the line. `[^\]]+` cannot cross the delimiter, so it stops exactly where it should — and it's faster, because there's no backtracking. |
| 5 | `"(?P<method>[A-Z]+)\s+(?P<url>\S+)\s+(?P<protocol>[^"]+)"` | The request line, split into three fields inside one pair of quotes. `[A-Z]+` deliberately rejects a lowercase verb — a real client never sends one, so it's a useful corruption signal. |
| 6 | `(?P<status>\d{3})` | Exactly three digits. `\d+` would happily match a truncated `20` and hide a broken line. |
| 7 | `(?P<size>\d+\|-)` | Apache writes `-` rather than `0` for 304 responses; the alternation accepts both and the parser normalizes `-` to `0`. |
| 8 | `(?:\s+"…"\s+"…")?` | A **non-capturing, optional** group. Optional because plain "common" format omits referer and agent; non-capturing (`?:`) because the wrapper itself isn't a field. When absent, both named groups come back `None` and the parser substitutes `-`. |

Everything is compiled **once at import time**. `re.compile` at module level
beats calling `re.match(pattern_string, ...)` in a loop, which pays a cache
lookup on every one of a million lines.

### Validation patterns

```python
IP_PATTERN    = r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$"
EMAIL_PATTERN = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
URL_PATTERN   = r"^https?://[^\s/$.?#].[^\s]*$"
```

`IP_PATTERN` is the interesting one. The naive `\d{1,3}(\.\d{1,3}){3}` accepts
`999.999.999.999`. The three-branch alternation encodes the 0–255 range in the
grammar itself:

* `25[0-5]` — 250–255
* `2[0-4]\d` — 200–249
* `1?\d?\d` — 0–199

`{3}` repeats "octet + dot", then a final octet follows. Anchors (`^`/`$`) matter
just as much: without them `is_valid_ip("999.1.2.3.4")` would find a match
somewhere in the middle and return `True`.

### `re.sub()` for cleaning

Three substitution passes, each with a distinct job:

```python
clean_line("1.2.3.4  -   -  [x]")     # -> '1.2.3.4 - - [x]'   collapse whitespace
clean_line("GET \x00/index.html")     # -> 'GET /index.html'   strip control chars
redact("/a?token=abc123&page=2")      # -> '/a?token=REDACTED&page=2'
strip_query("/search?q=python")       # -> '/search'
```

`redact()` uses a **named backreference** so the key survives while the value is
replaced:

```python
SENSITIVE_PARAM_PATTERN.sub(r"\g<key>=REDACTED", text)
```

`clean_line()` runs before every match. It is deliberately conservative — it must
never change the *structure* of a valid line, which the suite asserts directly
(`clean_line(GOOD_LINE) == GOOD_LINE`). Its payoff is rescuing lines that a
proxy double-spaced, which would otherwise be dropped as malformed.

`strip_query()` runs on every parsed URL, so `/search?q=a` and `/search?q=b`
aggregate under one `/search` key in the report instead of splintering the
top-paths list.

---

## 2. Functional pipeline

Every stage takes the entry stream as its **first positional argument** and
returns a lazy iterator. That one convention is what makes the whole thing
composable — bind the remaining arguments by keyword with `functools.partial`
and what's left is a one-argument stage:

```python
only_404 = partial(filter_by_status, status=404)   # Iterable -> Iterator
```

### The data flow

```
                    ┌─────────────────────────────────────────┐
  access.log  ──►   │  read_lines()          generator        │  one line in memory
                    │      │                                  │
  access.2.log ──►  │      ▼   itertools.chain (read_many)    │
                    │  ┌────────┐                             │
                    │  │  str   │  raw line                   │
                    │  └───┬────┘                             │
                    │      ▼   clean_line()  ·  re.sub        │
                    │      ▼   parse_line()  ·  regex + named groups
                    │  ┌──────────┐                           │
                    │  │ LogEntry │  {ip, ts, method, path,   │  one entry in memory
                    │  └────┬─────┘   status, size, ...}      │
                    └───────┼─────────────────────────────────┘
                            │
        ╔═══════════════════▼═══════════════════╗
        ║           pipe(entries, *stages)      ║   lazy, nothing computed yet
        ╠═══════════════════════════════════════╣
        ║  filter()      filter_errors          ║   drop 2xx/3xx
        ║                only_404, only_api     ║   ← functools.partial
        ║  takewhile()   in_time_range          ║   stop early at the bound
        ║  map()         project("ip", "path")  ║   reshape
        ╚═══════════════════╤═══════════════════╝
                            │
                            ▼   reduce()          ← terminal: pulls the stream
                   ┌──────────────────┐
                   │  build_report()  │  counters only — memory ∝ distinct keys
                   └──────────────────┘
```

Nothing above the `reduce()` line does any work. Building the pipeline just
wraps iterators around iterators; the file isn't touched until a terminal
operation pulls on it, and then entries flow through **one at a time**.

### In code

```python
from functools import partial

from analytics import build_report
from parser import parse_lines
from pipeline import compose, filter_by_prefix, filter_by_status, filter_errors, pipe, project
from reader import read_many

entries = parse_lines(read_many(["access.log", "access.2.log"]))

# Which API paths 500 the most?
report = build_report(
    pipe(entries,
         partial(filter_by_prefix, prefix="/api"),
         partial(filter_by_status, status=500))
)

# Reusable composed stage
error_paths = compose(filter_errors, project("path"))
```

| Operation | Used for | Where |
| --- | --- | --- |
| `map()` | line → `LogEntry`, entry → tuple projection | `parse_lines`, `select_fields`, `add_field` |
| `filter()` | status / method / path selection | `filter_by_status`, `filter_errors`, … |
| `reduce()` | byte totals, counts, the whole report | `total_bytes`, `count`, `build_report` |
| `partial()` | pre-bound filters as one-arg stages | `only_404`, `only_500`, `only_api` |
| `chain()` | rotated log files as one stream | `read_many` |
| `takewhile()` / `dropwhile()` | time-range windows | `take_until`, `in_time_range` |
| `groupby()` | per-status, per-hour grouping | `count_by_status`, `count_by_hour` |
| `islice()` | top-N, batching, pagination | `top_urls`, `batched`, `paginate` |
| `lru_cache()` | repeated timestamp strings | `parse_timestamp` |

### Why `takewhile` and not `filter`

Access logs are chronologically ordered, so once you're past the end of your
window every remaining line is also past it. `takewhile` **stops pulling** at
that point; `filter` would keep testing every line to the end of the file. On a
10 GB log where the window is the first hour, that's the difference between
reading a few megabytes and reading all 10 GB. The suite pins this behaviour
with a source that raises if it's read too far.

### Why `groupby` twice, differently

`itertools.groupby` only groups **consecutive** equal keys, which leads to two
honestly different implementations:

* `count_by_hour` — the stream is already in time order, so hours arrive as
  contiguous runs. Streams cleanly, no buffering.
* `count_by_status` — status codes are scattered throughout the file, so the
  input must be sorted first, which means materializing it. That's the real cost
  of `groupby` on an unordered field, and it's why `build_report` doesn't use it.

### Why `build_report` is a single `reduce`

A generator can only be walked once. Calling `count_by_status`, then
`count_by_ip`, then `top_urls` on the same stream would leave every call after
the first with an empty iterator. So `build_report` folds all the counters
simultaneously in one pass:

```python
acc = reduce(_accumulate, entries, _empty_accumulator())
```

Peak memory then scales with the number of *distinct* keys (a few hundred IPs,
a couple dozen paths), not with the number of lines.

---

## 3. Generators: memory efficiency

`benchmarks/generator_vs_list.py` computes the identical report two ways and
asserts the results match before reporting.

```bash
python benchmarks/generator_vs_list.py --lines 200000
```

**200,000 lines / 34.2 MB, Python 3.14, macOS (timings vary run to run; the
memory ratio is stable):**

| Approach | Peak memory | Wall time | Report requests |
| --- | --- | --- | --- |
| List-based | 264.7 MB | 2.886 s | 199,255 |
| Generator-based | **221.5 KB** | **1.996 s** | 199,255 |

**≈1,224× less memory and ~1.5× faster.**

Memory and time are measured in separate runs on purpose: `tracemalloc` adds
per-allocation bookkeeping, and the list version allocates hundreds of times
more objects, so timing under the profiler would overstate its disadvantage
(it reads as 5× slower rather than 1.5×).

The list version peaks at ~7.7× the file size because it holds three copies at
once — `readlines()`, the stripped list, and the parsed entries:

```python
lines    = fh.readlines()                                   # whole file
stripped = [ln.strip() for ln in lines if ln.strip()]       # + a second copy
entries  = [e for e in map(parse_line, stripped) if e]      # + dicts for all of it
```

The generator version holds one line and one entry:

```python
build_report(parse_lines(read_lines(path)))
```

Its 234 KB is almost entirely the report's counters — so that number barely
moves as the file grows, while the list version's tracks the file linearly.
Speed follows for free: no multi-hundred-megabyte allocation churn, and far less
GC pressure.

Two tests in `tests/test_reader.py` guard the claim: peak memory under
`tracemalloc` must stay below a tenth of the list approach (the real margin is
~1000×), and `sys.getsizeof(read_lines(...))` must be identical for a 1-line and
a 20,000-line file — a generator object's size doesn't depend on what it will
eventually yield.

### Laziness demo

```python
>>> stream = read_lines("does-not-exist.log")   # no error — body hasn't run
>>> next(stream)
FileNotFoundError

>>> from itertools import repeat, islice
>>> list(islice(parse_lines(repeat(line)), 3))  # terminates on an infinite source
[{...}, {...}, {...}]
```

### Batching and pagination

```python
>>> list(batched(range(5), 2))                       # generator-based
[(0, 1), (2, 3), (4,)]
>>> list(LogBatcher(["a", "b", "c"], size=2))        # explicit __iter__/__next__
[('a', 'b'), ('c',)]
>>> paginate(itertools.count(), page=1, per_page=3)  # islice on an infinite stream
[3, 4, 5]
```

---

## 4. Decorators

```python
@timer          # measures total, including cache hits
@log_call       # traces args in / result out at DEBUG
@cache          # functools.lru_cache(maxsize=None)
def analyze(path): ...
```

| Decorator | Implementation notes |
| --- | --- |
| `@timer` | `time.perf_counter` (monotonic — `time.time` can jump backwards when the clock is adjusted). Times in a `finally`, so a raising call is still measured. Stashes `wrapper.last_duration` so tests assert on a value instead of parsing log output. |
| `@log_call` | Logs at DEBUG, so it costs nothing in a normal run. Truncates every `repr` to 60 chars — untruncated dicts would swamp the output at log-processing volume. Logs the exception type on failure, then re-raises. |
| `@cache` | Thin alias over `functools.lru_cache(maxsize=None)`, keeping `cache_info()` / `cache_clear()`. Only valid for hashable args and no side effects: `parse_timestamp` qualifies, `read_lines` does not. |

All three use `functools.wraps`, so `__name__`, `__doc__`, and `__wrapped__`
survive the stack.

### Stacking order is a real decision

Decorators apply bottom-up, and where `@cache` sits changes the behaviour:

```python
@timer                    @cache
@log_call                 @log_call
@cache                    def f(x): ...
def f(x): ...

# cache innermost:        # cache outermost:
# every call is traced    # a cache hit skips tracing entirely
# timer sees the fast     # nothing inside runs at all on a hit
#   path on a hit
```

Both orders are tested. The first is what you want when measuring the caching
win; the second when the cache should short-circuit everything.

### Caching in practice

`parse_timestamp` is decorated with `@cache`. A busy server emits thousands of
hits per second, so the same timestamp string recurs constantly and `strptime`
is comparatively expensive:

On the 1,200-line sample log, where a page view and its assets share a second:

```python
>>> build_report(parse_lines(read_lines("data/access.log")))
>>> parse_timestamp.cache_info()
CacheInfo(hits=439, misses=757, maxsize=None, currsize=757)
```

A 37% hit rate. On a busier server — more concurrent requests per second — it
climbs; on a log with one unique timestamp per line it would be 0%, and the
decorator would be pure overhead. Caching is worth measuring, not assuming.

---

## 5. Testing

```bash
pip install pytest pytest-cov
pytest                            # 300 tests
pytest --cov                      # coverage, currently 99%
pytest --cov --cov-report=html    # browsable report in htmlcov/
```

`pyproject.toml` sets `--doctest-modules`, so the examples in every docstring
run as tests too — documentation that drifts from behaviour fails the build.

| File | Covers |
| --- | --- |
| `test_patterns.py` | Every named group, optional/common format, `-` sizes, malformed rejection, IPv4/email/URL validation edge cases, `re.sub` cleaning and redaction |
| `test_reader.py` | Generator identity and laziness, blank-line skipping, chaining, batching, pagination, **`tracemalloc` memory assertions** |
| `test_parser.py` | Field coercion, strict-mode IP rejection, timestamp parsing and `lru_cache` hit/miss counts, laziness over an infinite source |
| `test_pipeline.py` | Filters, `partial` specializations, projections, reductions, `takewhile` early-exit (with a `filter` contrast case), `pipe`/`compose` |
| `test_analytics.py` | `groupby` sorted vs. streaming, top-N, single-pass report, empty-input division-by-zero |
| `test_decorators.py` | Return values, metadata preservation, exception paths, cache hit/miss, chaining in both orders |
| `test_cli.py` | Every flag, multi-file chaining, JSON validity, file output, exit codes |

### Sample data

`data/access.log` (1,200 lines) and `data/access-secondary.log` (300 lines) are
generated deterministically from a fixed seed:

```bash
python scripts/generate_sample_log.py --lines 1200 -o data/access.log
python scripts/generate_sample_log.py --lines 300 --seed 99 --day-offset 1 \
    -o data/access-secondary.log
```

Timestamps increase monotonically (as a real server's do — the `takewhile` and
`groupby` paths depend on it), the second file starts a day after the first so
chaining them stays ordered, status codes correlate with paths (`/wp-admin.php`
always 404s, `/api/*` sometimes 500s), and roughly every 220th line is
deliberately malformed so the parser's drop-and-continue behaviour has something
to exercise.
"""Function-enhancement decorators: timing, caching, and call tracing.

Every decorator uses `functools.wraps`, so identity (`__name__`, `__doc__`,
`__wrapped__`) survives and the decorators can be stacked freely:

    @timer
    @log_call
    @cache
    def analyze(path): ...

Stacking order is bottom-up — `cache` wraps `analyze`, `log_call` wraps that,
and `timer` wraps the result. So `timer` reports the *total* including a cache
hit, which is exactly what you want when measuring the caching win.
"""

from __future__ import annotations

import functools
import logging
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)


def timer(func: Callable) -> Callable:
    """Measure the wall-clock execution time of `func` and log it.

    Uses `time.perf_counter` (monotonic, highest available resolution) rather
    than `time.time`, which can jump backwards when the clock is adjusted. The
    most recent duration is also stashed on `wrapper.last_duration` so tests
    and benchmarks can assert on it without parsing log output.

    >>> @timer
    ... def slow(): return sum(range(1000))
    >>> slow()
    499500
    >>> slow.last_duration >= 0
    True
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        start = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            elapsed = time.perf_counter() - start
            wrapper.last_duration = elapsed
            logger.info("%s took %.6fs", func.__qualname__, elapsed)

    wrapper.last_duration = 0.0
    return wrapper


def log_call(func: Callable) -> Callable:
    """Trace calls to `func` — arguments in, result or exception out.

    Logs at DEBUG so it costs nothing in normal runs; enable with
    `logging.basicConfig(level=logging.DEBUG)`.

    Note the deliberate `repr` truncation: log entries stream by in the
    thousands and an untruncated generator or dict would swamp the output.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        signature = ", ".join(
            [_short(a) for a in args] + [f"{k}={_short(v)}" for k, v in kwargs.items()]
        )
        logger.debug("-> %s(%s)", func.__qualname__, signature)
        try:
            result = func(*args, **kwargs)
        except Exception as exc:
            logger.debug("!! %s raised %s: %s", func.__qualname__, type(exc).__name__, exc)
            raise
        logger.debug("<- %s = %s", func.__qualname__, _short(result))
        return result

    return wrapper


def cache(func: Callable) -> Callable:
    """Memoize `func` using `functools.lru_cache` with an unbounded cache.

    A thin alias that keeps call sites reading as plain `@cache` while exposing
    the usual `cache_info()` / `cache_clear()` helpers from `lru_cache`.

    Only suitable for functions with hashable arguments and no side effects —
    `parse_timestamp` qualifies, `read_lines` does not.
    """
    return functools.lru_cache(maxsize=None)(func)


def _short(value: Any, limit: int = 60) -> str:
    """Render `value` for a log line, truncating anything long."""
    text = repr(value)
    return text if len(text) <= limit else f"{text[:limit]}…"
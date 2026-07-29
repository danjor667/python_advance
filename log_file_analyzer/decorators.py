"""Function-enhancement decorators: timing, caching, and call tracing.

Designed to be chained, e.g.:

    @timer
    @log_call
    def analyze(...): ...
"""

from __future__ import annotations

import functools
from typing import Any, Callable


def timer(func: Callable) -> Callable:
    """Measure and report the wall-clock execution time of `func`.

    TODO: wrap with functools.wraps; time with time.perf_counter; print/log the
    elapsed duration; return the original result.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    return wrapper


def log_call(func: Callable) -> Callable:
    """Trace calls to `func` (name + args) for debugging.

    TODO: log the call before invoking and the return after.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    return wrapper


def cache(func: Callable) -> Callable:
    """Memoize `func` using functools.lru_cache.

    TODO: this is a thin alias over functools.lru_cache(maxsize=None).
    """
    return functools.lru_cache(maxsize=None)(func)
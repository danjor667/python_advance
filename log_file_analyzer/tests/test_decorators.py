"""Decorator tests: timing, tracing, caching, metadata preservation, and chaining."""

from __future__ import annotations

import logging
import time

import pytest

from decorators import cache, log_call, timer


class TestTimer:
    def test_returns_the_wrapped_result(self):
        @timer
        def add(a, b):
            return a + b

        assert add(2, 3) == 5

    def test_records_the_duration(self):
        @timer
        def work():
            time.sleep(0.01)

        work()
        assert work.last_duration >= 0.01

    def test_duration_reflects_the_most_recent_call(self):
        @timer
        def maybe_sleep(seconds):
            time.sleep(seconds)

        maybe_sleep(0.02)
        slow = maybe_sleep.last_duration
        maybe_sleep(0)
        assert maybe_sleep.last_duration < slow

    def test_logs_at_info(self, caplog):
        @timer
        def named_function():
            return 1

        with caplog.at_level(logging.INFO, logger="decorators"):
            named_function()
        assert "named_function took" in caplog.text

    def test_times_even_when_the_call_raises(self):
        @timer
        def boom():
            raise ValueError("nope")

        with pytest.raises(ValueError):
            boom()
        assert boom.last_duration > 0

    def test_preserves_function_metadata(self):
        @timer
        def documented(x):
            """Docstring survives."""
            return x

        assert documented.__name__ == "documented"
        assert documented.__doc__ == "Docstring survives."

    def test_passes_through_kwargs(self):
        @timer
        def greet(name, greeting="hi"):
            return f"{greeting} {name}"

        assert greet("ada", greeting="hello") == "hello ada"


class TestLogCall:
    def test_returns_the_wrapped_result(self):
        @log_call
        def double(x):
            return x * 2

        assert double(21) == 42

    def test_logs_arguments_and_result_at_debug(self, caplog):
        @log_call
        def add(a, b):
            return a + b

        with caplog.at_level(logging.DEBUG, logger="decorators"):
            add(1, b=2)
        # Traces use __qualname__, which for a nested function includes the
        # enclosing class and "<locals>".
        assert f"-> {add.__qualname__}(1, b=2)" in caplog.text
        assert f"<- {add.__qualname__} = 3" in caplog.text

    def test_logs_and_reraises_exceptions(self, caplog):
        @log_call
        def boom():
            raise KeyError("missing")

        with caplog.at_level(logging.DEBUG, logger="decorators"):
            with pytest.raises(KeyError):
                boom()
        assert "raised KeyError" in caplog.text

    def test_truncates_long_arguments(self, caplog):
        @log_call
        def take(value):
            return None

        with caplog.at_level(logging.DEBUG, logger="decorators"):
            take("x" * 500)
        assert "…" in caplog.text
        assert len(caplog.text) < 400

    def test_silent_above_debug_level(self, caplog):
        @log_call
        def quiet():
            return 1

        with caplog.at_level(logging.INFO, logger="decorators"):
            quiet()
        assert caplog.text == ""

    def test_preserves_function_metadata(self):
        @log_call
        def documented():
            """Kept."""

        assert documented.__name__ == "documented"
        assert documented.__doc__ == "Kept."


class TestCache:
    def test_returns_the_wrapped_result(self):
        @cache
        def square(x):
            return x * x

        assert square(4) == 16

    def test_computes_once_per_distinct_argument(self):
        calls = []

        @cache
        def slow(x):
            calls.append(x)
            return x * 2

        slow(1)
        slow(1)
        slow(2)
        assert calls == [1, 2]

    def test_exposes_cache_info(self):
        @cache
        def identity(x):
            return x

        identity(1)
        identity(1)
        assert identity.cache_info().hits == 1
        assert identity.cache_info().misses == 1

    def test_cache_clear_resets_state(self):
        @cache
        def identity(x):
            return x

        identity(1)
        identity.cache_clear()
        assert identity.cache_info().hits == 0
        assert identity.cache_info().currsize == 0

    def test_is_unbounded(self):
        @cache
        def identity(x):
            return x

        assert identity.cache_info().maxsize is None

    def test_rejects_unhashable_arguments(self):
        @cache
        def identity(x):
            return x

        with pytest.raises(TypeError):
            identity([1, 2, 3])

    def test_measurable_speedup(self):
        @cache
        def slow(x):
            time.sleep(0.02)
            return x

        start = time.perf_counter()
        slow(1)
        cold = time.perf_counter() - start

        start = time.perf_counter()
        slow(1)
        warm = time.perf_counter() - start

        assert warm < cold / 2


class TestChaining:
    def test_timer_over_log_call_over_cache(self, caplog):
        calls = []

        @timer
        @log_call
        @cache
        def expensive(x):
            calls.append(x)
            return x * 3

        with caplog.at_level(logging.DEBUG, logger="decorators"):
            assert expensive(5) == 15
            assert expensive(5) == 15

        assert calls == [5], "cache should have absorbed the second call"
        assert caplog.text.count("expensive(5)") == 2, "tracing still sees both calls"
        assert expensive.last_duration >= 0

    def test_metadata_survives_the_whole_stack(self):
        @timer
        @log_call
        def stacked(x):
            """Still here."""
            return x

        assert stacked.__name__ == "stacked"
        assert stacked.__doc__ == "Still here."

    def test_order_matters_cache_outermost_skips_tracing(self, caplog):
        """With @cache outermost, a hit short-circuits the inner decorators."""
        @cache
        @log_call
        def expensive(x):
            return x * 3

        with caplog.at_level(logging.DEBUG, logger="decorators"):
            expensive(5)
            expensive(5)

        assert caplog.text.count("expensive(5)") == 1


def test_decorators_apply_to_real_analyzer_functions(sample_entries):
    from analytics import build_report

    timed_report = timer(build_report)
    report = timed_report(sample_entries)
    assert report["summary"]["total_requests"] == 6
    assert timed_report.last_duration > 0
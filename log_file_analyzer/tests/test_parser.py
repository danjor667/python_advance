"""Parsing tests: line -> LogEntry conversion, timestamps, and stream behaviour."""

from __future__ import annotations

import inspect
import itertools
from datetime import datetime, timedelta, timezone

import pytest

from parser import (
    parse_file_stats,
    parse_line,
    parse_lines,
    parse_timestamp,
)
from conftest import COMMON_LINE, GOOD_LINE, MALFORMED_LINES


class TestParseLine:
    def test_returns_a_fully_typed_entry(self):
        assert parse_line(GOOD_LINE) == {
            "ip": "192.0.2.10",
            "user": "frank",
            "timestamp": "14/Mar/2026:09:15:32 -0700",
            "method": "GET",
            "url": "/blog/python-generators?page=2",
            "path": "/blog/python-generators",
            "protocol": "HTTP/1.1",
            "status": 200,
            "size": 4821,
            "referer": "https://example.com/",
            "agent": "Mozilla/5.0 (Macintosh) Chrome/124.0",
        }

    def test_status_and_size_are_ints(self):
        entry = parse_line(GOOD_LINE)
        assert isinstance(entry["status"], int)
        assert isinstance(entry["size"], int)

    def test_dash_size_becomes_zero(self):
        line = '192.0.2.1 - - [14/Mar/2026:09:00:00 -0700] "GET /a.css HTTP/1.1" 304 -'
        assert parse_line(line)["size"] == 0

    def test_missing_referer_and_agent_default_to_dash(self):
        entry = parse_line(COMMON_LINE)
        assert entry["referer"] == "-"
        assert entry["agent"] == "-"

    def test_path_strips_the_query_string(self):
        assert parse_line(GOOD_LINE)["path"] == "/blog/python-generators"

    def test_cleans_before_matching(self):
        """A line with doubled spaces still parses, thanks to clean_line."""
        assert parse_line(GOOD_LINE.replace("] ", "]   ")) is not None

    @pytest.mark.parametrize("line", MALFORMED_LINES)
    def test_returns_none_for_malformed_lines(self, line):
        assert parse_line(line) is None

    def test_strict_mode_rejects_a_non_ipv4_client(self):
        line = '999.1.1.1 - - [14/Mar/2026:09:00:00 -0700] "GET / HTTP/1.1" 200 1'
        assert parse_line(line) is not None
        assert parse_line(line, strict=True) is None

    def test_strict_mode_keeps_a_valid_client(self):
        assert parse_line(GOOD_LINE, strict=True) is not None


class TestParseTimestamp:
    def test_parses_a_combined_log_timestamp(self):
        moment = parse_timestamp("14/Mar/2026:09:15:32 -0700")
        assert moment == datetime(
            2026, 3, 14, 9, 15, 32, tzinfo=timezone(timedelta(hours=-7))
        )

    def test_result_is_timezone_aware(self):
        assert parse_timestamp("14/Mar/2026:09:15:32 -0700").tzinfo is not None

    @pytest.mark.parametrize(
        "value", ["garbled timestamp", "2026-03-14 09:15:32", "", "14/Foo/2026:09:15:32 -0700"]
    )
    def test_returns_none_for_unparseable_values(self, value):
        assert parse_timestamp(value) is None

    def test_is_memoized(self):
        parse_timestamp.cache_clear()
        stamp = "14/Mar/2026:09:15:32 -0700"
        parse_timestamp(stamp)
        parse_timestamp(stamp)
        parse_timestamp(stamp)
        info = parse_timestamp.cache_info()
        assert info.misses == 1
        assert info.hits == 2

    def test_exposes_lru_cache_helpers(self):
        assert hasattr(parse_timestamp, "cache_info")
        assert hasattr(parse_timestamp, "cache_clear")


class TestParseLines:
    def test_is_a_generator_function(self):
        assert inspect.isgeneratorfunction(parse_lines)

    def test_parses_every_valid_line(self, sample_lines):
        assert len(list(parse_lines(sample_lines))) == len(sample_lines)

    def test_silently_drops_unparseable_lines(self, sample_lines):
        mixed = list(itertools.chain(sample_lines, MALFORMED_LINES))
        assert len(list(parse_lines(mixed))) == len(sample_lines)

    def test_preserves_input_order(self, sample_lines):
        entries = list(parse_lines(sample_lines))
        assert [e["status"] for e in entries] == [200, 200, 404, 500, 404, 200]

    def test_is_lazy_over_an_infinite_source(self):
        """Terminates only because parse_lines never materializes its input."""
        endless = itertools.repeat(GOOD_LINE)
        first_three = list(itertools.islice(parse_lines(endless), 3))
        assert len(first_three) == 3

    def test_strict_flag_propagates(self):
        lines = [GOOD_LINE, '999.1.1.1 - - [14/Mar/2026:09:00:00 -0700] "GET / HTTP/1.1" 200 1']
        assert len(list(parse_lines(lines))) == 2
        assert len(list(parse_lines(lines, strict=True))) == 1

    def test_end_to_end_from_a_file(self, log_file, sample_lines):
        from reader import read_lines

        entries = list(parse_lines(read_lines(log_file)))
        assert len(entries) == len(sample_lines)
        assert entries[0]["path"] == "/"


class TestParseFileStats:
    def test_counts_malformed_lines(self, sample_lines):
        entries, malformed = parse_file_stats(sample_lines + ["junk", "also junk"])
        assert len(entries) == len(sample_lines)
        assert malformed == 2

    def test_no_malformed_lines_in_a_clean_stream(self, sample_lines):
        _, malformed = parse_file_stats(sample_lines)
        assert malformed == 0


def test_parses_the_committed_sample_log(real_log):
    from reader import read_lines

    entries, malformed = parse_file_stats(read_lines(real_log))
    assert len(entries) > 1000
    assert malformed > 0, "the sample log should contain some deliberately bad lines"
    assert all(entry["status"] >= 100 for entry in entries)
"""Analytics tests: itertools grouping, top-N slicing, and the single-pass report."""

from __future__ import annotations

import itertools

import pytest

from analytics import (
    build_report,
    count_by_hour,
    count_by_ip,
    count_by_status,
    count_by_status_class,
    top_ips,
    top_urls,
)
from parser import parse_lines
from reader import read_lines


class TestCountByStatus:
    def test_counts_each_status(self, sample_entries):
        assert count_by_status(sample_entries) == {200: 3, 404: 2, 500: 1}

    def test_result_is_ordered_by_status_code(self, sample_entries):
        assert list(count_by_status(sample_entries)) == [200, 404, 500]

    def test_empty_input(self):
        assert count_by_status([]) == {}

    def test_groupby_needs_sorting_first(self, sample_entries):
        """Shuffling the input must not change the totals — the sort handles it."""
        shuffled = list(reversed(sample_entries))
        assert count_by_status(shuffled) == count_by_status(sample_entries)

    def test_accepts_a_generator(self, sample_lines):
        assert count_by_status(parse_lines(sample_lines)) == {200: 3, 404: 2, 500: 1}


class TestCountByStatusClass:
    def test_buckets_into_families(self, sample_entries):
        assert count_by_status_class(sample_entries) == {
            "success": 3,
            "client_error": 2,
            "server_error": 1,
        }

    @pytest.mark.parametrize(
        ("status", "label"),
        [(200, "success"), (301, "redirect"), (404, "client_error"), (503, "server_error")],
    )
    def test_each_family(self, status, label):
        assert count_by_status_class([{"status": status}]) == {label: 1}

    def test_unknown_family_falls_back_to_other(self):
        assert count_by_status_class([{"status": 100}]) == {"other": 1}


class TestCountByIp:
    def test_counts_requests_per_client(self, sample_entries):
        assert count_by_ip(sample_entries) == {
            "192.0.2.10": 2,
            "203.0.113.7": 2,
            "198.51.100.3": 2,
        }

    def test_empty_input(self):
        assert count_by_ip([]) == {}

    def test_single_client(self):
        entries = [{"ip": "1.1.1.1"}] * 5
        assert count_by_ip(entries) == {"1.1.1.1": 5}


class TestCountByHour:
    def test_groups_contiguous_hours(self, sample_entries):
        assert count_by_hour(sample_entries) == {
            "2026-03-14 09": 3,
            "2026-03-14 10": 2,
            "2026-03-14 11": 1,
        }

    def test_unparseable_timestamps_bucket_as_unknown(self):
        assert count_by_hour([{"timestamp": "garbled"}]) == {"unknown": 1}

    def test_out_of_order_hours_still_total_correctly(self, sample_entries):
        """groupby sees two separate runs for hour 09; the `+=` merges them."""
        reordered = [sample_entries[0], sample_entries[3], sample_entries[1]]
        assert count_by_hour(reordered) == {"2026-03-14 09": 2, "2026-03-14 10": 1}

    def test_streams_without_sorting(self, sample_entries):
        """No sort means it works on a one-shot generator."""
        assert count_by_hour(iter(sample_entries))["2026-03-14 09"] == 3


class TestTopN:
    def test_top_urls_ranks_by_count(self, sample_entries):
        # Counter.most_common breaks ties by first-seen order, so "/" leads.
        assert top_urls(sample_entries, n=2) == [("/", 2), ("/missing", 2)]

    def test_top_urls_respects_n(self, sample_entries):
        assert len(top_urls(sample_entries, n=1)) == 1

    def test_top_urls_n_larger_than_available(self, sample_entries):
        assert len(top_urls(sample_entries, n=99)) == 4

    def test_top_urls_aggregates_across_query_strings(self, sample_entries):
        """"/" and "/?q=x" share a path, so they count as one entry."""
        assert dict(top_urls(sample_entries))["/"] == 2

    def test_top_ips(self, sample_entries):
        assert len(top_ips(sample_entries, n=2)) == 2
        assert all(count == 2 for _, count in top_ips(sample_entries))

    def test_empty_input(self):
        assert top_urls([]) == []


class TestBuildReport:
    def test_summary_totals(self, sample_entries):
        summary = build_report(sample_entries)["summary"]
        assert summary["total_requests"] == 6
        assert summary["unique_ips"] == 3
        assert summary["unique_paths"] == 4
        assert summary["total_bytes"] == 5250
        assert summary["average_bytes"] == 875.0

    def test_error_rate(self, sample_entries):
        summary = build_report(sample_entries)["summary"]
        assert summary["error_count"] == 3
        assert summary["error_rate"] == 0.5

    def test_first_and_last_seen(self, sample_entries):
        summary = build_report(sample_entries)["summary"]
        assert summary["first_seen"] == "14/Mar/2026:09:00:01 -0700"
        assert summary["last_seen"] == "14/Mar/2026:11:00:00 -0700"

    def test_sections_match_the_standalone_helpers(self, sample_entries):
        report = build_report(sample_entries)
        assert report["by_status"] == count_by_status(sample_entries)
        assert report["by_hour"] == count_by_hour(sample_entries)
        assert report["top_paths"] == top_urls(sample_entries)

    def test_top_n_is_honoured(self, sample_entries):
        report = build_report(sample_entries, top_n=1)
        assert len(report["top_paths"]) == 1
        assert len(report["top_ips"]) == 1

    def test_top_error_paths_excludes_successes(self, sample_entries):
        assert dict(build_report(sample_entries)["top_error_paths"]) == {
            "/missing": 2,
            "/api/v1/orders": 1,
        }

    def test_empty_stream_does_not_divide_by_zero(self):
        summary = build_report([])["summary"]
        assert summary["total_requests"] == 0
        assert summary["average_bytes"] == 0
        assert summary["error_rate"] == 0.0
        assert summary["first_seen"] is None

    def test_single_pass_over_a_generator(self, sample_lines):
        """The whole reason for the reduce-based accumulator.

        A generator can only be walked once; if `build_report` made one pass
        per section, every section after the first would come back empty.
        """
        report = build_report(parse_lines(iter(sample_lines)))
        assert report["summary"]["total_requests"] == 6
        assert report["by_status"] == {200: 3, 404: 2, 500: 1}
        assert report["top_paths"][0][1] == 2

    def test_does_not_consume_more_than_it_needs(self):
        """Report building pulls each entry exactly once."""
        pulls = 0

        def counting_source():
            nonlocal pulls
            for entry in [{"ip": "1.1.1.1", "path": "/", "method": "GET",
                           "status": 200, "size": 10, "timestamp": "garbled"}] * 5:
                pulls += 1
                yield entry

        build_report(counting_source())
        assert pulls == 5


def test_report_on_the_committed_sample_log(real_log):
    report = build_report(parse_lines(read_lines(real_log)))
    summary = report["summary"]

    assert summary["total_requests"] > 1000
    assert 0 < summary["error_rate"] < 0.5
    assert summary["unique_ips"] > 10
    assert set(report["by_status_class"]) <= {
        "success", "redirect", "client_error", "server_error", "other"
    }
    # The generated log is chronological, so hourly buckets come out sorted.
    hours = [h for h in report["by_hour"] if h != "unknown"]
    assert hours == sorted(hours)
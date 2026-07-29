"""Functional pipeline tests: map, filter, reduce, partial, takewhile, composition."""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone
from functools import partial

import pytest

from parser import parse_lines
from pipeline import (
    add_field,
    compose,
    count,
    drop_before,
    filter_by_method,
    filter_by_prefix,
    filter_by_status,
    filter_errors,
    in_time_range,
    max_response,
    only_404,
    only_500,
    only_api,
    only_get,
    only_ok,
    pipe,
    project,
    select_fields,
    take_until,
    total_bytes,
)

TZ = timezone(timedelta(hours=-7))


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 3, 14, hour, minute, tzinfo=TZ)


class TestFilters:
    def test_filter_by_status(self, sample_entries):
        assert count(filter_by_status(sample_entries, 404)) == 2

    def test_filter_by_status_no_matches(self, sample_entries):
        assert list(filter_by_status(sample_entries, 418)) == []

    def test_filter_errors_keeps_4xx_and_5xx(self, sample_entries):
        statuses = [e["status"] for e in filter_errors(sample_entries)]
        assert statuses == [404, 500, 404]

    def test_filter_by_method(self, sample_entries):
        assert count(filter_by_method(sample_entries, "POST")) == 1

    def test_filter_by_method_is_case_insensitive(self, sample_entries):
        assert count(filter_by_method(sample_entries, "post")) == 1

    def test_filter_by_prefix(self, sample_entries):
        paths = [e["path"] for e in filter_by_prefix(sample_entries, "/api")]
        assert paths == ["/api/v1/orders"]

    def test_filters_return_lazy_iterators(self, sample_entries):
        result = filter_errors(sample_entries)
        assert not isinstance(result, list)
        assert next(result)["status"] == 404


class TestPartialSpecializations:
    def test_only_404_is_a_bound_filter(self, sample_entries):
        assert count(only_404(sample_entries)) == 2

    def test_only_500(self, sample_entries):
        assert count(only_500(sample_entries)) == 1

    def test_only_ok(self, sample_entries):
        assert count(only_ok(sample_entries)) == 3

    def test_only_get(self, sample_entries):
        assert count(only_get(sample_entries)) == 5

    def test_only_api(self, sample_entries):
        assert count(only_api(sample_entries)) == 1

    def test_partials_take_exactly_one_argument(self, sample_entries):
        """The point of the (entries, **kwargs) shape: partials become stages."""
        custom = partial(filter_by_status, status=200)
        assert count(custom(sample_entries)) == 3

    def test_partial_matches_the_explicit_call(self, sample_entries):
        assert list(only_404(sample_entries)) == list(
            filter_by_status(sample_entries, 404)
        )


class TestMapOperations:
    def test_select_fields_projects_tuples(self, sample_entries):
        rows = list(select_fields(sample_entries, "ip", "status"))
        assert rows[0] == ("192.0.2.10", 200)
        assert len(rows[0]) == 2

    def test_select_fields_with_a_single_field(self, sample_entries):
        assert list(select_fields(sample_entries, "status"))[2] == (404,)

    def test_select_unknown_field_yields_none(self, sample_entries):
        assert list(select_fields(sample_entries, "nope"))[0] == (None,)

    def test_project_builds_a_one_argument_stage(self, sample_entries):
        stage = project("path")
        assert list(stage(sample_entries))[0] == ("/",)

    def test_add_field_does_not_mutate_the_source(self, sample_entries):
        enriched = list(add_field(sample_entries, "kb", lambda e: e["size"] / 1024))
        assert enriched[0]["kb"] == pytest.approx(1000 / 1024)
        assert "kb" not in sample_entries[0]


class TestReduceAggregations:
    def test_total_bytes(self, sample_entries):
        assert total_bytes(sample_entries) == 1000 + 2000 + 300 + 150 + 300 + 1500

    def test_total_bytes_of_empty_stream(self):
        assert total_bytes([]) == 0

    def test_count(self, sample_entries):
        assert count(sample_entries) == 6

    def test_count_consumes_a_generator(self, sample_lines):
        assert count(parse_lines(sample_lines)) == 6

    def test_max_response(self, sample_entries):
        assert max_response(sample_entries)["size"] == 2000

    def test_max_response_of_empty_stream_is_none(self):
        assert max_response([]) is None


class TestTimeRangeFiltering:
    def test_take_until_stops_at_the_bound(self, sample_entries):
        assert count(take_until(sample_entries, at(10))) == 3

    def test_drop_before_skips_the_head(self, sample_entries):
        assert count(drop_before(sample_entries, at(10))) == 3

    def test_in_time_range_is_half_open(self, sample_entries):
        window = list(in_time_range(sample_entries, at(9, 30), at(10, 15)))
        assert [e["status"] for e in window] == [404, 500]

    def test_empty_window(self, sample_entries):
        assert list(in_time_range(sample_entries, at(20), at(21))) == []

    def test_takewhile_stops_reading_early(self, sample_entries):
        """The reason to use takewhile over filter: it abandons the rest.

        The source yields everything up to and including the first entry past
        the cutoff, then explodes. `takewhile` consumes that boundary entry to
        evaluate its predicate, stops, and never pulls the item that raises —
        whereas `filter` would walk the whole stream and blow up.
        """

        def exploding_source():
            yield from sample_entries[:4]     # last one is 10:00:00, past the cutoff
            raise AssertionError("takewhile should have stopped before here")

        assert count(take_until(exploding_source(), at(10))) == 3

    def test_filter_would_have_to_read_everything(self, sample_entries):
        """Contrast case: the equivalent `filter` does consume the whole stream."""

        def exploding_source():
            yield from sample_entries[:4]
            raise AssertionError("filter reached the end, as expected")

        with pytest.raises(AssertionError, match="as expected"):
            count(filter(lambda e: True, exploding_source()))

    def test_unparseable_timestamp_sorts_before_everything(self):
        entries = [{"timestamp": "garbage", "status": 200}]
        assert count(drop_before(entries, at(0))) == 0


class TestComposition:
    def test_pipe_threads_stages_left_to_right(self, sample_entries):
        rows = list(pipe(sample_entries, filter_errors, project("status")))
        assert rows == [(404,), (500,), (404,)]

    def test_pipe_with_no_stages_is_identity(self, sample_entries):
        assert list(pipe(sample_entries)) == sample_entries

    def test_pipe_accepts_partials(self, sample_entries):
        rows = list(
            pipe(
                sample_entries,
                partial(filter_by_method, method="GET"),
                partial(filter_by_status, status=404),
                project("path"),
            )
        )
        assert rows == [("/missing",), ("/missing",)]

    def test_compose_builds_a_reusable_stage(self, sample_entries):
        error_paths = compose(filter_errors, project("path"))
        assert list(error_paths(sample_entries)) == [
            ("/missing",),
            ("/api/v1/orders",),
            ("/missing",),
        ]

    def test_pipeline_stays_lazy_end_to_end(self, sample_lines):
        """Nothing is computed until the result is iterated."""
        stream = pipe(parse_lines(itertools.repeat(sample_lines[0])), only_ok, project("ip"))
        assert list(itertools.islice(stream, 2)) == [("192.0.2.10",), ("192.0.2.10",)]

    def test_reduce_terminates_a_lazy_chain(self, sample_entries):
        assert total_bytes(pipe(sample_entries, filter_errors)) == 300 + 150 + 300
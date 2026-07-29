"""Generator and iterator tests: laziness, chaining, batching, and memory use."""

from __future__ import annotations

import inspect
import itertools
import sys
import tracemalloc

import pytest

from reader import LogBatcher, batched, paginate, read_lines, read_many


class TestReadLines:
    def test_yields_every_non_blank_line(self, log_file, sample_lines):
        assert list(read_lines(log_file)) == sample_lines

    def test_skips_blank_lines(self, tmp_path):
        path = tmp_path / "a.log"
        path.write_text("one\n\n\n   \ntwo\n", encoding="utf-8")
        assert list(read_lines(path)) == ["one", "two"]

    def test_strips_trailing_newline(self, tmp_path):
        path = tmp_path / "a.log"
        path.write_text("line\n", encoding="utf-8")
        assert list(read_lines(path)) == ["line"]

    def test_is_a_generator_function(self):
        assert inspect.isgeneratorfunction(read_lines)

    def test_returns_a_generator_not_a_list(self, log_file):
        stream = read_lines(log_file)
        assert isinstance(stream, type(_ for _ in ()))

    def test_reads_nothing_until_iterated(self, tmp_path):
        """A generator body doesn't run until the first `next()`.

        Pointing at a nonexistent file proves it: constructing the generator
        succeeds, and only `next()` raises.
        """
        stream = read_lines(tmp_path / "does-not-exist.log")
        with pytest.raises(FileNotFoundError):
            next(stream)

    def test_yields_one_line_at_a_time(self, log_file, sample_lines):
        stream = read_lines(log_file)
        assert next(stream) == sample_lines[0]
        assert next(stream) == sample_lines[1]

    def test_accepts_str_and_path(self, log_file):
        assert list(read_lines(str(log_file))) == list(read_lines(log_file))

    def test_handles_undecodable_bytes(self, tmp_path):
        """errors="replace" keeps one bad byte from killing a whole file."""
        path = tmp_path / "bad.log"
        path.write_bytes(b"good line\n\xff\xfe broken\n")
        assert len(list(read_lines(path))) == 2


class TestReadMany:
    def test_chains_files_in_order(self, tmp_path):
        first, second = tmp_path / "1.log", tmp_path / "2.log"
        first.write_text("a\nb\n", encoding="utf-8")
        second.write_text("c\n", encoding="utf-8")
        assert list(read_many([first, second])) == ["a", "b", "c"]

    def test_empty_path_list_yields_nothing(self):
        assert list(read_many([])) == []

    def test_does_not_open_the_second_file_early(self, tmp_path):
        """`chain.from_iterable` over a genexp defers each open until needed."""
        first, missing = tmp_path / "1.log", tmp_path / "missing.log"
        first.write_text("a\nb\n", encoding="utf-8")
        stream = read_many([first, missing])
        assert [next(stream), next(stream)] == ["a", "b"]
        with pytest.raises(FileNotFoundError):
            next(stream)


class TestBatched:
    def test_splits_into_full_batches(self):
        assert list(batched(range(6), 2)) == [(0, 1), (2, 3), (4, 5)]

    def test_final_batch_may_be_short(self):
        assert list(batched(range(5), 2)) == [(0, 1), (2, 3), (4,)]

    def test_empty_input_yields_no_batches(self):
        assert list(batched([], 3)) == []

    def test_batch_larger_than_input(self):
        assert list(batched([1, 2], 10)) == [(1, 2)]

    def test_rejects_zero_size(self):
        with pytest.raises(ValueError):
            list(batched([1], 0))

    def test_works_on_an_infinite_stream(self):
        """Proves batching is lazy — `count()` never ends."""
        first_two = list(itertools.islice(batched(itertools.count(), 3), 2))
        assert first_two == [(0, 1, 2), (3, 4, 5)]


class TestLogBatcher:
    def test_implements_the_iterator_protocol(self):
        batcher = LogBatcher(["a", "b", "c"], size=2)
        assert iter(batcher) is batcher
        assert next(batcher) == ("a", "b")
        assert next(batcher) == ("c",)
        with pytest.raises(StopIteration):
            next(batcher)

    def test_matches_batched(self):
        data = [str(i) for i in range(7)]
        assert list(LogBatcher(data, size=3)) == list(batched(data, 3))

    def test_rejects_zero_size(self):
        with pytest.raises(ValueError):
            LogBatcher([], size=0)

    def test_streams_from_a_file(self, log_file, sample_lines):
        batches = list(LogBatcher(read_lines(log_file), size=4))
        assert [len(b) for b in batches] == [4, 2]
        assert batches[0][0] == sample_lines[0]


class TestPaginate:
    def test_returns_the_requested_page(self):
        assert paginate(range(100), page=2, per_page=10) == list(range(20, 30))

    def test_first_page(self):
        assert paginate(range(10), page=0, per_page=3) == [0, 1, 2]

    def test_page_past_the_end_is_empty(self):
        assert paginate(range(5), page=10, per_page=5) == []

    def test_last_page_may_be_short(self):
        assert paginate(range(7), page=1, per_page=5) == [5, 6]

    @pytest.mark.parametrize(("page", "per_page"), [(-1, 10), (0, 0)])
    def test_rejects_invalid_arguments(self, page, per_page):
        with pytest.raises(ValueError):
            paginate(range(5), page=page, per_page=per_page)

    def test_does_not_exhaust_an_infinite_stream(self):
        assert paginate(itertools.count(), page=1, per_page=3) == [3, 4, 5]


class TestMemoryEfficiency:
    """The headline claim: streaming stays flat where a list grows with the file."""

    @staticmethod
    def _big_log(tmp_path, lines: int = 40_000):
        path = tmp_path / "big.log"
        template = (
            '192.0.2.{n} - - [14/Mar/2026:09:00:00 -0700] '
            '"GET /page/{n} HTTP/1.1" 200 1234 "-" "Mozilla/5.0 (test agent)"\n'
        )
        with open(path, "w", encoding="utf-8") as fh:
            for n in range(lines):
                fh.write(template.format(n=n % 250))
        return path

    def test_generator_peak_is_far_below_list_peak(self, tmp_path):
        path = self._big_log(tmp_path)

        tracemalloc.start()
        longest = 0
        for line in read_lines(path):
            longest = max(longest, len(line))
        _, generator_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        tracemalloc.start()
        with open(path, "r", encoding="utf-8") as fh:
            all_lines = fh.readlines()
        assert max(len(line) for line in all_lines) >= longest
        _, list_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # Streaming holds one line; the list holds all 40k. The real ratio is
        # ~1000x, so a 10x assertion is a wide safety margin against noise.
        assert generator_peak * 10 < list_peak

    def test_generator_object_size_is_independent_of_file_size(self, tmp_path):
        small = tmp_path / "small.log"
        small.write_text("a\n", encoding="utf-8")
        big = self._big_log(tmp_path, lines=20_000)
        assert sys.getsizeof(read_lines(small)) == sys.getsizeof(read_lines(big))
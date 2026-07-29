"""Compare generator-based streaming against list-based batch processing.

    python benchmarks/generator_vs_list.py --lines 200000

Both strategies compute the *same* report from the *same* file. The only
difference is whether intermediate results are materialized:

    list        read all lines -> list -> parse all -> list -> aggregate
    generator   read one line  -> parse it -> fold it -> discard -> repeat

Peak memory is measured with `tracemalloc`, which tracks Python-level
allocations, and wall time with `time.perf_counter`.
"""

from __future__ import annotations

import argparse
import sys
import tracemalloc
from pathlib import Path
from time import perf_counter
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from analytics import build_report                 # noqa: E402
from generate_sample_log import generate           # noqa: E402
from parser import parse_line, parse_lines         # noqa: E402
from reader import read_lines                      # noqa: E402


def list_based(path: Path) -> dict:
    """The obvious implementation: every stage fully materialized."""
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.readlines()                                  # whole file in RAM
    stripped = [line.strip() for line in lines if line.strip()]  # a second copy
    entries = [entry for entry in map(parse_line, stripped) if entry]  # a third
    return build_report(entries)


def generator_based(path: Path) -> dict:
    """The streaming implementation: one line resident at a time."""
    return build_report(parse_lines(read_lines(path)))


def measure(func: Callable[[Path], dict], path: Path) -> tuple[dict, float, int]:
    """Run `func(path)` twice, returning (result, seconds, peak bytes).

    Timing and memory are measured in *separate* runs on purpose: `tracemalloc`
    adds per-allocation bookkeeping, and the list-based version allocates
    hundreds of times more objects, so timing under the profiler would
    exaggerate its disadvantage. The timed pass runs with the profiler off.
    """
    start = perf_counter()
    result = func(path)
    elapsed = perf_counter() - start

    tracemalloc.start()
    func(path)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return result, elapsed, peak


def human(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.1f} GB"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", "--lines", type=int, default=200_000)
    parser.add_argument(
        "-f", "--file", help="Benchmark an existing log instead of generating one."
    )
    args = parser.parse_args(argv)

    if args.file:
        path = Path(args.file)
        line_count = sum(1 for _ in open(path, encoding="utf-8"))
    else:
        path = Path(__file__).parent / ".bench.log"
        print(f"generating {args.lines:,} lines at {path} ...")
        path.write_text("\n".join(generate(args.lines)) + "\n", encoding="utf-8")
        line_count = args.lines

    file_size = path.stat().st_size
    print(f"file: {path.name}  ({line_count:,} lines, {human(file_size)})\n")

    list_report, list_time, list_peak = measure(list_based, path)
    gen_report, gen_time, gen_peak = measure(generator_based, path)

    assert list_report == gen_report, "both strategies must produce the same report"

    rows = [
        ("Approach", "Peak memory", "Wall time", "Report requests"),
        ("---", "---", "---", "---"),
        ("List-based", human(list_peak), f"{list_time:.3f}s",
         f"{list_report['summary']['total_requests']:,}"),
        ("Generator-based", human(gen_peak), f"{gen_time:.3f}s",
         f"{gen_report['summary']['total_requests']:,}"),
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    for row in rows:
        print("| " + " | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) + " |")

    print(
        f"\nmemory: generator uses {list_peak / gen_peak:.1f}x less "
        f"({human(list_peak - gen_peak)} saved)"
    )
    print(f"time:   generator is {list_time / gen_time:.2f}x faster")
    print(
        f"\nList-based peak is {list_peak / file_size:.1f}x the file size — it scales "
        "with the input.\nGenerator peak is dominated by the report's counters, not "
        "the file, so it stays flat."
    )

    if not args.file:
        path.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""Command-line entry point: python cli.py <logfile> [<logfile> ...]."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from functools import partial

from analytics import build_report
from decorators import timer
from parser import parse_lines
from pipeline import filter_by_prefix, filter_by_status, filter_errors
from reader import read_many


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analyze web-server access logs (Apache/Nginx combined format).",
    )
    parser.add_argument("logfile", nargs="+", help="Path(s) to log file(s).")
    parser.add_argument(
        "-o", "--output", help="Write JSON report to this path (default: stdout)."
    )
    parser.add_argument(
        "-n", "--top", type=int, default=10, help="How many rows in each top-N list."
    )
    parser.add_argument(
        "--errors-only", action="store_true", help="Report only 4xx/5xx responses."
    )
    parser.add_argument(
        "--status", type=int, help="Report only responses with this status code."
    )
    parser.add_argument(
        "--prefix", help="Report only requests whose path starts with this prefix."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Drop entries whose client address is not a valid IPv4 address.",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Log timings and trace output."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    # reader -> parser -> optional filters -> report. Every stage is lazy, so
    # the log is streamed once and never held in memory as a whole.
    entries = parse_lines(read_many(args.logfile), strict=args.strict)
    for stage in _selected_stages(args):
        entries = stage(entries)

    try:
        report = timer(build_report)(entries, top_n=args.top)
    except FileNotFoundError as exc:
        print(f"error: {exc.filename}: no such file", file=sys.stderr)
        return 1

    report["sources"] = list(args.logfile)

    text = json.dumps(report, indent=2, default=str)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


def _selected_stages(args: argparse.Namespace) -> list:
    """Translate CLI flags into pipeline stages via `functools.partial`."""
    stages = []
    if args.errors_only:
        stages.append(filter_errors)
    if args.status is not None:
        stages.append(partial(filter_by_status, status=args.status))
    if args.prefix:
        stages.append(partial(filter_by_prefix, prefix=args.prefix))
    return stages


if __name__ == "__main__":
    sys.exit(main())
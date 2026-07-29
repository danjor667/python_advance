"""Command-line entry point: python -m log_analyzer <logfile>."""

from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze web-server access logs.")
    parser.add_argument("logfile", nargs="+", help="Path(s) to log file(s).")
    parser.add_argument(
        "-o", "--output", help="Write JSON report to this path (default: stdout)."
    )
    args = parser.parse_args(argv)

    # TODO: wire up reader -> parser -> analytics.build_report and emit JSON.
    report: dict = {}

    text = json.dumps(report, indent=2, default=str)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
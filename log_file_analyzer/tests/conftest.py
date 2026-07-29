"""Shared fixtures for the log-analyzer test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:   # the modules sit next to this test directory
    sys.path.insert(0, str(PROJECT_ROOT))

SAMPLE_LOG = PROJECT_ROOT / "data" / "access.log"
SECONDARY_LOG = PROJECT_ROOT / "data" / "access-secondary.log"

# One canonical well-formed line, reused across the suite.
GOOD_LINE = (
    '192.0.2.10 - frank [14/Mar/2026:09:15:32 -0700] '
    '"GET /blog/python-generators?page=2 HTTP/1.1" 200 4821 '
    '"https://example.com/" "Mozilla/5.0 (Macintosh) Chrome/124.0"'
)

# "Common" format: no referer/agent pair — the optional group must still match.
COMMON_LINE = '203.0.113.7 - - [14/Mar/2026:09:16:01 -0700] "POST /login HTTP/1.1" 302 512'

MALFORMED_LINES = [
    "not a log line",
    '10.0.0.1 - - [14/Mar/2026:09:17:00 -0700] "GET /x HTTP/1.1"',   # no status/size
    '10.0.0.1 - - 14/Mar/2026:09:17:00 "GET /x HTTP/1.1" 200 5',      # unbracketed date
    '10.0.0.1 - - [14/Mar/2026:09:17:00 -0700] "get /x HTTP/1.1" 200 5',  # lowercase verb
    "",
]


@pytest.fixture
def good_line() -> str:
    return GOOD_LINE


@pytest.fixture
def sample_lines() -> list[str]:
    """A tiny hand-written log: 3x 200, 2x 404, 1x 500, chronologically ordered."""
    return [
        '192.0.2.10 - - [14/Mar/2026:09:00:01 -0700] "GET / HTTP/1.1" 200 1000 "-" "curl/8.4.0"',
        '192.0.2.10 - - [14/Mar/2026:09:00:05 -0700] "GET /about HTTP/1.1" 200 2000 "-" "curl/8.4.0"',
        '203.0.113.7 - - [14/Mar/2026:09:30:00 -0700] "GET /missing HTTP/1.1" 404 300 "-" "curl/8.4.0"',
        '203.0.113.7 - - [14/Mar/2026:10:00:00 -0700] "POST /api/v1/orders HTTP/1.1" 500 150 "-" "curl/8.4.0"',
        '198.51.100.3 - - [14/Mar/2026:10:15:00 -0700] "GET /missing HTTP/1.1" 404 300 "-" "curl/8.4.0"',
        '198.51.100.3 - - [14/Mar/2026:11:00:00 -0700] "GET /?q=x HTTP/1.1" 200 1500 "-" "curl/8.4.0"',
    ]


@pytest.fixture
def sample_entries(sample_lines):
    from parser import parse_lines

    return list(parse_lines(sample_lines))


@pytest.fixture
def log_file(tmp_path, sample_lines) -> Path:
    """`sample_lines` written to disk, with blank lines interleaved."""
    path = tmp_path / "access.log"
    path.write_text("\n\n".join(sample_lines) + "\n\n", encoding="utf-8")
    return path


@pytest.fixture(scope="session")
def real_log() -> Path:
    """The committed 1200-line sample log."""
    if not SAMPLE_LOG.exists():
        pytest.skip(f"{SAMPLE_LOG} missing — run scripts/generate_sample_log.py")
    return SAMPLE_LOG

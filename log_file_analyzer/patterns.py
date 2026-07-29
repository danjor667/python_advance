"""Compiled regex patterns for log parsing and field validation.

All patterns use named groups (?P<name>...) so parsed matches map cleanly to
dictionaries. Patterns are compiled once at import time for efficiency.
"""

from __future__ import annotations

import re

# --- Access-log line pattern (Apache/Nginx "combined" format) ---------------
# Example line:
# 127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET /index.html HTTP/1.0" 200 2326 "-" "Mozilla/5.0"
COMBINED_LOG_PATTERN: re.Pattern = re.compile(
    r"(?P<ip>\S+)\s+"
    r"\S+\s+"                                  # identity (usually "-")
    r"(?P<user>\S+)\s+"                        # userid (usually "-")
    r"\[(?P<timestamp>[^\]]+)\]\s+"            # [10/Oct/2000:13:55:36 -0700]
    r'"(?P<method>[A-Z]+)\s+(?P<url>\S+)\s+(?P<protocol>[^"]+)"\s+'
    r"(?P<status>\d{3})\s+"
    r"(?P<size>\d+|-)"
    r'(?:\s+"(?P<referer>[^"]*)"\s+"(?P<agent>[^"]*)")?'
)

# --- Validation patterns ----------------------------------------------------
IP_PATTERN: re.Pattern = re.compile(
    r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$"
)

EMAIL_PATTERN: re.Pattern = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
)

URL_PATTERN: re.Pattern = re.compile(
    r"^https?://[^\s/$.?#].[^\s]*$"
)

# Timestamp format used inside the [...] block of combined logs.
TIMESTAMP_FORMAT = "%d/%b/%Y:%H:%M:%S %z"

# --- Cleaning patterns (used with re.sub) -----------------------------------
# Runs of spaces/tabs that some proxies insert between fields.
EXTRA_WHITESPACE_PATTERN: re.Pattern = re.compile(r"[ \t]{2,}")

# ASCII control characters that leak in from malformed clients.
CONTROL_CHARS_PATTERN: re.Pattern = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# A query string, e.g. "?page=2&sort=asc". Stripped when normalizing URLs so
# /search?q=a and /search?q=b aggregate under a single /search key.
QUERY_STRING_PATTERN: re.Pattern = re.compile(r"\?.*$")

# Credential-ish query parameters worth masking before a report is shared.
SENSITIVE_PARAM_PATTERN: re.Pattern = re.compile(
    r"(?P<key>token|session|api_key|password)=(?P<value>[^&\s\"]+)",
    re.IGNORECASE,
)


def clean_line(line: str) -> str:
    """Normalize a raw log line before parsing.

    Two `re.sub()` passes plus a strip: drop control characters, then collapse
    repeated spaces/tabs. Cleaning is deliberately conservative — it must never
    change the *structure* of an otherwise-valid line.

    >>> clean_line("1.2.3.4  -   -  [10/Oct/2000:13:55:36 -0700]")
    '1.2.3.4 - - [10/Oct/2000:13:55:36 -0700]'
    """
    line = CONTROL_CHARS_PATTERN.sub("", line)
    line = EXTRA_WHITESPACE_PATTERN.sub(" ", line)
    return line.strip()


def redact(text: str, replacement: str = "REDACTED") -> str:
    """Mask sensitive query-string values, keeping the key via a backreference.

    >>> redact('GET /a?token=abc123&page=2')
    'GET /a?token=REDACTED&page=2'
    """
    return SENSITIVE_PARAM_PATTERN.sub(rf"\g<key>={replacement}", text)


def strip_query(url: str) -> str:
    """Drop the query string from a URL so paths aggregate cleanly.

    >>> strip_query("/search?q=python")
    '/search'
    """
    return QUERY_STRING_PATTERN.sub("", url)


def is_valid_ip(value: str) -> bool:
    """True if `value` is a dotted-quad IPv4 address with every octet 0–255."""
    return IP_PATTERN.match(value) is not None


def is_valid_email(value: str) -> bool:
    """True if `value` has the shape of an email address."""
    return EMAIL_PATTERN.match(value) is not None


def is_valid_url(value: str) -> bool:
    """True if `value` is an absolute http(s) URL."""
    return URL_PATTERN.match(value) is not None

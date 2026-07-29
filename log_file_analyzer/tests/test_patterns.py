"""Regex pattern tests: the combined-log pattern, validators, and re.sub cleaning."""

from __future__ import annotations

import pytest

from patterns import (
    COMBINED_LOG_PATTERN,
    clean_line,
    is_valid_email,
    is_valid_ip,
    is_valid_url,
    redact,
    strip_query,
)
from conftest import COMMON_LINE, GOOD_LINE, MALFORMED_LINES


class TestCombinedLogPattern:
    def test_matches_a_full_combined_line(self):
        assert COMBINED_LOG_PATTERN.match(GOOD_LINE) is not None

    def test_named_groups_capture_every_field(self):
        groups = COMBINED_LOG_PATTERN.match(GOOD_LINE).groupdict()
        assert groups == {
            "ip": "192.0.2.10",
            "user": "frank",
            "timestamp": "14/Mar/2026:09:15:32 -0700",
            "method": "GET",
            "url": "/blog/python-generators?page=2",
            "protocol": "HTTP/1.1",
            "status": "200",
            "size": "4821",
            "referer": "https://example.com/",
            "agent": "Mozilla/5.0 (Macintosh) Chrome/124.0",
        }

    def test_referer_and_agent_are_optional(self):
        """The trailing group is optional, so "common" format still matches."""
        groups = COMBINED_LOG_PATTERN.match(COMMON_LINE).groupdict()
        assert groups["method"] == "POST"
        assert groups["status"] == "302"
        assert groups["referer"] is None
        assert groups["agent"] is None

    def test_dash_size_matches(self):
        """Apache writes "-" instead of 0 for 304 responses."""
        line = '192.0.2.1 - - [14/Mar/2026:09:00:00 -0700] "GET /a.css HTTP/1.1" 304 -'
        assert COMBINED_LOG_PATTERN.match(line).group("size") == "-"

    @pytest.mark.parametrize("line", MALFORMED_LINES)
    def test_rejects_malformed_lines(self, line):
        assert COMBINED_LOG_PATTERN.match(line) is None

    @pytest.mark.parametrize(
        "method", ["GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH"]
    )
    def test_accepts_every_common_verb(self, method):
        line = f'1.2.3.4 - - [14/Mar/2026:09:00:00 -0700] "{method} / HTTP/1.1" 200 1'
        assert COMBINED_LOG_PATTERN.match(line).group("method") == method

    def test_status_must_be_exactly_three_digits(self):
        line = '1.2.3.4 - - [14/Mar/2026:09:00:00 -0700] "GET / HTTP/1.1" 20 1'
        assert COMBINED_LOG_PATTERN.match(line) is None

    def test_quoted_agent_containing_spaces_is_one_group(self):
        agent = "Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/125.0"
        line = (
            f'1.2.3.4 - - [14/Mar/2026:09:00:00 -0700] "GET / HTTP/1.1" 200 1 "-" "{agent}"'
        )
        assert COMBINED_LOG_PATTERN.match(line).group("agent") == agent


class TestIpValidation:
    @pytest.mark.parametrize(
        "value", ["0.0.0.0", "127.0.0.1", "192.168.1.1", "255.255.255.255", "8.8.8.8"]
    )
    def test_accepts_valid_ipv4(self, value):
        assert is_valid_ip(value)

    @pytest.mark.parametrize(
        "value",
        [
            "256.1.1.1",        # octet out of range
            "1.2.3",            # too few octets
            "1.2.3.4.5",        # too many octets
            "1.2.3.4 ",         # trailing space
            "abc.def.ghi.jkl",
            "-",                # what Apache writes when the client is unknown
            "::1",              # IPv6 is out of scope for this pattern
        ],
    )
    def test_rejects_invalid_ipv4(self, value):
        assert not is_valid_ip(value)


class TestEmailValidation:
    @pytest.mark.parametrize(
        "value", ["a@b.co", "first.last+tag@sub.example.com", "user_name@example.io"]
    )
    def test_accepts_valid_email(self, value):
        assert is_valid_email(value)

    @pytest.mark.parametrize(
        "value", ["plainstring", "@example.com", "a@b", "a@b.c", "a b@example.com"]
    )
    def test_rejects_invalid_email(self, value):
        assert not is_valid_email(value)


class TestUrlValidation:
    @pytest.mark.parametrize(
        "value",
        ["http://example.com", "https://example.com/a/b?c=d", "https://sub.example.co.uk/"],
    )
    def test_accepts_absolute_http_urls(self, value):
        assert is_valid_url(value)

    @pytest.mark.parametrize(
        "value", ["ftp://example.com", "/relative/path", "example.com", "https://"]
    )
    def test_rejects_non_http_or_relative(self, value):
        assert not is_valid_url(value)


class TestSubstitutionCleaning:
    def test_collapses_repeated_whitespace(self):
        assert clean_line("1.2.3.4  -    -  [x]") == "1.2.3.4 - - [x]"

    def test_strips_control_characters(self):
        assert clean_line("GET \x00/index\x07.html") == "GET /index.html"

    def test_trims_surrounding_blanks(self):
        assert clean_line("   GET /   ") == "GET /"

    def test_leaves_a_valid_line_structurally_intact(self):
        """Cleaning must be a no-op for lines that are already well-formed."""
        assert clean_line(GOOD_LINE) == GOOD_LINE

    def test_cleaning_rescues_a_double_spaced_line(self):
        mangled = GOOD_LINE.replace("] ", "]   ")
        assert COMBINED_LOG_PATTERN.match(clean_line(mangled)) is not None

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("/a?token=abc123", "/a?token=REDACTED"),
            ("/a?session=xyz&page=2", "/a?session=REDACTED&page=2"),
            ("/a?API_KEY=k1", "/a?API_KEY=REDACTED"),
            ("/a?page=2", "/a?page=2"),
        ],
    )
    def test_redacts_sensitive_params_only(self, text, expected):
        assert redact(text) == expected

    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("/search?q=python", "/search"),
            ("/search", "/search"),
            ("/a/b?x=1&y=2", "/a/b"),
            ("/?", "/"),
        ],
    )
    def test_strip_query(self, url, expected):
        assert strip_query(url) == expected


def test_patterns_are_precompiled():
    """Compiling once at import time is the whole point of the module."""
    import re

    assert isinstance(COMBINED_LOG_PATTERN, re.Pattern)
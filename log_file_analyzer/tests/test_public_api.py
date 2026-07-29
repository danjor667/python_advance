"""Guard the API surface that README.md and USAGE.md document.

The docs promise a specific name in a specific module — `from pipeline import
only_404`, `from reader import batched`. These tests fail if a name moves or
disappears, so the docs can't quietly go stale.
"""

from __future__ import annotations

import importlib

import pytest

# Every name USAGE.md's "building blocks" table promises, mapped to its module.
DOCUMENTED = {
    "reader": ["read_lines", "read_many", "batched", "paginate", "LogBatcher"],
    "parser": ["parse_line", "parse_lines", "parse_timestamp", "LogEntry"],
    "pipeline": [
        # filter
        "filter_by_status", "filter_errors", "filter_by_method", "filter_by_prefix",
        "in_time_range", "take_until", "drop_before",
        # transform
        "select_fields", "project", "add_field",
        # reduce
        "total_bytes", "count", "max_response",
        # compose
        "pipe", "compose",
        "only_404", "only_500", "only_ok", "only_get", "only_post", "only_api",
    ],
    "analytics": [
        "build_report",
        "count_by_status", "count_by_status_class", "count_by_ip", "count_by_hour",
        "top_urls", "top_ips",
    ],
    "patterns": [
        "is_valid_ip", "is_valid_email", "is_valid_url",
        "clean_line", "redact", "strip_query",
    ],
    "decorators": ["timer", "log_call", "cache"],
}

CASES = [(module, name) for module, names in DOCUMENTED.items() for name in names]


@pytest.mark.parametrize("module_name, name", CASES)
def test_documented_name_lives_where_the_docs_say(module_name, name):
    module = importlib.import_module(module_name)
    assert hasattr(module, name), f"{module_name}.{name} is documented but missing"


@pytest.mark.parametrize("module_name", sorted(DOCUMENTED))
def test_module_imports_cleanly_on_its_own(module_name):
    """Each module must import without a package around it."""
    assert importlib.import_module(module_name) is not None


def test_partial_presets_are_one_argument_stages(sample_entries):
    """USAGE.md shows these called as `only_404(entries)` with no other args."""
    pipeline = importlib.import_module("pipeline")
    for attr in ("only_404", "only_500", "only_ok", "only_get", "only_post", "only_api"):
        preset = getattr(pipeline, attr)
        assert isinstance(list(preset(sample_entries)), list)

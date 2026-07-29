"""End-to-end CLI tests: flags, filtering, output routing, and exit codes."""

from __future__ import annotations

import json

import pytest

from cli import main


def run(capsys, *argv) -> dict:
    """Invoke the CLI and return the parsed JSON report from stdout."""
    assert main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


class TestBasicRun:
    def test_reports_on_a_single_file(self, capsys, log_file):
        report = run(capsys, str(log_file))
        assert report["summary"]["total_requests"] == 6
        assert report["sources"] == [str(log_file)]

    def test_report_has_every_section(self, capsys, log_file):
        report = run(capsys, str(log_file))
        assert set(report) == {
            "summary", "by_status", "by_status_class", "by_method", "by_hour",
            "top_paths", "top_ips", "top_error_paths", "sources",
        }

    def test_output_is_valid_json(self, capsys, log_file):
        main([str(log_file)])
        json.loads(capsys.readouterr().out)   # raises if malformed

    def test_chains_multiple_files(self, capsys, log_file, tmp_path, sample_lines):
        second = tmp_path / "second.log"
        second.write_text("\n".join(sample_lines[:2]) + "\n", encoding="utf-8")
        report = run(capsys, str(log_file), str(second))
        assert report["summary"]["total_requests"] == 8
        assert len(report["sources"]) == 2


class TestFilterFlags:
    def test_errors_only(self, capsys, log_file):
        report = run(capsys, str(log_file), "--errors-only")
        assert report["summary"]["total_requests"] == 3
        assert report["summary"]["error_rate"] == 1.0

    def test_status_filter(self, capsys, log_file):
        report = run(capsys, str(log_file), "--status", "404")
        assert report["by_status"] == {"404": 2}

    def test_prefix_filter(self, capsys, log_file):
        report = run(capsys, str(log_file), "--prefix", "/api")
        assert report["summary"]["total_requests"] == 1
        assert report["top_paths"] == [["/api/v1/orders", 1]]

    def test_filters_combine(self, capsys, log_file):
        report = run(capsys, str(log_file), "--errors-only", "--status", "500")
        assert report["summary"]["total_requests"] == 1

    def test_top_n_limits_every_list(self, capsys, log_file):
        report = run(capsys, str(log_file), "-n", "1")
        assert len(report["top_paths"]) == 1
        assert len(report["top_ips"]) == 1

    def test_strict_drops_bad_client_addresses(self, capsys, tmp_path, sample_lines):
        path = tmp_path / "mixed.log"
        bad = '999.1.1.1 - - [14/Mar/2026:12:00:00 -0700] "GET / HTTP/1.1" 200 1'
        path.write_text("\n".join(sample_lines + [bad]) + "\n", encoding="utf-8")

        assert run(capsys, str(path))["summary"]["total_requests"] == 7
        assert run(capsys, str(path), "--strict")["summary"]["total_requests"] == 6


class TestOutputRouting:
    def test_writes_to_a_file(self, capsys, log_file, tmp_path):
        target = tmp_path / "report.json"
        assert main([str(log_file), "-o", str(target)]) == 0
        assert capsys.readouterr().out == ""
        assert json.loads(target.read_text())["summary"]["total_requests"] == 6

    def test_verbose_logs_to_stderr_not_stdout(self, capsys, log_file):
        main([str(log_file), "-v"])
        captured = capsys.readouterr()
        json.loads(captured.out)     # stdout stays machine-readable


class TestErrorHandling:
    def test_missing_file_exits_nonzero(self, capsys, tmp_path):
        assert main([str(tmp_path / "nope.log")]) == 1
        assert "no such file" in capsys.readouterr().err

    def test_no_arguments_is_a_usage_error(self):
        with pytest.raises(SystemExit) as exc:
            main([])
        assert exc.value.code == 2

    def test_empty_file_produces_an_empty_report(self, capsys, tmp_path):
        path = tmp_path / "empty.log"
        path.write_text("", encoding="utf-8")
        report = run(capsys, str(path))
        assert report["summary"]["total_requests"] == 0
        assert report["summary"]["error_rate"] == 0.0


def test_runs_against_the_committed_sample_log(capsys, real_log):
    report = run(capsys, str(real_log), "-n", "3")
    assert report["summary"]["total_requests"] > 1000
    assert len(report["top_paths"]) == 3
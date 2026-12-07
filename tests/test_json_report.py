"""CLI JSON reports provide structured results without changing failure policy."""

import json

import pytest
from click.testing import CliRunner

from agentguard.cli import cli
from agentguard.models import EvaluationResult


def write_trace(path, slow=False):
    path.write_text(
        json.dumps(
            {
                "session_id": "[bold]é 🧪[/bold]",
                "tool_calls": [
                    {"step_id": 1, "tool_name": "query", "duration_ms": 6000}
                ]
                if slow
                else [],
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("fmt", ["json", "JSON"])
def test_json_stdout_is_complete_machine_readable_result(tmp_path, fmt):
    source = tmp_path / "trace.json"
    write_trace(source)
    result = CliRunner().invoke(cli, ["evaluate", str(source), "--format", fmt])
    assert result.exit_code == 0, result.output
    report = EvaluationResult.model_validate(json.loads(result.output))
    assert report.session_id == "[bold]é 🧪[/bold]"
    assert report.passed is True
    assert report.findings == []
    assert report.total_checks == report.passed_checks == 7
    assert report.failed_checks == 0
    assert report.duration_ms >= 0


def test_json_file_roundtrip(tmp_path):
    source, target = tmp_path / "trace.json", tmp_path / "report.json"
    write_trace(source)
    result = CliRunner().invoke(
        cli, ["evaluate", str(source), "--format", "json", "-o", str(target)]
    )
    assert result.exit_code == 0, result.output
    report = EvaluationResult.model_validate_json(target.read_text(encoding="utf-8"))
    assert report.session_id == "[bold]é 🧪[/bold]"
    assert report.passed is True
    assert "JSON report written to" in result.output


@pytest.mark.parametrize("threshold,code", [("ANY", 1), ("HIGH", 1), ("CRITICAL", 0)])
def test_json_preserves_findings_and_fail_on_policy(tmp_path, threshold, code):
    source = tmp_path / "trace.json"
    write_trace(source, slow=True)
    result = CliRunner().invoke(
        cli, ["evaluate", str(source), "--format", "json", "--fail-on", threshold]
    )
    assert result.exit_code == code, result.output
    report = EvaluationResult.model_validate_json(result.output)
    assert report.passed is False
    finding = next(f for f in report.findings if f.rule_id == "AG-006-A")
    assert finding.severity.value == "HIGH"
    assert finding.details["duration_ms"] == 6000
    assert report.failed_checks == 1


def test_json_invalid_input_does_not_replace_report(tmp_path):
    source, target = tmp_path / "trace.json", tmp_path / "report.json"
    source.write_text("{broken", encoding="utf-8")
    target.write_text("existing", encoding="utf-8")
    result = CliRunner().invoke(
        cli, ["evaluate", str(source), "--format", "json", "-o", str(target)]
    )
    assert result.exit_code == 2
    assert "Error parsing trace file" in result.output
    assert target.read_text(encoding="utf-8") == "existing"

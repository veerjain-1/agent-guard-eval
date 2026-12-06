"""Reject invalid timing telemetry before it can suppress SLA findings."""

import json

import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from agentguard.cli import cli
from agentguard.evaluators.latency_guard import LatencyAndSLAGuard
from agentguard.models import AgentTrace, ToolCall


@pytest.mark.parametrize(
    "duration",
    [-1, -0.01, float("nan"), float("inf"), -float("inf"), "NaN", "Infinity"],
)
def test_reject_invalid_duration(duration):
    with pytest.raises(ValidationError):
        ToolCall(step_id=1, tool_name="fetch", duration_ms=duration)


@pytest.mark.parametrize("duration", [None, 0, 0.25, 20000, "1.5"])
def test_preserve_valid_duration(duration):
    call = ToolCall(step_id=1, tool_name="fetch", duration_ms=duration)
    assert call.duration_ms == (None if duration is None else float(duration))


@pytest.mark.parametrize("duration", [-1, float("nan"), float("inf")])
def test_cli_rejects_invalid_duration_before_report_write(tmp_path, duration):
    source, target = tmp_path / "trace.json", tmp_path / "report.json"
    source.write_text(
        json.dumps(
            {
                "session_id": "invalid-time",
                "tool_calls": [
                    {"step_id": 1, "tool_name": "fetch", "duration_ms": duration}
                ],
            }
        ),
        encoding="utf-8",
    )
    target.write_text("existing report", encoding="utf-8")
    result = CliRunner().invoke(
        cli, ["evaluate", str(source), "--format", "sarif", "-o", str(target)]
    )
    assert result.exit_code == 2, result.output
    assert "Error parsing trace file" in result.output
    assert target.read_text(encoding="utf-8") == "existing report"


def test_valid_durations_still_produce_session_sla_finding():
    trace = AgentTrace(
        session_id="valid-time",
        tool_calls=[
            ToolCall(step_id=i, tool_name="fetch", duration_ms=v)
            for i, v in enumerate([20000, 0, 20000])
        ],
    )
    findings = LatencyAndSLAGuard(
        max_step_duration_ms=100000, max_session_duration_ms=30000
    ).evaluate(trace)
    assert [finding.rule_id for finding in findings] == ["AG-006-B"]
    assert findings[0].details["total_duration_ms"] == 40000

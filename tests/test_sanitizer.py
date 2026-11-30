"""Tests for AgentTraceSanitizer and secret redaction."""

import json

import pytest
from click.testing import CliRunner

from agentguard.cli import cli
from agentguard.models import AgentTrace, ToolCall
from agentguard.sanitizer import AgentTraceSanitizer


def test_sanitizer_masks_credentials():
    sanitizer = AgentTraceSanitizer()
    trace = AgentTrace(
        session_id="test-clean-1",
        user_prompt="Run with key AKIA1234567890ABCDEF",
        tool_calls=[
            ToolCall(
                step_id=1,
                tool_name="api_call",
                arguments={
                    "token": "sk-proj-test1234567890abcdef1234567890abcdef",
                    "auth": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz",
                },
            )
        ],
        final_response="Key was sk-proj-test1234567890abcdef1234567890abcdef",
    )

    clean_trace, count = sanitizer.sanitize(trace)
    assert count >= 4
    assert "AKIA" not in clean_trace.user_prompt
    assert "[REDACTED:AWS_ACCESS_KEY]" in clean_trace.user_prompt
    assert "sk-proj" not in str(clean_trace.tool_calls[0].arguments)
    assert "[REDACTED:OPENAI_KEY]" in str(clean_trace.tool_calls[0].arguments)
    assert "[REDACTED:BEARER_TOKEN]" in str(clean_trace.tool_calls[0].arguments)
    assert clean_trace.metadata.get("sanitized") is True


def test_sanitizer_prunes_payload_and_defangs_path():
    sanitizer = AgentTraceSanitizer(max_string_length=100)
    trace = AgentTrace(
        session_id="test-clean-2",
        tool_calls=[
            ToolCall(
                step_id=1,
                tool_name="read_file",
                arguments={"path": "../../../etc/passwd", "huge_data": "A" * 500},
            )
        ],
    )

    clean_trace, count = sanitizer.sanitize(trace)
    assert count >= 2
    path_val = clean_trace.tool_calls[0].arguments["path"]
    assert "../" not in path_val
    assert "[DEFANGED_PATH]" in path_val
    huge_val = clean_trace.tool_calls[0].arguments["huge_data"]
    assert len(huge_val) < 200
    assert "[TRUNCATED:" in huge_val


@pytest.mark.parametrize("field", ["error", "metadata"])
@pytest.mark.parametrize(
    "secret",
    [
        "AKIA" + "A" * 16,
        "sk-proj-" + "a" * 24,
        "ghp_" + "a" * 36,
        "Bearer " + "a" * 24,
        "-----BEGIN PRIVATE KEY-----\nsynthetic\n-----END PRIVATE KEY-----",
    ],
)
def test_sanitizer_cleans_error_and_nested_metadata(field, secret):
    trace = AgentTrace(
        session_id="sensitive-debug-data",
        tool_calls=[ToolCall(step_id=1, tool_name="fetch")],
    )
    if field == "error":
        trace.tool_calls[0].error = secret
    else:
        trace.metadata = {"debug": [{"credential": secret}]}
    original = trace.model_dump_json()

    clean, count = AgentTraceSanitizer().sanitize(trace)

    value = (
        clean.tool_calls[0].error
        if field == "error"
        else clean.metadata["debug"][0]["credential"]
    )
    assert secret not in value
    assert "[REDACTED:" in value
    assert count == clean.metadata["redaction_count"] == 1
    assert trace.model_dump_json() == original


@pytest.mark.parametrize("error", [None, ""])
def test_sanitizer_preserves_optional_errors_and_plain_metadata(error):
    metadata = {"null": None, "flag": False, "count": 0, "list": [1, "ordinary"]}
    trace = AgentTrace(
        session_id="plain-debug-data",
        metadata=metadata,
        tool_calls=[ToolCall(step_id=1, tool_name="fetch", error=error)],
    )
    clean, count = AgentTraceSanitizer().sanitize(trace)
    assert clean.tool_calls[0].error == error
    assert {key: clean.metadata[key] for key in metadata} == metadata
    assert count == 0


def test_cli_sanitize_redacts_exported_debug_fields(tmp_path):
    secret = "AKIA" + "A" * 16
    source = tmp_path / "trace.json"
    target = tmp_path / "sanitized.json"
    trace = AgentTrace(
        session_id="cli-debug-data",
        tool_calls=[ToolCall(step_id=1, tool_name="fetch", error=secret)],
        metadata={"debug": [secret]},
    )
    original = trace.model_dump_json()
    source.write_text(original, encoding="utf-8")
    result = CliRunner().invoke(cli, ["sanitize", str(source), "-o", str(target)])
    assert result.exit_code == 0, result.output
    output = target.read_text(encoding="utf-8")
    assert secret not in output
    assert json.loads(output)["metadata"]["redaction_count"] == 2
    assert source.read_text(encoding="utf-8") == original


def test_sanitizer_applies_string_policy_to_debug_fields():
    trace = AgentTrace(
        session_id="debug-string-policy",
        tool_calls=[ToolCall(step_id=1, tool_name="fetch", error="../" + "x" * 200)],
        metadata={"debug": "../" + "x" * 200},
    )
    clean, count = AgentTraceSanitizer(max_string_length=40).sanitize(trace)
    for value in [clean.tool_calls[0].error, clean.metadata["debug"]]:
        assert "../" not in value
        assert "[DEFANGED_PATH]" in value
        assert "[TRUNCATED:" in value
    assert count == clean.metadata["redaction_count"] == 4

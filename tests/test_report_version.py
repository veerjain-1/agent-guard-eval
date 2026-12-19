"""Exported tool versions must identify the same release as the CLI."""

import json

from click.testing import CliRunner

from agentguard import __version__
from agentguard.cli import cli
from agentguard.models import EvaluationResult
from agentguard.reporters import sarif


def result():
    return EvaluationResult(
        session_id="version",
        passed=True,
        total_checks=7,
        passed_checks=7,
        failed_checks=0,
    )


def test_cli_and_sarif_identify_the_package_release():
    report = json.loads(sarif.render_sarif_report(result()))
    assert report["runs"][0]["tool"]["driver"]["version"] == __version__
    assert (
        CliRunner().invoke(cli, ["--version"]).output.strip()
        == f"agentguard, version {__version__}"
    )


def test_sarif_uses_version_metadata_instead_of_a_literal(monkeypatch):
    monkeypatch.setattr(sarif, "__version__", "9.8.7-test", raising=False)
    report = json.loads(sarif.render_sarif_report(result()))
    assert report["runs"][0]["tool"]["driver"]["version"] == "9.8.7-test"

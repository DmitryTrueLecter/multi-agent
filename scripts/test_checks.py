"""Tests for `dma checks` and the handoff gate it feeds.

The gate is the one deterministic step between dev's worktree and QA: a check
that fails must stop the handoff before any tracker write, a passing set must
not get in the way, and a task with no worktree or no check_commands must be
left alone. Escalation to team-lead is never gated.

Run:  .venv/bin/pytest scripts/test_checks.py
"""

import json
import os
import subprocess

import pytest

import fakes

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DMA = os.path.join(ROOT, "bin", "dma")
MCP_CONFIG = ".mcp" + ".json"

CONFIG = """
schema_version: 2
tasks:
  provider: jira
  project_key: T
  workflow:
    statuses:
      to_do: "To Do"
      in_progress: "In Progress"
      qa: "QA"
      code_review: "Code Review"
      on_hold: "On Hold"
      awaiting_merge: "Awaiting Merge"
      awaiting_ops: "Awaiting Ops"
      done: "Done"
  jira:
    transitions:
      to_do: 11
      in_progress: 21
      qa: 3
      code_review: 6
      on_hold: 2
      awaiting_merge: 5
      awaiting_ops: 7
      done: 41
"""
TRANSITION_STATUS = {"11": "To Do", "21": "In Progress", "3": "QA", "6": "Code Review",
                     "2": "On Hold", "5": "Awaiting Merge", "7": "Awaiting Ops", "41": "Done"}


@pytest.fixture
def jira():
    fake = fakes.FakeJira()
    fake.transition_status = dict(TRANSITION_STATUS)
    fake.add_issue("T-1", "In Progress", labels=["area:backend", "agent:dev"])
    yield fake
    fake.shutdown()


@pytest.fixture
def project(tmp_path, jira):
    (tmp_path / ".claude" / "dma" / "areas" / "backend").mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text(CONFIG)
    (tmp_path / MCP_CONFIG).write_text(json.dumps({"mcpServers": {"atlassian": {"env": {
        "JIRA_URL": jira.url, "JIRA_USERNAME": "u", "JIRA_API_TOKEN": "t"}}}}))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def area_yml(project, commands):
    body = "name: backend\n"
    if commands is not None:
        body += "check_commands:\n" + "".join(f"  - {c!r}\n" for c in commands)
    (project / ".claude" / "dma" / "areas" / "backend" / "area.yml").write_text(body)


def worktree(project, key="T-1"):
    path = project / ".worktrees" / key
    path.mkdir(parents=True)
    (path / "ok.txt").write_text("fine\n")
    return path


@pytest.fixture
def dma(project):
    def run(*args):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
        return subprocess.run([DMA, *args], capture_output=True, text=True, env=env)
    return run


def test_checks_reports_every_command_and_fails_on_any(dma, project):
    area_yml(project, ["test -f ok.txt", "grep -q nope ok.txt", "false"])
    worktree(project)
    result = dma("checks", "T-1", "--area", "backend")
    assert result.returncode == 5
    assert "ok    test -f ok.txt" in result.stdout
    assert "FAIL  grep -q nope ok.txt" in result.stdout
    assert "FAIL  false" in result.stdout, "no short-circuit: every failure is named"


def test_checks_passes_when_all_commands_pass(dma, project):
    area_yml(project, ["test -f ok.txt"])
    worktree(project)
    result = dma("checks", "T-1", "--area", "backend")
    assert result.returncode == 0, result.stdout + result.stderr


def test_checks_area_only_runs_against_the_project_root(dma, project):
    """Sentinel's migrate pass and a human verify an area's checks without a
    task; the commands run where the config lives."""
    area_yml(project, ["test -f ok.txt"])
    (project / "ok.txt").write_text("")
    assert dma("checks", "--area", "backend").returncode == 0
    (project / "ok.txt").unlink()
    result = dma("checks", "--area", "backend")
    assert result.returncode == 5
    assert "test -f ok.txt" in result.stdout + result.stderr


def test_checks_area_only_runs_in_the_area_s_workspace(dma, project):
    """An area in a nested clone writes its commands relative to that clone;
    run from the project root they would miss their files and a `!` check
    would pass on the error."""
    area = project / ".claude" / "dma" / "areas" / "backend" / "area.yml"
    area.write_text("name: backend\nworkspace:\n  path: apps/backend\ncheck_commands:\n  - 'test -f here.txt'\n")
    (project / "apps" / "backend").mkdir(parents=True)
    (project / "apps" / "backend" / "here.txt").write_text("")
    assert dma("checks", "--area", "backend").returncode == 0
    (project / "apps" / "backend" / "here.txt").unlink()
    assert dma("checks", "--area", "backend").returncode == 5


def test_a_one_area_project_keeps_its_checks_at_the_top_of_config(dma, project):
    """No `areas/` directory: the project is one area and `check_commands`
    lives in config.yml; `--area -` is how the CLI spells "no area"."""
    import shutil
    shutil.rmtree(project / ".claude" / "dma" / "areas")
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text() + "check_commands:\n  - 'test -f ok.txt'\n")
    (project / "ok.txt").write_text("")
    assert dma("checks", "--area", "-").returncode == 0
    (project / "ok.txt").unlink()
    assert dma("checks", "--area", "-").returncode == 5


def test_checks_with_none_declared_is_a_no_op(dma, project):
    area_yml(project, None)
    worktree(project)
    result = dma("checks", "T-1", "--area", "backend")
    assert result.returncode == 0
    assert "no check_commands" in result.stdout


def test_handoff_is_refused_while_a_check_fails(dma, project, jira):
    area_yml(project, ["grep -q nope ok.txt"])
    worktree(project)
    result = dma("issue", "handoff", "T-1", "review", "done")
    assert result.returncode == 5
    assert "CHECKS_FAILED T-1" in result.stderr
    assert jira.writes() == [], "refused before any tracker write"
    assert jira.status_of("T-1") == "In Progress"


def test_handoff_proceeds_when_checks_pass(dma, project, jira):
    area_yml(project, ["test -f ok.txt"])
    worktree(project)
    result = dma("issue", "handoff", "T-1", "review", "done")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"


def test_handoff_to_team_lead_is_never_gated(dma, project, jira):
    area_yml(project, ["false"])
    worktree(project)
    result = dma("issue", "handoff", "T-1", "team-lead", "the check cannot pass here")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "On Hold"


def test_handoff_without_a_worktree_is_not_gated(dma, project, jira):
    area_yml(project, ["false"])
    result = dma("issue", "handoff", "T-1", "review", "done")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"


def test_handoff_from_the_review_stage_is_not_gated(dma, project, jira):
    area_yml(project, ["false"])
    worktree(project)
    jira.issues["T-1"]["labels"] = ["area:backend", "agent:review"]
    result = dma("issue", "handoff", "T-1", "awaiting_merge", "approved")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Awaiting Merge"

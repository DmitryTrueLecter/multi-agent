"""Tests for `dma review` — the review stage's report and resolve commands.

The stage's promise: a role's report changes nothing but a comment; the
decision is a rule applied once by resolve — every PASS opens the PR and parks
the task, any BOUNCE is one handoff to dev carrying every section, the last
allowed round goes to team-lead, and a missing report blocks the decision
without a tracker write. Offline against the Jira and Bitbucket fakes, with a
real git remote so the approved tip is a real one.

Run:  .venv/bin/pytest scripts/test_review.py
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
vcs:
  dev_branch: dev
  branch_prefix: "ai/"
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
stages:
  review:
    roles: [spec_tests, code]
    max_rounds: 2
"""
TRANSITION_STATUS = {"11": "To Do", "21": "In Progress", "3": "QA", "6": "Code Review",
                     "2": "On Hold", "5": "Awaiting Merge", "7": "Awaiting Ops", "41": "Done"}
GIT_ENV = {
    "GIT_CONFIG_COUNT": "4",
    "GIT_CONFIG_KEY_0": "commit.gpgsign", "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "user.email", "GIT_CONFIG_VALUE_1": "test@test",
    "GIT_CONFIG_KEY_2": "user.name", "GIT_CONFIG_VALUE_2": "test",
    "GIT_CONFIG_KEY_3": "init.defaultBranch", "GIT_CONFIG_VALUE_3": "dev",
}


@pytest.fixture(autouse=True)
def git_env(monkeypatch):
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert result.returncode == 0, f"git {' '.join(args)}: {result.stderr}"
    return result.stdout.strip()


@pytest.fixture
def jira():
    fake = fakes.FakeJira()
    fake.transition_status = dict(TRANSITION_STATUS)
    fake.add_issue("T-1", "In Progress", labels=["area:backend", "agent:review"])
    yield fake
    fake.shutdown()


@pytest.fixture
def bb():
    fake = fakes.FakeBitbucket()
    yield fake
    fake.shutdown()


@pytest.fixture
def project(tmp_path, jira, bb, monkeypatch):
    """A clone whose remote path contains the Bitbucket host, so pushes work and
    the VCS backend routes to the fake."""
    bare = tmp_path / "bitbucket.org" / "testws" / "testrepo.git"
    bare.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    checkout = tmp_path / "project"
    subprocess.run(["git", "clone", "-q", str(bare), str(checkout)], check=True, capture_output=True)
    (checkout / ".claude" / "dma").mkdir(parents=True)
    (checkout / ".claude" / "dma" / "config.yml").write_text(CONFIG)
    (checkout / MCP_CONFIG).write_text(json.dumps({"mcpServers": {"atlassian": {"env": {
        "JIRA_URL": jira.url, "JIRA_USERNAME": "u", "JIRA_API_TOKEN": "t",
        "BITBUCKET_URL": bb.url, "BITBUCKET_USERNAME": "bu", "BITBUCKET_APP_PASSWORD": "bp"}}}}))
    git(checkout, "checkout", "-q", "-b", "dev")
    (checkout / "file.txt").write_text("x")
    git(checkout, "add", "file.txt")
    git(checkout, "commit", "-q", "-m", "init")
    git(checkout, "push", "-q", "origin", "dev")
    # The task worktree dev left behind, pushed.
    worktree = checkout / ".worktrees" / "T-1"
    git(checkout, "worktree", "add", "-q", "-b", "ai/T-1", str(worktree), "dev")
    (worktree / "work.txt").write_text("done")
    git(worktree, "add", "work.txt")
    git(worktree, "commit", "-q", "-m", "T-1 work")
    git(worktree, "push", "-q", "origin", "ai/T-1")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(checkout))
    return checkout


@pytest.fixture
def dma(project):
    def run(*args, stdin=None):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
        return subprocess.run([DMA, *args], input=stdin, capture_output=True, text=True, env=env)
    return run


def report(dma, project, role, verdict, body):
    path = project / f".dma-{role}.md"
    path.write_text(body)
    return dma("review", "report", "T-1", "--role", role, "--verdict", verdict, "--body-file", str(path))


# ------------------------------------------------------------------ report

def test_report_posts_a_machine_readable_header_and_nothing_else(dma, project, jira):
    result = report(dma, project, "spec_tests", "pass", "## Coverage\nall good")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1].startswith("🤖 review/spec_tests (backend): verdict=PASS round=1\n\n## Coverage")
    assert jira.status_of("T-1") == "In Progress"
    assert jira.labels_of("T-1") == ["area:backend", "agent:review"]
    assert not (project / ".dma-spec_tests.md").exists(), "the body file is consumed"


def test_report_refuses_an_unknown_role_and_an_empty_body(dma, project, jira):
    assert report(dma, project, "ghost", "pass", "x").returncode == 1
    assert report(dma, project, "code", "pass", "   ").returncode == 1
    assert jira.writes() == []


def test_report_runs_on_the_default_stage_without_a_stages_block(dma, project, jira):
    """`stages.review` only overrides the defaults; the review stage is the
    pipeline whether or not a project writes the block."""
    (project / ".claude" / "dma" / "config.yml").write_text(CONFIG.split("stages:")[0])
    result = report(dma, project, "code", "pass", "x")
    assert result.returncode == 0, result.stderr
    assert "role=code verdict=PASS" in result.stdout


# ------------------------------------------------------------------ resolve

def test_resolve_waits_for_every_role(dma, project, jira):
    report(dma, project, "spec_tests", "pass", "ok")
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 6
    assert "REVIEW_INCOMPLETE T-1" in result.stderr and "code" in result.stderr
    assert jira.status_of("T-1") == "In Progress"


def test_resolve_all_pass_opens_the_pr_and_parks_the_task(dma, project, jira, bb):
    report(dma, project, "spec_tests", "pass", "tests cover the contract")
    report(dma, project, "code", "pass", "no findings")
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 0, result.stderr
    assert len(bb.created) == 1
    assert bb.created[0]["source"]["branch"]["name"] == "ai/T-1"
    assert bb.created[0]["destination"]["branch"]["name"] == "dev"
    assert bb.created[0]["title"].startswith("T-1 ")
    assert "## spec_tests: PASS" in bb.created[0]["description"] and "## code: PASS" in bb.created[0]["description"]
    assert jira.status_of("T-1") == "Awaiting Merge"
    assert jira.labels_of("T-1") == ["area:backend"], "no agent owner while the human merges"
    last = jira.comments_of("T-1")[-1]
    tip = git(project / ".worktrees" / "T-1", "rev-parse", "HEAD")
    assert f"Approved tip: {tip}" in last and last.startswith("🤖 review (backend): handoff → awaiting_merge")


def test_resolve_any_bounce_is_one_handoff_to_dev_with_every_section(dma, project, jira, bb):
    report(dma, project, "spec_tests", "bounce", "- ship() has no test")
    report(dma, project, "code", "pass", "clean")
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 0, result.stderr
    assert bb.created == []
    assert jira.status_of("T-1") == "To Do"
    assert jira.labels_of("T-1") == ["area:backend", "agent:dev"]
    last = jira.comments_of("T-1")[-1]
    assert last.startswith("🤖 review (backend): handoff → dev")
    assert "## spec_tests: BOUNCE" in last and "- ship() has no test" in last and "## code: PASS" in last


def test_rounds_count_from_the_last_bounce_and_the_last_round_goes_to_team_lead(dma, project, jira, bb):
    report(dma, project, "spec_tests", "bounce", "gap")
    report(dma, project, "code", "pass", "clean")
    dma("review", "resolve", "T-1")
    jira.issues["T-1"]["labels"] = ["area:backend", "agent:review"]   # dev fixed, stage claimed again
    result = report(dma, project, "spec_tests", "bounce", "still a gap")
    assert "round=2" in result.stdout
    report(dma, project, "code", "pass", "clean")
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "On Hold"
    assert jira.labels_of("T-1") == ["area:backend", "agent:team-lead", "needs-decision"]
    assert "round 2 of 2" in jira.comments_of("T-1")[-1]


def test_resolve_reads_only_the_newest_report_per_role(dma, project, jira, bb):
    report(dma, project, "code", "bounce", "first look")
    report(dma, project, "code", "pass", "second look, fine")
    report(dma, project, "spec_tests", "pass", "ok")
    dma("review", "resolve", "T-1")
    assert jira.status_of("T-1") == "Awaiting Merge"


def test_resolve_refuses_a_remote_behind_the_reviewed_tip(dma, project, jira, bb):
    worktree = project / ".worktrees" / "T-1"
    (worktree / "late.txt").write_text("unpushed")
    git(worktree, "add", "late.txt")
    git(worktree, "commit", "-q", "-m", "unpushed")
    report(dma, project, "spec_tests", "pass", "ok")
    report(dma, project, "code", "pass", "ok")
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 14
    assert bb.created == []
    assert jira.status_of("T-1") == "To Do" and "agent:dev" in jira.labels_of("T-1")


def test_dev_handoff_defaults_to_review_when_the_stage_is_configured(dma, project, jira):
    jira.issues["T-1"]["labels"] = ["area:backend", "agent:dev"]
    result = dma("issue", "handoff", "T-1")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"
    assert jira.labels_of("T-1") == ["area:backend", "agent:review"]

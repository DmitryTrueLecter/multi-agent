"""Tests for `dma issue` (scripts/issue.py).

Offline: the Jira fake serves payloads recorded off the real API (scripts/fakes.py,
scripts/fixtures/) and applies the writes it receives, so each test asserts both
the calls made and the resulting issue state. Whether the endpoints still exist
and still answer this shape is scripts/test_contract.py.

Run:  .venv/bin/pytest scripts/
"""

import json
import os
import subprocess

import pytest

import fakes
import issue

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DMA = os.path.join(ROOT, "bin", "dma")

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
    fake.add_issue("T-1", "To Do", labels=["area:backend", "agent:dev", "needs-decision"],
                   parent=("E-1", "Epic"),
                   comments=["first comment", "🤖 review (backend): handoff → dev"])
    yield fake
    fake.shutdown()


@pytest.fixture
def project(tmp_path, jira):
    (tmp_path / ".claude" / "dma").mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text(CONFIG)
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"atlassian": {"env": {
        "JIRA_URL": jira.url, "JIRA_USERNAME": "u", "JIRA_API_TOKEN": "t"}}}}))
    return tmp_path


@pytest.fixture
def dma(project):
    def run(*args, stdin=None):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
        return subprocess.run([DMA, "issue", *args], input=stdin, capture_output=True, text=True, env=env)
    return run


# ------------------------------------------------------------------ read

def test_read_prints_the_fields_an_agent_works_from(dma, jira):
    result = dma("read", "T-1")
    assert result.returncode == 0, result.stderr
    assert "title:" in result.stdout
    assert "status: To Do" in result.stdout
    assert "parent: E-1 (group)" in result.stdout
    assert "labels: area:backend, agent:dev, needs-decision" in result.stdout


def test_read_requests_the_parent_field_explicitly(dma, jira):
    """fields=*all omits parent, which silently breaks base-branch selection."""
    dma("read", "T-1")
    assert "parent" in jira.requests[0][1]


def test_read_lists_comments_newest_first(dma):
    out = dma("read", "T-1").stdout
    assert out.index("handoff → dev") < out.index("first comment")


def test_read_lists_the_blockers_and_their_status(dma, jira):
    """The orchestrator must not dispatch a task whose blockers are unfinished."""
    jira.add_issue("T-7", "To Do", blocked_by=[("T-4", "QA"), ("T-3", "Done")])
    out = dma("read", "T-7").stdout
    assert "blocked by: T-4 (QA), T-3 (Done)" in out


def test_read_of_an_unblocked_task_says_so(dma, jira):
    assert "blocked by: -" in dma("read", "T-1").stdout


def test_read_of_a_task_without_a_parent(dma, jira):
    jira.add_issue("T-7", "To Do")
    assert "parent: null" in dma("read", "T-7").stdout


# ------------------------------------------------------------------ claim

def test_claim_transitions_to_in_progress_and_returns_the_issue(dma, jira):
    result = dma("claim", "T-1")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "In Progress"
    assert "CLAIMED T-1" in result.stdout and "labels:" in result.stdout


def test_claim_refused_by_the_workflow_exits_3_without_retrying(dma, jira):
    jira.reject_transitions.add("21")
    result = dma("claim", "T-1")
    assert result.returncode == 3
    assert "CLAIM_FAILED T-1" in result.stdout
    assert [m for (m, p, b) in jira.writes()] == ["POST"], "no retry, no follow-up read"


# ------------------------------------------------------------------ comment

def test_comment_posts_the_body_verbatim(dma, jira):
    result = dma("comment", "T-1", "🤖 dev (backend): progress")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1] == "🤖 dev (backend): progress"


def test_comment_from_stdin_keeps_line_breaks(dma, jira):
    result = dma("comment", "T-1", "-", stdin="line1\nline2\n")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1] == "🤖 dev (backend): line1\nline2"


def test_comment_does_not_change_status_or_labels(dma, jira):
    dma("comment", "T-1", "note")
    assert jira.status_of("T-1") == "To Do"
    assert jira.labels_of("T-1") == ["area:backend", "agent:dev", "needs-decision"]


# ------------------------------------------------------------------ handoff

def test_handoff_defaults_to_the_review_stage(dma, jira):
    result = dma("handoff", "T-1")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"
    assert jira.labels_of("T-1") == ["area:backend", "agent:review"], "area kept, needs-decision dropped"
    assert jira.comments_of("T-1")[-1] == "🤖 dev (backend): handoff → review", "no body, no filler text"


def test_handoff_to_team_lead_adds_needs_decision(dma, jira):
    result = dma("handoff", "T-1", "team-lead", "Epic branch missing on remote.")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "On Hold"
    assert jira.labels_of("T-1") == ["area:backend", "agent:team-lead", "needs-decision"]
    assert jira.comments_of("T-1")[-1].endswith("Epic branch missing on remote.")


def test_handoff_single_argument_that_is_not_a_role_is_the_comment(dma, jira):
    result = dma("handoff", "T-1", "tests added for X")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"
    assert jira.comments_of("T-1")[-1].endswith("tests added for X")


def test_handoff_to_awaiting_merge_leaves_no_agent_owner(dma, jira):
    result = dma("handoff", "T-1", "awaiting_merge", "approved")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Awaiting Merge"
    assert jira.labels_of("T-1") == ["area:backend"]


def test_handoff_body_from_stdin(dma, jira):
    result = dma("handoff", "T-1", "review", "-", stdin="line1\nline2\n")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1].endswith("line1\nline2")


def test_comment_is_prefixed_with_the_assignee_role_and_area(dma, jira):
    """The `🤖 <role> (<area>):` marker is what dev's rejection scan and the
    retrospective key on; one eval run in three forgot it when the charter asked
    for it, so the CLI owns it."""
    result = dma("comment", "T-1", "tests added for X")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1] == "🤖 dev (backend): tests added for X"


def test_comment_role_can_be_overridden_and_an_existing_prefix_is_kept(dma, jira):
    dma("comment", "T-1", "needs a decision", "--role", "team-lead")
    assert jira.comments_of("T-1")[-1] == "🤖 team-lead (backend): needs a decision"
    dma("comment", "T-1", "🤖 user (decline) via PR 1: nope")
    assert jira.comments_of("T-1")[-1] == "🤖 user (decline) via PR 1: nope"


def test_comment_and_handoff_bodies_can_come_from_a_file(dma, jira, project):
    """A heredoc makes the command multi-line, and a multi-line `dma` call is not
    the simple command the sandbox exclusion matches: bodies come from a file."""
    body = project / ".dma" / "T-1-handoff.md"
    body.parent.mkdir()
    body.write_text("line1\n\n| a | b |\n|---|---|\n")
    result = dma("comment", "T-1", f"@{body}")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1].endswith("| a | b |\n|---|---|")
    result = dma("handoff", "T-1", "team-lead", f"@{body}")
    assert result.returncode == 0, result.stderr
    assert jira.comments_of("T-1")[-1].endswith("|---|---|")


def test_handoff_to_an_unknown_target_changes_nothing(dma, jira):
    result = dma("handoff", "T-1", "nowhere", "x")
    assert result.returncode == 1
    assert jira.writes() == []


def test_handoff_resolves_the_transition_from_the_status_name_when_none_is_pinned(dma, jira, project):
    """`tasks.jira.transitions` is an override: without it the CLI asks Jira
    which transitions the issue offers and takes the one leading to the status
    name — the bootstrap skill is no longer a prerequisite."""
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text().split("  jira:")[0])
    result = dma("handoff", "T-1", "review", "x")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"
    assert any(m == "GET" and p.endswith("/issue/T-1/transitions") for m, p, _ in jira.requests)


def test_handoff_to_a_status_the_issue_cannot_reach_writes_nothing(dma, jira, project):
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text().split("  jira:")[0])
    jira.add_issue("T-2", "Code Review", labels=["agent:review"])   # the status exists in the project …
    jira.transition_status = {"21": "In Progress"}        # … but T-1's current status offers no way there
    result = dma("handoff", "T-1", "review", "x")
    assert result.returncode == 1
    assert 'no transition to "Code Review"' in result.stderr
    assert jira.labels_of("T-1") == ["area:backend", "agent:dev", "needs-decision"], "labels untouched"


def test_statuses_and_branch_prefix_have_defaults(dma, jira, project):
    """A minimal config names the provider, the project and the dev branch; the
    status names and the branch prefix are the plugin's defaults."""
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text("schema_version: 2\ntasks:\n  provider: jira\n  project_key: T\nvcs:\n  dev_branch: main\n")
    result = dma("handoff", "T-1", "review", "x")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-1") == "Code Review"
    assert issue.with_defaults({})["vcs"]["branch_prefix"] == "ai/"


# ------------------------------------------------------------------ environment

def test_a_linear_project_without_a_key_says_where_to_put_one(dma, jira, project):
    """Linear is supported now; what it needs is a key, and the message names the
    three places the CLI looks for it."""
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text().replace("provider: jira", "provider: linear")
                      + "\n  team_key: T\n")
    result = dma("read", "T-1")
    assert result.returncode == 1
    assert "LINEAR_API_KEY" in result.stderr
    assert jira.requests == []


def test_an_unknown_provider_exits_2_so_the_agent_falls_back(dma, jira, project):
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text().replace("provider: jira", "provider: youtrack"))
    result = dma("read", "T-1")
    assert result.returncode == 2
    assert "youtrack" in result.stderr and jira.requests == []


def test_missing_credentials_names_the_variables(dma, project):
    (project / ".mcp.json").unlink()
    result = dma("read", "T-1")
    assert result.returncode == 1
    assert "JIRA_URL" in result.stderr


def test_missing_config_names_the_path(dma, project):
    (project / ".claude" / "dma" / "config.yml").unlink()
    result = dma("read", "T-1")
    assert result.returncode == 1
    assert "config not found" in result.stderr


# ------------------------------------------------------------------ claim from a queue

def test_claim_by_role_takes_the_task_and_names_role_and_area(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["area:backend", "agent:dev"])
    result = dma("claim", "--role", "dev")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-5") == "In Progress"
    assert "CLAIMED T-5" in result.stdout
    assert "role: dev" in result.stdout and "area: backend" in result.stdout


def test_claim_by_role_skips_a_blocked_task(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["agent:dev"], blocked_by=[("T-4", "In Progress")])
    jira.add_issue("T-6", "To Do", labels=["agent:dev"])
    result = dma("claim", "--role", "dev")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-5") == "To Do", "a task with an unfinished blocker must not be claimed"
    assert jira.status_of("T-6") == "In Progress"


def test_claim_by_role_accepts_a_task_whose_blockers_are_done(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["agent:dev"], blocked_by=[("T-4", "Done")])
    result = dma("claim", "--role", "dev")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-5") == "In Progress"


def test_claim_any_respects_the_queue_priority(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["agent:dev"])
    jira.add_issue("T-6", "On Hold", labels=["agent:team-lead"])
    result = dma("claim", "--any")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-6") == "In Progress", "on_hold team-lead outranks a to_do dev task"
    assert jira.status_of("T-5") == "To Do"


def test_claim_by_role_moves_on_when_another_runner_wins_the_race(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["agent:dev"])
    jira.add_issue("T-6", "To Do", labels=["agent:dev"])
    original = jira.issue_payload
    lost = {"done": False}

    def steal(key):                     # the first candidate is claimed elsewhere mid-flight
        if key == "T-5" and not lost["done"]:
            lost["done"] = True
            jira.reject_transitions.add("21")
        elif key == "T-6":
            jira.reject_transitions.discard("21")
        return original(key)

    jira.issue_payload = steal
    result = dma("claim", "--role", "dev")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-6") == "In Progress"


def test_claim_by_role_filtered_to_one_area(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["area:frontend", "agent:dev"])
    jira.add_issue("T-6", "To Do", labels=["area:backend", "agent:dev"])
    result = dma("claim", "--role", "backend/dev")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-6") == "In Progress" and jira.status_of("T-5") == "To Do"


def test_claim_of_a_group_queue_picks_the_epic(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "Code Review", labels=["agent:team-lead"])          # Task, older
    jira.add_issue("T-8", "Code Review", labels=["agent:team-lead"], kind="Epic")
    result = dma("claim", "--role", "team-lead")
    assert result.returncode == 0, result.stderr
    assert jira.status_of("T-8") == "In Progress", "the group queue is issuetype = Epic"
    assert jira.status_of("T-5") == "Code Review", "the Task in the same status belongs to the review stage"


def test_claim_with_an_empty_queue_exits_4(dma, jira):
    jira.issues.clear()
    result = dma("claim", "--role", "devops")
    assert result.returncode == 4
    assert "nothing to claim" in result.stdout


def test_claim_reports_the_blocked_task_it_skipped(dma, jira):
    jira.issues.clear()             # the queue tests start from an empty board
    jira.add_issue("T-5", "To Do", labels=["agent:dev"], blocked_by=[("T-4", "QA")])
    result = dma("claim", "--role", "dev")
    assert result.returncode == 4
    assert "T-5 blocked by T-4" in result.stdout


def test_claim_with_an_unknown_role_is_refused(dma, jira):
    jira.issues.clear()
    result = dma("claim", "--role", "designer")
    assert result.returncode == 1
    assert "unknown role" in result.stderr


def test_review_queue_never_picks_a_group(dma, jira):
    """`code_review` is shared: Epics belong to team-lead, Tasks to the review stage."""
    jira.issues.clear()
    jira.add_issue("T-8", "Code Review", labels=["agent:review"], kind="Epic")
    result = dma("claim", "--role", "review")
    assert result.returncode == 4
    assert jira.status_of("T-8") == "Code Review"


def test_claim_by_area_looks_past_the_first_page_of_the_queue(dma, jira):
    """The area filter belongs in the query: a busy queue returns one page, and
    the area's task can sit past its end."""
    jira.issues.clear()
    for n in range(60):
        jira.add_issue(f"T-{100 + n}", "To Do", labels=["area:frontend", "agent:dev"])
    jira.add_issue("T-999", "To Do", labels=["area:backend", "agent:dev"])

    result = dma("claim", "--role", "backend/dev")
    assert result.returncode == 0, result.stdout + result.stderr
    assert jira.status_of("T-999") == "In Progress"


# ------------------------------------------------------------------ create

def test_create_makes_a_task_in_the_starting_queue_of_its_role(dma, jira):
    result = dma("create", "task", "Do the thing", "--labels", "area:api,agent:review")
    assert result.returncode == 0, result.stderr
    key = result.stdout.split()[1]
    assert jira.labels_of(key) == ["area:api", "agent:review"]
    assert jira.status_of(key) == "Code Review", "agent:review starts in the review stage, not to_do"


def test_create_moves_the_issue_out_of_the_workflow_default(dma, jira):
    """A project's create-time status is whatever its workflow says — this one
    starts new issues in On Hold — so `to_do` still has to be applied."""
    result = dma("create", "task", "Do the thing")
    assert result.returncode == 0, result.stderr
    assert jira.status_of(result.stdout.split()[1]) == "To Do"


def test_create_takes_an_explicit_state_over_the_role_default(dma, jira):
    result = dma("create", "task", "Blocked thing", "--labels", "agent:dev", "--state", "on_hold")
    assert result.returncode == 0, result.stderr
    assert jira.status_of(result.stdout.split()[1]) == "On Hold"


def test_create_refuses_a_state_the_workflow_does_not_have(dma, jira):
    result = dma("create", "task", "Thing", "--state", "shipped")
    assert result.returncode == 1
    assert "not in tasks.workflow.statuses" in result.stderr
    assert jira.writes() == [], "nothing is created when the state is wrong"


def test_create_links_a_task_to_its_group(dma, jira):
    result = dma("create", "task", "Child", "--parent", "T-9")
    assert result.returncode == 0, result.stderr
    key = result.stdout.split()[1]
    assert jira.issues[key]["parent"] == ("T-9", "Epic")


def test_create_records_what_the_new_issue_blocks(dma, jira):
    result = dma("create", "task", "First", "--blocks", "T-2,T-3")
    assert result.returncode == 0, result.stderr
    key = result.stdout.split()[1]
    posted = [(l["type"]["name"], l["inwardIssue"]["key"], l["outwardIssue"]["key"]) for l in jira.links]
    assert posted == [("Blocks", key, "T-2"), ("Blocks", key, "T-3")], \
        "in a Blocks link the inward issue is the blocker — verified against a live tracker"


def test_link_adds_blocks_both_ways_after_creation(dma, jira):
    jira.add_issue("T-2", "To Do")
    jira.add_issue("T-3", "To Do")
    result = dma("link", "T-2", "--blocks", "T-3", "--blocked-by", "T-1")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["LINKED T-2 blocks T-3", "LINKED T-1 blocks T-2"]
    posted = [(l["inwardIssue"]["key"], l["outwardIssue"]["key"]) for l in jira.links]
    assert posted == [("T-2", "T-3"), ("T-1", "T-2")]


def test_link_writes_nothing_when_an_issue_is_missing(dma, jira):
    result = dma("link", "T-1", "--blocks", "T-404")
    assert result.returncode != 0
    assert jira.links == []


def test_link_refuses_a_self_link_and_no_option(dma, jira):
    assert dma("link", "T-1", "--blocks", "T-1").returncode == 1
    assert dma("link", "T-1").returncode == 1
    assert jira.links == []


def test_create_of_a_group_uses_the_group_issue_type(dma, jira):
    result = dma("create", "group", "Big thing")
    assert result.returncode == 0, result.stderr
    assert jira.issues[result.stdout.split()[1]]["kind"] == "Epic"


# ------------------------------------------------------------------ label

def test_label_adds_and_removes_without_touching_status(dma, jira):
    result = dma("label", "T-1", "--add", "blocked", "--remove", "needs-decision")
    assert result.returncode == 0, result.stderr
    assert jira.labels_of("T-1") == ["area:backend", "agent:dev", "blocked"]
    assert jira.status_of("T-1") == "To Do", "labels only"


def test_label_keeps_the_labels_it_was_not_asked_about(dma, jira):
    dma("label", "T-1", "--add", "extra")
    assert "area:backend" in jira.labels_of("T-1") and "agent:dev" in jira.labels_of("T-1")


def test_label_adding_one_that_is_already_there_changes_nothing(dma, jira):
    before = list(jira.labels_of("T-1"))
    dma("label", "T-1", "--add", "agent:dev")
    assert jira.labels_of("T-1") == before


def test_label_with_no_arguments_is_refused(dma, jira):
    result = dma("label", "T-1")
    assert result.returncode == 1
    assert jira.writes() == []

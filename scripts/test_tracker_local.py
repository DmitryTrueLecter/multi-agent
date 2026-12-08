"""Tests for the local board (scripts/tracker.py → LocalTracker).

No server to fake: the backend's state is the folder, so each test asserts on
the files as well as on what the backend answers. The CLI tests run `dma issue`
against a project whose config says `provider: local`.

Run:  .venv/bin/pytest scripts/
"""

import multiprocessing
import os
import subprocess

import pytest

import issue
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DMA = os.path.join(ROOT, "bin", "dma")

CONFIG = """
schema_version: 2
vcs:
  dev_branch: dev
tasks:
  provider: local
  project_key: LOC
"""


def make(tmp_path):
    config = issue.with_defaults({"tasks": {"provider": "local", "project_key": "LOC"}})
    return tracker.LocalTracker(config, root=str(tmp_path / "tasks"))


@pytest.fixture
def board(tmp_path):
    return make(tmp_path)


def path_of(board, status_key, key):
    return os.path.join(board.root, status_key, key + ".md")


# ------------------------------------------------------------------ layout

def test_opening_lays_out_one_folder_per_status_and_ignores_itself(board):
    for status_key in issue.STATUS_DEFAULTS:
        if status_key != "awaiting_sign":
            assert os.path.isdir(os.path.join(board.root, status_key))
    assert not os.path.exists(os.path.join(board.root, "awaiting_sign")), "only with vcs.human_prs"
    with open(os.path.join(board.root, ".gitignore")) as f:
        assert f.read() == "*\n"


def test_awaiting_sign_folder_comes_with_human_prs(tmp_path):
    config = issue.with_defaults({"tasks": {"provider": "local", "project_key": "LOC"},
                                  "vcs": {"human_prs": ["main"]}})
    backend = tracker.LocalTracker(config, root=str(tmp_path / "tasks"))
    assert os.path.isdir(os.path.join(backend.root, "awaiting_sign"))


def test_a_move_into_a_status_without_a_folder_makes_it(board):
    key = board.create("task", "One")
    board.set_status(key, "awaiting_sign")
    assert board.read(key)["status"] == "Awaiting Sign"


def test_an_existing_gitignore_is_left_alone(tmp_path):
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / ".gitignore").write_text(".lock\n")
    make(tmp_path)
    assert (tmp_path / "tasks" / ".gitignore").read_text() == ".lock\n"


def test_factory_opens_the_local_backend(tmp_path, monkeypatch):
    monkeypatch.setattr(issue, "PROJECT_DIR", str(tmp_path))
    backend = tracker.open_tracker(issue.with_defaults({"tasks": {"provider": "local", "project_key": "LOC"}}))
    assert isinstance(backend, tracker.LocalTracker)
    assert backend.root == str(tmp_path / ".claude" / "dma" / "tasks")


def test_project_key_is_required(tmp_path):
    config = issue.with_defaults({"tasks": {"provider": "local"}})
    with pytest.raises(tracker.TrackerError, match="project_key"):
        tracker.LocalTracker(config, root=str(tmp_path / "tasks"))


# ------------------------------------------------------------------ create / read

def test_create_writes_the_file_in_the_status_folder(board):
    key = board.create("task", "Add export", "Do the thing.", ["area:api", "agent:dev"])
    assert key == "LOC-1"
    text = open(path_of(board, "to_do", key)).read()
    assert text.startswith("---\ntitle: Add export\nkind: task\nlabels: ['area:api', 'agent:dev']\n")
    assert "Do the thing." in text


def test_read_answers_the_shared_shape(board):
    group = board.create("group", "Export epic")
    key = board.create("task", "Add export", "Body.", ["area:api"], parent=group, state_key="on_hold")
    data = board.read(key)
    assert data == {"key": key, "title": "Add export", "status": "On Hold", "labels": ["area:api"],
                    "parent": {"key": group, "type": "group"}, "description": "Body.",
                    "blockers": [], "comments": []}


def test_create_refuses_a_task_as_parent_and_issues_nothing(board):
    parent = board.create("task", "Parent")
    with pytest.raises(tracker.TrackerError, match=f"parent {parent} is a task, not a group"):
        board.create("task", "Child", parent=parent)
    assert [r["key"] for r in board.search()] == [parent]


def test_a_hand_edited_task_parent_reads_as_task(board):
    parent = board.create("task", "Parent")
    with open(path_of(board, "to_do", "LOC-2"), "w") as f:
        f.write(f"---\ntitle: Child\nparent: {parent}\n---\n")
    assert board.read("LOC-2")["parent"] == {"key": parent, "type": "task"}


def test_a_parent_gone_from_the_board_is_an_error(board):
    group = board.create("group", "Epic")
    child = board.create("task", "Child", parent=group)
    os.remove(path_of(board, "to_do", group))
    with pytest.raises(tracker.TrackerError, match=f"{child} names parent {group}, which is not on the board"):
        board.read(child)


def test_create_refuses_a_missing_parent_and_issues_nothing(board):
    with pytest.raises(tracker.TrackerError, match="LOC-9 not found"):
        board.create("task", "Orphan", parent="LOC-9")
    assert board.search() == []


def test_keys_are_not_reused_after_a_delete(board):
    first = board.create("task", "One")
    os.remove(path_of(board, "to_do", first))
    assert board.create("task", "Two") == "LOC-2"


def test_a_hand_made_issue_counts_toward_the_next_key(board):
    with open(path_of(board, "to_do", "LOC-41"), "w") as f:
        f.write("# Written by hand\n\nsome notes\n")
    assert board.create("task", "Next") == "LOC-42"
    data = board.read("LOC-41")
    assert data["title"] == "Written by hand"
    assert data["labels"] == [] and data["parent"] is None


def test_unknown_key_and_path_like_key_are_refused(board):
    with pytest.raises(tracker.TrackerError, match="not found"):
        board.read("LOC-5")
    with pytest.raises(tracker.TrackerError, match="not an issue key"):
        board.read("../config")


def test_an_issue_copied_into_two_folders_is_reported_not_guessed(board):
    key = board.create("task", "One")
    with open(path_of(board, "to_do", key)) as src, open(path_of(board, "done", key), "w") as dst:
        dst.write(src.read())
    with pytest.raises(tracker.TrackerError, match="more than one status folder: to_do, done"):
        board.read(key)


def test_broken_front_matter_names_the_file(board):
    with open(path_of(board, "to_do", "LOC-3"), "w") as f:
        f.write("---\ntitle: [unclosed\n---\n")
    with pytest.raises(tracker.TrackerError, match="LOC-3.md: the front matter is not valid YAML"):
        board.read("LOC-3")


# ------------------------------------------------------------------ writes

def test_set_status_moves_the_file(board):
    key = board.create("task", "One")
    board.set_status(key, "code_review")
    assert not os.path.exists(path_of(board, "to_do", key))
    assert os.path.exists(path_of(board, "code_review", key))
    assert board.read(key)["status"] == "Code Review"


def test_a_file_moved_by_hand_is_a_transition(board):
    key = board.create("task", "One")
    os.rename(path_of(board, "to_do", key), path_of(board, "on_hold", key))
    assert board.read(key)["status"] == "On Hold"


def test_validate_status_refuses_an_unknown_key(board):
    with pytest.raises(tracker.TrackerError, match="'qa' is not in tasks.workflow.statuses"):
        board.validate_status("qa")


def test_labels_are_replaced_and_the_rest_kept(board):
    key = board.create("task", "One", "Body.", ["a"])
    board.add_comment(key, "kept")
    board.set_labels(key, ["b", "c"])
    data = board.read(key)
    assert data["labels"] == ["b", "c"]
    assert data["description"] == "Body."
    assert [c["body"] for c in data["comments"]] == ["kept"]


def test_comments_come_back_newest_first(board):
    key = board.create("task", "One", "Body.")
    board.add_comment(key, "first")
    board.add_comment(key, "second\n\nwith a paragraph")
    comments = board.comments(key)
    assert [c["body"] for c in comments] == ["second\n\nwith a paragraph", "first"]
    assert comments[0]["author"] == "dma" and comments[0]["created"].endswith("Z")
    assert board.read(key)["description"] == "Body."


def test_a_body_that_looks_like_a_marker_does_not_split(board):
    marker = "<!-- dma:comment created=2026-01-01T00:00:00Z author=x -->"
    key = board.create("task", "One", f"before\n{marker}\nafter")
    board.add_comment(key, f"quoted:\n{marker}\nend")
    data = board.read(key)
    assert data["description"] == f"before\n {marker}\nafter"
    assert len(data["comments"]) == 1
    assert data["comments"][0]["body"] == f"quoted:\n {marker}\nend"


def test_blocks_show_up_as_blockers_on_the_other_side(board):
    blocked = board.create("task", "Later")
    blocker = board.create("task", "First")
    board.add_blocks(blocker, [blocked])
    board.add_blocks(blocker, [blocked])             # idempotent
    assert board.read(blocked)["blockers"] == [{"key": blocker, "status": "To Do"}]
    board.set_status(blocker, "done")
    assert board.read(blocked)["blockers"] == [{"key": blocker, "status": "Done"}]
    assert board.read(blocker)["blockers"] == []


def test_add_blocks_refuses_a_missing_issue_and_writes_nothing(board):
    key = board.create("task", "One")
    with pytest.raises(tracker.TrackerError):
        board.add_blocks(key, ["LOC-77"])
    assert "blocks" not in open(path_of(board, "to_do", key)).read()


# ------------------------------------------------------------------ search

def test_search_filters(board):
    group = board.create("group", "Epic", labels=["agent:team-lead"])
    a = board.create("task", "A", labels=["agent:dev", "area:api"], parent=group)
    b = board.create("task", "B", labels=["agent:dev", "area:web"], parent=group, state_key="code_review")
    c = board.create("task", "C", labels=["agent:dev", "area:api"])
    keys = lambda rows: [r["key"] for r in rows]

    assert keys(board.search(status="To Do", oldest_first=True)) == [group, a, c]
    assert keys(board.search(status_not="To Do")) == [b]
    assert keys(board.search(labels=["agent:dev", "area:api"], oldest_first=True)) == [a, c]
    assert keys(board.search(label="area:web")) == [b]
    assert keys(board.search(parent=group, exclude_key=a)) == [b]
    assert keys(board.search(kind="group")) == [group]
    assert keys(board.search(kind="task", oldest_first=True)) == [a, b, c]
    assert board.search(status="No Such Status") == []
    assert board.search(parent=group, oldest_first=True)[0] == {
        "key": a, "title": "A", "status": "To Do", "labels": ["agent:dev", "area:api"], "parent": group}


def test_search_orders_by_number_not_by_string(board):
    for name in ("LOC-9", "LOC-10", "LOC-100"):
        with open(path_of(board, "to_do", name), "w") as f:
            f.write(f"---\ntitle: {name}\n---\n")
    assert [r["key"] for r in board.search(oldest_first=True)] == ["LOC-9", "LOC-10", "LOC-100"]
    assert [r["key"] for r in board.search()] == ["LOC-100", "LOC-10", "LOC-9"]


def test_stray_files_are_not_issues(board):
    for name in ("README.md", "notes.txt", "LOC-1.md.swp"):
        open(os.path.join(board.root, "to_do", name), "w").close()
    assert board.search() == []


# ------------------------------------------------------------------ claim

def test_claim_moves_to_in_progress_and_refuses_the_second(board):
    key = board.create("task", "One")
    assert board.claim(key) == (True, "")
    assert board.read(key)["status"] == "In Progress"
    assert board.claim(key) == (False, "already In Progress")


def test_claim_of_a_missing_issue_is_a_refusal_not_a_crash(board):
    claimed, reason = board.claim("LOC-404")
    assert not claimed and "not found" in reason


def _race(root, key, barrier, results):
    backend = tracker.LocalTracker(
        issue.with_defaults({"tasks": {"provider": "local", "project_key": "LOC"}}), root=root)
    barrier.wait()
    results.put(backend.claim(key)[0])


def _create_many(root, barrier, results):
    backend = tracker.LocalTracker(
        issue.with_defaults({"tasks": {"provider": "local", "project_key": "LOC"}}), root=root)
    barrier.wait()
    results.put([backend.create("task", "t") for _ in range(5)])


def test_of_many_racing_runners_exactly_one_claims(board):
    key = board.create("task", "Contended")
    runners = 8
    barrier, results = multiprocessing.Barrier(runners), multiprocessing.Queue()
    procs = [multiprocessing.Process(target=_race, args=(board.root, key, barrier, results))
             for _ in range(runners)]
    for p in procs:
        p.start()
    outcomes = [results.get(timeout=30) for _ in procs]
    for p in procs:
        p.join()
    assert outcomes.count(True) == 1


def test_racing_creates_never_share_a_key(board):
    runners = 6
    barrier, results = multiprocessing.Barrier(runners), multiprocessing.Queue()
    procs = [multiprocessing.Process(target=_create_many, args=(board.root, barrier, results))
             for _ in range(runners)]
    for p in procs:
        p.start()
    keys = [k for _ in procs for k in results.get(timeout=30)]
    for p in procs:
        p.join()
    assert len(keys) == len(set(keys)) == runners * 5
    assert len(board.search()) == runners * 5


# ------------------------------------------------------------------ through the CLI

@pytest.fixture
def project(tmp_path):
    (tmp_path / ".claude" / "dma").mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text(CONFIG)
    return tmp_path


@pytest.fixture
def dma(project):
    def run(*args):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
        return subprocess.run([DMA, "issue", *args], capture_output=True, text=True, env=env)
    return run


def test_cli_create_claim_handoff_round_trip(dma, project):
    tasks = project / ".claude" / "dma" / "tasks"

    made = dma("create", "task", "Add export", "--labels", "agent:dev,area:api", "--description", "Body.")
    assert made.returncode == 0, made.stderr
    assert "CREATED LOC-1" in made.stdout
    assert (tasks / "to_do" / "LOC-1.md").exists()

    claimed = dma("claim", "--role", "dev")
    assert claimed.returncode == 0, claimed.stderr
    assert "CLAIMED LOC-1" in claimed.stdout
    assert (tasks / "in_progress" / "LOC-1.md").exists()

    again = dma("claim", "LOC-1")
    assert again.returncode == 3 and "CLAIM_FAILED LOC-1" in again.stdout

    handed = dma("handoff", "LOC-1", "review", "ready for review")
    assert handed.returncode == 0, handed.stderr
    assert "status: In Progress → Code Review" in handed.stdout
    assert (tasks / "code_review" / "LOC-1.md").exists()

    read = dma("read", "LOC-1")
    assert "labels: area:api, agent:review" in read.stdout
    assert "🤖 dev (api): handoff → review\n\nready for review" in read.stdout


def test_cli_claim_skips_a_blocked_task(dma, project):
    assert dma("create", "task", "Second", "--labels", "agent:dev").returncode == 0
    assert dma("create", "task", "First", "--labels", "agent:dev", "--blocks", "LOC-1").returncode == 0
    claimed = dma("claim", "--role", "dev")
    assert "skipped" not in claimed.stdout
    assert "CLAIMED LOC-2" in claimed.stdout
    nothing = dma("claim", "--role", "dev")
    assert nothing.returncode == 4
    assert "skipped: LOC-1 blocked by LOC-2 (In Progress)" in nothing.stdout


def test_cli_link_after_creation_holds_the_blocked_task(dma, project):
    """The blocker is created first, so `create --blocks` cannot name the
    issue it blocks; `link` adds it once both exist."""
    assert dma("create", "task", "First", "--labels", "agent:dev").returncode == 0
    assert dma("create", "task", "Second", "--labels", "agent:dev").returncode == 0
    linked = dma("link", "LOC-2", "--blocked-by", "LOC-1")
    assert linked.returncode == 0, linked.stderr
    assert "LINKED LOC-1 blocks LOC-2" in linked.stdout
    assert "blocked by: LOC-1 (To Do)" in dma("read", "LOC-2").stdout
    assert "CLAIMED LOC-1" in dma("claim", "--role", "dev").stdout
    nothing = dma("claim", "--role", "dev")
    assert nothing.returncode == 4 and "skipped: LOC-2 blocked by LOC-1 (In Progress)" in nothing.stdout


def test_cli_unknown_key_is_an_error_not_a_traceback(dma):
    result = dma("read", "LOC-9")
    assert result.returncode == 1
    assert "LOC-9 not found" in result.stderr and "Traceback" not in result.stderr

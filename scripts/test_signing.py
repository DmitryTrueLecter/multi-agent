"""Tests for signing: `vcs.human_prs`, the awaiting_sign park, `dma sign`, and
the `dma pr open` refusal (scripts/signing.py).

The promise: agents never sign and never open a PR into a listed branch; the
human's one `dma sign` turns the approved branch into the same tree with every
commit signed, moves the issue on, and hands back the link to open the PR. Real git with an SSH
signing key standing in for the human's YubiKey; the local board for the
tracker; the Bitbucket fake for pull requests.

Run:  .venv/bin/pytest scripts/test_signing.py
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
vcs:
  dev_branch: main
  branch_prefix: "ai/"
  human_prs: [main]
tasks:
  provider: local
  project_key: T
stages:
  review:
    roles: [code]
    max_rounds: 2
"""


@pytest.fixture(autouse=True)
def git_env(monkeypatch, tmp_path):
    """The human's setup: signing on by default (as `commit.gpgsign true` in
    ~/.gitconfig), an SSH key standing in for the YubiKey."""
    key = tmp_path / "signing_key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    allowed = tmp_path / "allowed_signers"
    allowed.write_text(f"test@test {(tmp_path / 'signing_key.pub').read_text()}")
    settings = {
        "user.email": "test@test", "user.name": "test", "init.defaultBranch": "main",
        "commit.gpgsign": "true", "gpg.format": "ssh", "user.signingkey": str(key),
        "gpg.ssh.allowedSignersFile": str(allowed),
    }
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(settings)))
    for i, (name, value) in enumerate(settings.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", name)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", value)
    return key


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert result.returncode == 0, f"git {' '.join(args)}: {result.stderr}"
    return result.stdout.strip()


def commit(repo, name, message, sign=False):
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "-c", f"commit.gpgsign={'true' if sign else 'false'}", "commit", "-q", "-m", message)


def signatures(repo, rng):
    return git(repo, "log", "--format=%G?", rng).split()


@pytest.fixture
def bb():
    fake = fakes.FakeBitbucket()
    yield fake
    fake.shutdown()


@pytest.fixture
def project(tmp_path, bb, monkeypatch):
    bare = tmp_path / "bitbucket.org" / "testws" / "testrepo.git"
    bare.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    checkout = tmp_path / "project"
    subprocess.run(["git", "clone", "-q", str(bare), str(checkout)], check=True, capture_output=True)
    (checkout / ".claude" / "dma").mkdir(parents=True)
    (checkout / ".claude" / "dma" / "config.yml").write_text(CONFIG)
    (checkout / MCP_CONFIG).write_text(json.dumps({"mcpServers": {"atlassian": {"env": {
        "BITBUCKET_URL": bb.url, "BITBUCKET_USERNAME": "bu", "BITBUCKET_APP_PASSWORD": "bp"}}}}))
    (checkout / ".gitignore").write_text(".claude/\n.worktrees/\n.mcp.json\n")
    git(checkout, "checkout", "-q", "-b", "main")
    commit(checkout, "base.txt", "init", sign=True)
    git(checkout, "push", "-q", "origin", "main")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(checkout))
    return checkout


@pytest.fixture
def dma(project):
    def run(*args):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
        return subprocess.run([DMA, *args], capture_output=True, text=True, env=env)
    return run


def board(project):
    return project / ".claude" / "dma" / "tasks"


def status_of(project, key):
    found = [p.parent.name for p in board(project).glob(f"*/{key}.md")]
    assert len(found) == 1, found
    return found[0]


@pytest.fixture
def task(project, dma):
    """T-1, reviewed: two unsigned agent commits pushed on ai/T-1, the code role passed."""
    assert dma("issue", "create", "task", "Add export", "--labels", "agent:review",
               "--state", "code_review").returncode == 0
    worktree = project / ".worktrees" / "T-1"
    git(project, "worktree", "add", "-q", "-b", "ai/T-1", str(worktree), "main")
    commit(worktree, "one.txt", "T-1 first")
    commit(worktree, "two.txt", "T-1 second")
    git(worktree, "push", "-q", "origin", "ai/T-1")
    body = project / "report.md"
    body.write_text("no findings")
    assert dma("review", "report", "T-1", "--role", "code", "--verdict", "pass",
               "--body-file", str(body)).returncode == 0
    return worktree


# ------------------------------------------------------------------ the park

def test_approval_into_a_human_branch_parks_instead_of_opening_the_pr(dma, project, task, bb):
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 0, result.stderr
    assert "→ awaiting_sign (PR into main is the human's: dma sign T-1, then open it)" in result.stdout
    assert bb.created == []
    assert status_of(project, "T-1") == "awaiting_sign"
    read = dma("issue", "read", "T-1").stdout
    assert "\nlabels: \n" in read, "no agent owner while the human signs"
    assert "A PR into main is the human's: `dma sign T-1` signs ai/T-1" in read


def test_approval_into_an_unlisted_branch_opens_the_pr_as_before(dma, project, task, bb):
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text().replace("human_prs: [main]", "human_prs: [release]"))
    result = dma("review", "resolve", "T-1")
    assert result.returncode == 0, result.stderr
    assert len(bb.created) == 1
    assert status_of(project, "T-1") == "awaiting_merge"


# ------------------------------------------------------------------ dma sign

def test_sign_resigns_every_commit_keeps_the_tree_and_moves_the_task_on(dma, project, task, bb):
    dma("review", "resolve", "T-1")
    tree = git(task, "rev-parse", "HEAD^{tree}")
    old_tip = git(task, "rev-parse", "HEAD")

    result = dma("sign", "T-1")
    assert result.returncode == 0, result.stderr
    assert "SIGNED T-1: 2 commit(s) on ai/T-1 for main" in result.stdout

    assert signatures(task, "origin/main..origin/ai/T-1") == ["G", "G"]
    assert git(task, "rev-parse", "HEAD") == git(task, "rev-parse", "origin/ai/T-1") != old_tip
    assert git(task, "rev-parse", "HEAD^{tree}") == tree
    assert git(task, "log", "--format=%s", "origin/main..HEAD").split("\n") == ["T-1 second", "T-1 first"]
    # the PR is the human's: a link, no PR; the task waits for the merge
    link = "https://bitbucket.org/testws/testrepo/pull-requests/new?source=ai/T-1&dest=main"
    assert f"NEXT open the PR ai/T-1 → main: {link}" in result.stdout
    assert bb.created == []
    assert status_of(project, "T-1") == "awaiting_merge"
    tip = git(task, "rev-parse", "HEAD")
    assert f"🤖 user (sign): signed ai/T-1 at {tip}; the human opens the PR — " in dma("issue", "read", "T-1").stdout


def test_sign_squash_makes_one_signed_commit_with_the_subjects(dma, project, task, bb):
    dma("review", "resolve", "T-1")
    tree = git(task, "rev-parse", "HEAD^{tree}")
    result = dma("sign", "T-1", "--squash")
    assert result.returncode == 0, result.stderr
    assert signatures(task, "origin/main..origin/ai/T-1") == ["G"]
    assert git(task, "rev-parse", "HEAD^{tree}") == tree
    message = git(task, "log", "-1", "--format=%B")
    assert message.startswith("T-1 Add export\n\n- T-1 first\n- T-1 second")


def test_a_failed_signature_changes_and_pushes_nothing(dma, project, task, bb, monkeypatch, tmp_path):
    dma("review", "resolve", "T-1")
    old_tip = git(task, "rev-parse", "HEAD")
    i = int(os.environ["GIT_CONFIG_COUNT"])
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(i + 1))
    monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", "gpg.ssh.program")
    monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", "false")        # the touch never came

    result = dma("sign", "T-1")
    assert result.returncode == 17
    assert "SIGN_FAILED signing did not complete" in result.stderr.splitlines()[-1]
    assert git(task, "rev-parse", "HEAD") == old_tip
    assert git(task, "status", "--porcelain", "--untracked-files=no") == ""
    assert git(task, "ls-remote", "origin", "ai/T-1").split()[0] == old_tip
    assert status_of(project, "T-1") == "awaiting_sign"


def test_sign_refuses_a_worktree_ahead_of_the_remote(dma, project, task):
    dma("review", "resolve", "T-1")
    commit(task, "late.txt", "unpushed")
    result = dma("sign", "T-1")
    assert result.returncode == 17 and "is not at the remote tip" in result.stderr


def test_sign_again_with_nothing_unsigned_changes_nothing(dma, project, task):
    dma("review", "resolve", "T-1")
    assert dma("sign", "T-1").returncode == 0
    tip = git(task, "rev-parse", "HEAD")
    result = dma("sign", "T-1")
    assert result.returncode == 0
    assert "ALREADY_SIGNED ai/T-1 has no unsigned commit over main" in result.stdout
    assert git(task, "rev-parse", "HEAD") == tip and status_of(project, "T-1") == "awaiting_merge"


def test_sign_an_epic_without_a_worktree_resigns_its_merges(dma, project):
    """The epic branch carries agent merges (sync-epic) and task commits; no
    worktree of its own, so a temporary one is used and removed."""
    assert dma("issue", "create", "group", "Export epic", "--state", "awaiting_sign").returncode == 0
    git(project, "checkout", "-q", "-b", "ai/T-1")
    commit(project, "epic1.txt", "T-2 work")
    git(project, "checkout", "-q", "main")
    commit(project, "main2.txt", "main moves", sign=True)
    git(project, "push", "-q", "origin", "main")
    git(project, "checkout", "-q", "ai/T-1")
    git(project, "-c", "commit.gpgsign=false", "merge", "-q", "--no-edit", "main")
    commit(project, "epic2.txt", "T-3 work")
    git(project, "push", "-q", "origin", "ai/T-1")
    git(project, "checkout", "-q", "main")
    tree = git(project, "rev-parse", "ai/T-1^{tree}")

    result = dma("sign", "T-1")
    assert result.returncode == 0, result.stderr
    assert "SIGNED T-1: 3 commit(s)" in result.stdout
    git(project, "fetch", "-q", "origin")
    assert signatures(project, "origin/main..origin/ai/T-1") == ["G", "G", "G"]
    assert git(project, "rev-parse", "origin/ai/T-1^{tree}") == tree
    assert len(git(project, "worktree", "list").splitlines()) == 1, "the temporary worktree is gone"
    assert status_of(project, "T-1") == "awaiting_ops", "an epic waits for the human's word on production"


def test_sign_refuses_an_epic_with_children_not_done(dma, project):
    assert dma("issue", "create", "group", "Export epic", "--state", "awaiting_sign").returncode == 0
    assert dma("issue", "create", "task", "Child", "--parent", "T-1", "--state", "awaiting_merge").returncode == 0
    assert dma("issue", "create", "task", "Merged child", "--parent", "T-1", "--state", "done").returncode == 0
    git(project, "push", "-q", "origin", "main:refs/heads/ai/T-1")
    result = dma("sign", "T-1")
    assert result.returncode == 17
    assert "SIGN_FAILED T-1 has children not done yet: T-2 (Awaiting Merge)" in result.stderr
    assert status_of(project, "T-1") == "awaiting_sign"


def test_sign_into_an_unlisted_branch_is_not_required(dma, project, task):
    result = dma("sign", "T-1", "--into", "release")
    assert result.returncode == 0
    assert "NOT_REQUIRED release is not in vcs.human_prs" in result.stdout


# ------------------------------------------------------------------ dma pr open

def test_pr_open_into_a_human_branch_is_refused_signed_or_not(dma, project, task, bb):
    refused = dma("pr", "open", "ai/T-1", "main", "T-1 Add export", "--workspace", str(task))
    assert refused.returncode == 16
    assert refused.stderr.startswith("HUMAN_PR_ONLY a PR into main is opened by the human, not an agent")
    assert "`dma sign T-1`" in refused.stderr

    assert dma("sign", "T-1").returncode == 0
    again = dma("pr", "open", "ai/T-1", "main", "T-1 Add export", "--workspace", str(task))
    assert again.returncode == 16
    assert bb.created == []


def test_pr_open_into_an_unlisted_branch_still_opens(dma, project, task, bb):
    git(task, "push", "-q", "origin", "main:refs/heads/ai/E-1")
    opened = dma("pr", "open", "ai/T-1", "ai/E-1", "T-1 Add export", "--workspace", str(task))
    assert opened.returncode == 0, opened.stderr
    assert len(bb.created) == 1


# ------------------------------------------------------------------ agents never sign

def test_sync_epic_merges_unsigned_whatever_the_human_config_says(dma, project, monkeypatch):
    """With commit.gpgsign true and a key that cannot sign, the agent's merge
    into the epic branch still goes through — unsigned."""
    git(project, "checkout", "-q", "-b", "ai/E-1")
    commit(project, "epic.txt", "E-1 work")                         # a real merge, not a fast-forward
    git(project, "push", "-q", "origin", "ai/E-1")
    git(project, "checkout", "-q", "main")
    commit(project, "main2.txt", "main moves", sign=True)
    git(project, "push", "-q", "origin", "main")
    i = int(os.environ["GIT_CONFIG_COUNT"])
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(i + 1))
    monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", "gpg.ssh.program")
    monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", "false")

    result = dma("branch", "sync-epic", "E-1")
    assert result.returncode == 0, result.stderr
    git(project, "fetch", "-q", "origin")
    assert git(project, "log", "-1", "--format=%P", "origin/ai/E-1").count(" ") == 1, "a merge commit"
    assert signatures(project, "origin/ai/E-1^!") == ["N"]

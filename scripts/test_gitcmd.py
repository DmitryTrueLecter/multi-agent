"""Tests for `dma git` — git in the task worktree through the CLI, under the hook's deny rules.

Run:  .venv/bin/pytest scripts/test_gitcmd.py
"""

import os
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DMA = os.path.join(ROOT, "bin", "dma")
GIT_ENV = {
    "GIT_CONFIG_COUNT": "3",
    "GIT_CONFIG_KEY_0": "commit.gpgsign", "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "user.email", "GIT_CONFIG_VALUE_1": "test@test",
    "GIT_CONFIG_KEY_2": "user.name", "GIT_CONFIG_VALUE_2": "test",
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)
    (tmp_path / ".claude" / "dma").mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text("schema_version: 2\ntasks:\n  provider: jira\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    worktree = tmp_path / ".worktrees" / "T-1"
    worktree.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(worktree)], check=True)
    (worktree / "a.txt").write_text("a")
    return tmp_path


def dma(project, *args):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run([DMA, "git", "T-1", "--area", "x", "--", *args], capture_output=True, text=True, env=env)


def test_runs_git_in_the_worktree_and_returns_its_exit_code(project):
    assert dma(project, "add", "a.txt").returncode == 0
    result = dma(project, "commit", "-q", "-m", "T-1 first")
    assert result.returncode == 0, result.stderr
    result = dma(project, "log", "--oneline")
    assert "T-1 first" in result.stdout
    assert dma(project, "rev-parse", "no-such-ref").returncode != 0


def test_refuses_what_the_bash_hook_refuses(project):
    result = dma(project, "push", "--force", "origin", "main")
    assert result.returncode == 7
    assert result.stderr.startswith("GIT_REFUSED")
    result = dma(project, "reset", "--hard", "HEAD")
    assert result.returncode == 7


def test_agent_commits_are_unsigned_by_default(project, monkeypatch):
    """A signature is the human's; with signing off the commit goes through even
    where the global config demands signatures."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "4")
    monkeypatch.setenv("GIT_CONFIG_KEY_3", "commit.gpgsign")
    monkeypatch.setenv("GIT_CONFIG_VALUE_3", "true")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.signingkey")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "0000000000000000")
    dma(project, "add", "a.txt")
    result = dma(project, "commit", "-q", "-m", "T-1 unsigned")
    assert result.returncode == 0, result.stderr
    assert "T-1 unsigned" in dma(project, "log", "--oneline").stdout


def test_signing_required_but_unavailable_parks_before_committing(project, monkeypatch):
    (project / ".claude" / "dma" / "config.yml").write_text("schema_version: 2\ntasks:\n  provider: jira\nvcs:\n  sign_agent_commits: true\n")
    monkeypatch.setenv("GNUPGHOME", str(project / "no-keys"))   # an empty keyring cannot sign
    (project / "no-keys").mkdir()
    dma(project, "add", "a.txt")
    result = dma(project, "commit", "-q", "-m", "T-1 signed")
    assert result.returncode == 8
    assert result.stderr.startswith("SIGNING_UNAVAILABLE")
    assert "T-1 signed" not in dma(project, "log", "--oneline").stdout


def test_needs_the_separator_and_a_worktree(project):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    assert subprocess.run([DMA, "git", "T-1", "status"], capture_output=True, env=env).returncode == 1
    result = subprocess.run([DMA, "git", "T-404", "--area", "x", "--", "status"], capture_output=True, text=True, env=env)
    assert result.returncode == 1 and "NO_WORKTREE" in result.stderr

"""Tests for `dma test` — the area's test_command run in the worktree.

Run:  .venv/bin/pytest scripts/test_testrun.py
"""

import os
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DMA = os.path.join(ROOT, "bin", "dma")


@pytest.fixture
def project(tmp_path):
    area = tmp_path / ".claude" / "dma" / "areas" / "backend"
    area.mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text("schema_version: 2\ntasks:\n  provider: jira\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    worktree = tmp_path / ".worktrees" / "T-1"
    worktree.mkdir(parents=True)
    (worktree / "marker.txt").write_text("here")
    return tmp_path


def dma(project, *args):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run([DMA, "test", *args], capture_output=True, text=True, env=env)


def test_runs_the_test_command_in_the_worktree_and_passes_extra_args(project):
    (project / ".claude" / "dma" / "areas" / "backend" / "area.yml").write_text(
        'name: backend\ntest_command: "cat marker.txt && echo args:"\n')
    result = dma(project, "T-1", "--area", "backend", "--", "-x", "tests/")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "here" in result.stdout and "args: -x tests/" in result.stdout


def test_reports_a_failing_suite_with_its_exit_code(project):
    (project / ".claude" / "dma" / "areas" / "backend" / "area.yml").write_text(
        'name: backend\ntest_command: "exit 3"\n')
    result = dma(project, "T-1", "--area", "backend")
    assert result.returncode == 3
    assert "TESTS_FAILED" in result.stderr


def test_a_one_area_project_runs_the_top_level_test_command(project):
    import shutil
    shutil.rmtree(project / ".claude" / "dma" / "areas")
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text(config.read_text() + 'test_command: "cat marker.txt"\n')
    result = dma(project, "T-1", "--area", "-")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "here" in result.stdout


def test_refuses_an_area_without_a_test_command(project):
    (project / ".claude" / "dma" / "areas" / "backend" / "area.yml").write_text("name: backend\n")
    result = dma(project, "T-1", "--area", "backend")
    assert result.returncode == 1 and "NO_TEST_COMMAND" in result.stderr

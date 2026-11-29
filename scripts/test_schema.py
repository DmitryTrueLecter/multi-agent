"""Tests for the config schema gate (scripts/schema.py).

The plugin serves one schema version and refuses an older project instead of
adapting to it: the user stops the agents, migrates, restarts. The gate must
stop every command but `migrate`, and `migrate all` must leave the project
current.

Run:  .venv/bin/pytest scripts/test_schema.py
"""

import os
import subprocess

import schema

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
DMA = os.path.join(ROOT, "bin", "dma")


def dma(project, *args):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run([DMA, *args], capture_output=True, text=True, env=env)


def make_project(tmp_path, header):
    (tmp_path / ".claude" / "dma").mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text(header + "tasks:\n  provider: jira\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def test_an_outdated_project_runs_nothing_but_migrate(tmp_path):
    project = make_project(tmp_path, "# hand-written header\n\n")
    for args in (("issue", "read", "T-1"), ("board", "list"), ("checks", "--area", "x"), ("review", "resolve", "T-1")):
        result = dma(project, *args)
        assert result.returncode == schema.CONFIG_OUTDATED, args
        assert "CONFIG_OUTDATED" in result.stderr and "dma migrate all" in result.stderr
    result = dma(project, "schema", "check")
    assert result.returncode == schema.CONFIG_OUTDATED and "schema_version 1" in result.stdout
    result = dma(project, "migrate", "all", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert f"schema: config.yml → schema_version {schema.SCHEMA_VERSION}" in result.stdout


def test_migrate_all_stamps_the_version_last_and_keeps_the_file_shape(tmp_path):
    project = make_project(tmp_path, "# hand-written header\n\n")
    assert dma(project, "migrate", "all").returncode == 0
    text = (project / ".claude" / "dma" / "config.yml").read_text()
    assert text.startswith("# hand-written header\n\nschema_version: 2\n\ntasks:\n"), text
    assert dma(project, "schema", "check").returncode == 0
    again = dma(project, "migrate", "schema")
    assert again.returncode == 0 and "nothing to do" in again.stdout
    assert (project / ".claude" / "dma" / "config.yml").read_text() == text


def test_stamp_replaces_an_older_version_in_place():
    assert schema.stamp("schema_version: 1\ntasks:\n  x: 1\n") == "schema_version: 2\ntasks:\n  x: 1\n"
    assert schema.stamp("tasks:\n  x: 1\n") == "schema_version: 2\n\ntasks:\n  x: 1\n"


def test_a_project_without_a_config_is_not_the_gate_s_business(tmp_path):
    (tmp_path / ".claude" / "dma").mkdir(parents=True)
    result = dma(tmp_path, "issue", "read", "T-1")
    assert result.returncode == 1 and "config not found" in result.stderr

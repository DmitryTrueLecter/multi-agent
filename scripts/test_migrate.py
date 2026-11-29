"""Tests for `dma migrate` — the additive, idempotent project migration steps.

A migration that drops a key the project set, or that keeps changing a file on
every run, would break the one promise the plan makes: a project on the old
layout keeps working. These check the promise, not the values.

Run:  .venv/bin/pytest scripts/test_migrate.py
"""

import json
import os
import subprocess

import pytest

import migrate

MCP = {"mcpServers": {"atlassian": {"env": {"JIRA_URL": "https://acme.atlassian.net"}}}}


def make_project(tmp_path, provider="jira", remote="git@bitbucket.org:acme/app.git", files=()):
    (tmp_path / ".claude" / "dma").mkdir(parents=True)
    (tmp_path / ".claude" / "dma" / "config.yml").write_text(f"tasks:\n  provider: {provider}\n")
    (tmp_path / ".mcp.json").write_text(json.dumps(MCP))
    for name in files:
        (tmp_path / name).write_text("")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", remote], check=True)
    return tmp_path


def run(step, project, *args):
    return migrate.main([step, "--project", str(project), *args])


def test_settings_creates_deny_and_sandbox(tmp_path):
    project = make_project(tmp_path, files=("pyproject.toml", "package.json"))
    assert run("settings", project) == 0
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    assert "Read(./.mcp.json)" in settings["permissions"]["deny"]
    assert settings["sandbox"]["enabled"] is True
    assert settings["sandbox"]["allowUnsandboxedCommands"] is False
    assert "dma *" in settings["sandbox"]["excludedCommands"]
    assert "git -C * push *" in settings["sandbox"]["excludedCommands"]
    assert settings["sandbox"]["network"]["allowLocalBinding"] is True
    assert settings["promptCacheTtl"] == "1h" and settings["subagentPromptCacheTtl"] == "1h"
    domains = settings["sandbox"]["network"]["allowedDomains"]
    for expected in ("api.anthropic.com", "acme.atlassian.net", "api.bitbucket.org",
                     "pypi.org", "files.pythonhosted.org", "registry.npmjs.org"):
        assert expected in domains
    assert "api.github.com" not in domains
    local = json.loads((project / ".claude" / "settings.local.json").read_text())
    excluded = local["sandbox"]["excludedCommands"]
    assert f"{migrate.PLUGIN_ROOT}/bin/dma *" in excluded
    assert all(p.endswith("/bin/dma *") for p in excluded), "only the CLI's absolute spellings, one per path"


def test_settings_keeps_what_the_project_set(tmp_path):
    project = make_project(tmp_path)
    (project / ".claude" / "settings.json").write_text(json.dumps({
        "permissions": {"allow": ["Bash(just *)"], "deny": ["Read(./secrets/**)"]},
        "sandbox": {"enabled": False, "network": {"allowedDomains": ["internal.example"]}},
        "hooks": {"Stop": []},
        "subagentPromptCacheTtl": "5m",
    }))
    run("settings", project)
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    assert settings["subagentPromptCacheTtl"] == "5m", "the project's own choice stands"
    assert settings["permissions"]["allow"] == ["Bash(just *)"]
    assert settings["permissions"]["deny"][0] == "Read(./secrets/**)"
    assert settings["sandbox"]["enabled"] is False
    assert settings["sandbox"]["network"]["allowedDomains"][0] == "internal.example"
    assert settings["hooks"] == {"Stop": []}


def test_settings_is_idempotent(tmp_path, capsys):
    project = make_project(tmp_path)
    run("settings", project)
    first = (project / ".claude" / "settings.json").read_text()
    capsys.readouterr()
    run("settings", project)
    assert (project / ".claude" / "settings.json").read_text() == first
    assert "nothing to do" in capsys.readouterr().out


def test_settings_dry_run_writes_nothing(tmp_path):
    project = make_project(tmp_path)
    run("settings", project, "--dry-run")
    assert not (project / ".claude" / "settings.json").exists()


def test_settings_linear_and_github_domains(tmp_path):
    project = make_project(tmp_path, provider="linear", remote="https://github.com/acme/app")
    run("settings", project)
    domains = json.loads((project / ".claude" / "settings.json").read_text())["sandbox"]["network"]["allowedDomains"]
    assert "api.linear.app" in domains
    assert "api.github.com" in domains
    assert "acme.atlassian.net" not in domains


def test_launch_switches_mode_once(tmp_path, capsys):
    project = make_project(tmp_path)
    justfile = project / ".claude" / "dma" / "Justfile"
    justfile.write_text("x:\n    claude --agent dma:team-lead --permission-mode bypassPermissions\n")
    run("launch", project)
    assert "--permission-mode auto" in justfile.read_text()
    assert "bypassPermissions" not in justfile.read_text()
    capsys.readouterr()
    run("launch", project)
    out = capsys.readouterr().out
    assert "switch" not in out, "the mode is not rewritten twice"
    assert "customized" in out, "a hand-written Justfile is told to carry over the env prefix itself"


def test_launch_without_justfile_is_skipped(tmp_path, capsys):
    project = make_project(tmp_path)
    assert run("launch", project) == 0
    assert "skipped" in capsys.readouterr().out


def test_unknown_step_fails(tmp_path):
    assert migrate.main(["nope"]) == 1

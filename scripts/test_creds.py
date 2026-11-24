"""Tests for credentials: `${VAR}` placeholders, the per-project env file, and
`dma migrate credentials` moving secrets out of the MCP config.

The move must leave the CLI working from the same project (placeholders
resolve), keep the file out of reach of sandboxed commands (settings), and be
safe to repeat.

Run:  .venv/bin/pytest scripts/test_creds.py
"""

import json
import os
import stat

import pytest

import creds
import migrate

MCP_CONFIG = ".mcp" + ".json"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


def make_project(tmp_path, env):
    project = tmp_path / "proj"
    (project / ".claude" / "dma").mkdir(parents=True)
    (project / ".claude" / "dma" / "config.yml").write_text("schema_version: 2\ntasks:\n  provider: jira\n")
    (project / MCP_CONFIG).write_text(json.dumps({"mcpServers": {
        "atlassian": {"command": "uvx", "env": env},
        "linear": {"type": "http", "env": {"LINEAR_API_KEY": "lin-secret"}}}}))
    return project


def test_expand_resolves_placeholders_from_env_then_file_then_default(home, tmp_path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    assert creds.expand("literal", str(project)) == "literal"
    monkeypatch.setenv("JIRA_API_TOKEN", "from-env")
    assert creds.expand("${JIRA_API_TOKEN}", str(project)) == "from-env"
    monkeypatch.delenv("JIRA_API_TOKEN")
    env_file = home / ".config" / "dma" / "proj" / ".env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("JIRA_API_TOKEN=from-file\n")
    assert creds.expand("${JIRA_API_TOKEN}", str(project)) == "from-file"
    assert creds.expand("${MISSING:-dflt}", str(project)) == "dflt"
    assert creds.expand("${MISSING}", str(project)) is None


def test_migrate_credentials_moves_secrets_and_leaves_placeholders(home, tmp_path):
    project = make_project(tmp_path, {"JIRA_URL": "https://acme.atlassian.net", "JIRA_USERNAME": "me@acme",
                                      "JIRA_API_TOKEN": "tok", "BITBUCKET_URL": "https://bitbucket.org",
                                      "BITBUCKET_USERNAME": "bu", "BITBUCKET_APP_PASSWORD": "bp"})
    assert migrate.main(["credentials", "--project", str(project)]) == 0
    mcp = json.loads((project / MCP_CONFIG).read_text())
    env = mcp["mcpServers"]["atlassian"]["env"]
    assert env["JIRA_URL"] == "https://acme.atlassian.net", "non-secrets stay literal"
    assert env["JIRA_API_TOKEN"] == "${JIRA_API_TOKEN}" and env["BITBUCKET_APP_PASSWORD"] == "${BITBUCKET_APP_PASSWORD}"
    assert mcp["mcpServers"]["linear"]["env"]["LINEAR_API_KEY"] == "${LINEAR_API_KEY}"
    env_file = home / ".config" / "dma" / "proj" / ".env"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    assert creds.read_env_file(str(env_file)) == {"JIRA_USERNAME": "me@acme", "JIRA_API_TOKEN": "tok",
                                                  "BITBUCKET_USERNAME": "bu", "BITBUCKET_APP_PASSWORD": "bp",
                                                  "LINEAR_API_KEY": "lin-secret"}
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    names = {e["name"] for e in settings["sandbox"]["credentials"]["envVars"]}
    assert names == {"JIRA_USERNAME", "JIRA_API_TOKEN", "BITBUCKET_USERNAME", "BITBUCKET_APP_PASSWORD", "LINEAR_API_KEY"}
    local = json.loads((project / ".claude" / "settings.local.json").read_text())
    assert local["sandbox"]["credentials"]["files"] == [{"path": str(env_file), "mode": "deny"}]


def test_cli_still_resolves_jira_credentials_after_the_move(home, tmp_path, monkeypatch):
    project = make_project(tmp_path, {"JIRA_URL": "https://acme.atlassian.net", "JIRA_USERNAME": "me@acme",
                                      "JIRA_API_TOKEN": "tok"})
    migrate.main(["credentials", "--project", str(project)])
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    import importlib
    import issue
    importlib.reload(issue)
    assert issue.load_credentials() == ("https://acme.atlassian.net", "me@acme", "tok")


def test_migrate_credentials_is_idempotent_and_dry_run_writes_nothing(home, tmp_path, capsys):
    project = make_project(tmp_path, {"JIRA_URL": "u", "JIRA_USERNAME": "me", "JIRA_API_TOKEN": "tok"})
    migrate.main(["credentials", "--project", str(project), "--dry-run"])
    assert "${JIRA_API_TOKEN}" not in (project / MCP_CONFIG).read_text()
    assert not (home / ".config").exists()
    migrate.main(["credentials", "--project", str(project)])
    before = (project / MCP_CONFIG).read_text(), (home / ".config" / "dma" / "proj" / ".env").read_text()
    capsys.readouterr()
    migrate.main(["credentials", "--project", str(project)])
    assert "nothing to do" in capsys.readouterr().out
    assert ((project / MCP_CONFIG).read_text(), (home / ".config" / "dma" / "proj" / ".env").read_text()) == before


def test_migrate_launch_replaces_an_unmodified_older_template(tmp_path):
    project = tmp_path / "proj"
    (project / ".claude" / "dma").mkdir(parents=True)
    current = open(os.path.join(migrate.PLUGIN_ROOT, "Justfile")).read()
    older = next(v for v in migrate.template_history() if v != current and "load_env" not in v)
    (project / ".claude" / "dma" / "Justfile").write_text(older)
    migrate.main(["launch", "--project", str(project)])
    assert (project / ".claude" / "dma" / "Justfile").read_text() == current


def test_migrate_launch_leaves_a_customized_justfile_and_says_so(tmp_path, capsys):
    project = tmp_path / "proj"
    (project / ".claude" / "dma").mkdir(parents=True)
    (project / ".claude" / "dma" / "Justfile").write_text("mine:\n    claude --agent dma:team-lead --permission-mode auto\n")
    migrate.main(["launch", "--project", str(project)])
    assert (project / ".claude" / "dma" / "Justfile").read_text().startswith("mine:")
    assert "customized" in capsys.readouterr().out

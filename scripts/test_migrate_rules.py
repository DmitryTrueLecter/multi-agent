"""Tests for `dma migrate rules` — ENFORCEMENT greps into check_commands,
guidelines into .claude/rules.

The step must add only checks that cannot block the next handoff by accident:
a mechanical clause that passes today goes in, one that fails today is
reported instead, and a clause that needs a human reading never converts.
The area file keeps its comments, and a pruned rules file is never overwritten.

Run:  .venv/bin/pytest scripts/test_migrate_rules.py
"""

import os

import yaml

import migrate
import migrate_rules

AREA = """# hand-written header comment
name: backend
display_name: Backend
paths:
  - apps/backend/**
test_command: pytest

guidelines:
  - Keep handlers thin.   # trailing comment

review_checks:
  - "BE-NO-PRINT: no print() in app code. ENFORCEMENT: grep -rn 'print(' apps/backend/ — any hit is a MEDIUM-severity finding."
  - "BE-NO-EVAL: no eval(). ENFORCEMENT: grep -rn 'eval(' apps/backend/ — any hit is a HIGH-severity finding."
  - "BE-FK-SCOPE: foreign keys stay in-schema. ENFORCEMENT: grep -rn 'ForeignKey' apps/backend/ — read each hit; a key into another schema is a HIGH-severity finding."
  - "BE-PROSE: ENFORCEMENT: grep -n 'x' apps/backend/a.py locates the thing; with that — any hit is a finding."
  - "BE-BASE: ENFORCEMENT: git diff <base>..HEAD | grep models — any hit is a HIGH-severity finding."
"""


def make_project(tmp_path, with_print=False):
    area_dir = tmp_path / ".claude" / "dma" / "areas" / "backend"
    area_dir.mkdir(parents=True)
    (area_dir / "area.yml").write_text(AREA)
    (area_dir / "dev.yml").write_text("write:\n  - apps/backend/**\nguidelines:\n  - Register jobs in scheduler.py.\n")
    (tmp_path / ".claude" / "dma" / "config.yml").write_text("schema_version: 2\ntasks:\n  provider: jira\n")
    (tmp_path / "apps" / "backend").mkdir(parents=True)
    (tmp_path / "apps" / "backend" / "a.py").write_text("print('x')\n" if with_print else "y = 1\n")
    return tmp_path


def run(project, *args):
    return migrate.main(["rules", "--project", str(project), *args])


def test_mechanical_clauses_become_check_commands_that_pass_today(tmp_path, capsys):
    project = make_project(tmp_path)
    assert run(project) == 0
    area = yaml.safe_load((project / ".claude" / "dma" / "areas" / "backend" / "area.yml").read_text())
    assert area["check_commands"] == [
        "# BE-NO-PRINT\n! ( grep -rn 'print(' apps/backend/ )",
        "# BE-NO-EVAL\n! ( grep -rn 'eval(' apps/backend/ )",
    ]
    out = capsys.readouterr().out
    assert "need judgment" in out and "BE-FK-SCOPE" in out
    assert "BE-PROSE" in out and "BE-BASE" in out, "prose-tailed and placeholder clauses are judgment"


def test_a_candidate_failing_today_is_reported_not_added(tmp_path, capsys):
    project = make_project(tmp_path, with_print=True)
    run(project)
    area = yaml.safe_load((project / ".claude" / "dma" / "areas" / "backend" / "area.yml").read_text())
    assert area["check_commands"] == ["# BE-NO-EVAL\n! ( grep -rn 'eval(' apps/backend/ )"]
    out = capsys.readouterr().out
    assert "BE-NO-PRINT fails on the current checkout" in out
    assert "apps/backend/a.py:1:print('x')" in out


def test_area_file_keeps_its_comments_and_review_checks(tmp_path):
    project = make_project(tmp_path)
    run(project)
    text = (project / ".claude" / "dma" / "areas" / "backend" / "area.yml").read_text()
    assert "# hand-written header comment" in text
    assert "# trailing comment" in text
    assert text.count("BE-NO-PRINT") == 2, "review_checks entry kept, check added"


def test_rules_file_carries_paths_and_both_guideline_sets(tmp_path):
    project = make_project(tmp_path)
    run(project)
    rules = (project / ".claude" / "rules" / "backend.md").read_text()
    assert rules.startswith('---\npaths:\n  - "apps/backend/**"\n---\n')
    assert "- Keep handlers thin." in rules
    assert "- Register jobs in scheduler.py." in rules


def test_second_run_adds_nothing_and_keeps_a_pruned_rules_file(tmp_path):
    project = make_project(tmp_path)
    run(project)
    rules_path = project / ".claude" / "rules" / "backend.md"
    rules_path.write_text("---\npaths:\n  - \"apps/backend/**\"\n---\npruned\n")
    area_path = project / ".claude" / "dma" / "areas" / "backend" / "area.yml"
    before = area_path.read_text()
    run(project)
    assert area_path.read_text() == before
    assert rules_path.read_text().endswith("pruned\n")


def test_an_area_file_that_does_not_parse_is_reported_and_blocks_the_stamp(tmp_path, capsys):
    """An unquoted backtick in a list item is a YAML scanner error; the first
    onboarding on an old project hit one and the migrator crashed mid-way."""
    project = make_project(tmp_path)
    config = project / ".claude" / "dma" / "config.yml"
    config.write_text("tasks:\n  provider: jira\n")                      # schema 1, as an old project is
    area_yml = project / ".claude" / "dma" / "areas" / "backend" / "area.yml"
    area_yml.write_text(area_yml.read_text() + "notes:\n  - `unit` tests must not need Docker\n")
    assert migrate.main(["all", "--project", str(project)]) == 1
    out = capsys.readouterr().out
    assert "rules: backend: area.yml does not parse" in out and "not stamped" in out
    assert "schema_version" not in config.read_text(), "an old project stays CONFIG_OUTDATED until the file is fixed"


def test_an_area_without_guidelines_blocks_is_migrated_and_left_alone(tmp_path, capsys):
    """After the judgment pass both `guidelines:` blocks are gone and the
    ENFORCEMENT clauses still in review_checks are the ones kept on purpose:
    the step must not list them as pending forever (HC-MIG-002)."""
    project = make_project(tmp_path)
    area_yml = project / ".claude" / "dma" / "areas" / "backend" / "area.yml"
    area_yml.write_text(area_yml.read_text().replace("guidelines:\n  - Keep handlers thin.   # trailing comment\n", ""))
    (project / ".claude" / "dma" / "areas" / "backend" / "dev.yml").write_text("write:\n  - apps/backend/**\n")
    assert run(project) == 0
    out = capsys.readouterr().out
    assert "backend: migrated, nothing to do" in out
    assert "need judgment" not in out
    assert "check_commands" not in area_yml.read_text(), "no checks added behind the judgment pass"
    assert not (project / ".claude" / "rules" / "backend.md").exists()


def test_rules_paths_of_a_nested_workspace_area_are_prefixed_with_its_directory(tmp_path):
    """`.claude/rules` globs count from the project root; an area living in a
    nested clone writes `paths` relative to the clone, so the first migrate on
    a meta repository produced `**` and every rules file loaded everywhere."""
    project = make_project(tmp_path)
    area_yml = project / ".claude" / "dma" / "areas" / "backend" / "area.yml"
    area_yml.write_text(area_yml.read_text().replace(
        "paths:\n  - apps/backend/**\n", "workspace:\n  path: apps/backend\npaths:\n  - \"**\"\n  - src/**\n"))
    assert run(project) == 0
    rules = (project / ".claude" / "rules" / "backend.md").read_text()
    assert '  - "apps/backend/**"\n  - "apps/backend/src/**"\n' in rules
    assert migrate_rules.rules_paths({"paths": ["src/**"]}) == ["src/**"], "a monorepo area keeps its globs"


def test_an_unquoted_guideline_with_a_colon_is_copied_as_the_sentence(tmp_path):
    """YAML reads `- Follow router patterns: prefix, tags` as a mapping; the
    first live pass copied it into the rules file as a Python dict literal."""
    project = make_project(tmp_path)
    area_yml = project / ".claude" / "dma" / "areas" / "backend" / "area.yml"
    area_yml.write_text(area_yml.read_text().replace(
        "  - Keep handlers thin.   # trailing comment\n",
        "  - Keep handlers thin.\n  - Follow router patterns: prefix, tags, dependency injection.\n"))
    assert run(project) == 0
    rules = (project / ".claude" / "rules" / "backend.md").read_text()
    assert "- Follow router patterns: prefix, tags, dependency injection." in rules
    assert "{" not in rules


def test_area_option_scopes_the_step_to_that_area(tmp_path, capsys):
    """The judgment pass runs one area at a time; a verbatim rules file written
    for an area whose pass has not come would sit in every agent's context."""
    project = make_project(tmp_path)
    other = project / ".claude" / "dma" / "areas" / "frontend"
    other.mkdir()
    (other / "area.yml").write_text("name: frontend\npaths:\n  - apps/frontend/**\nguidelines:\n  - Use the design tokens.\n")
    assert run(project, "--area", "backend") == 0
    rules = project / ".claude" / "rules"
    assert (rules / "backend.md").exists()
    assert not (rules / "frontend.md").exists()
    capsys.readouterr()
    assert run(project, "--area", "nope") == 0
    assert "no area named nope" in capsys.readouterr().out
    assert migrate.main(["all", "--project", str(project), "--area", "frontend", "--dry-run"]) == 0
    assert not (rules / "frontend.md").exists(), "dry run through `all` writes nothing"


def test_dry_run_writes_nothing(tmp_path):
    project = make_project(tmp_path)
    run(project, "--dry-run")
    assert not (project / ".claude" / "rules").exists()
    assert "check_commands" not in (project / ".claude" / "dma" / "areas" / "backend" / "area.yml").read_text()


def test_is_mechanical_shapes():
    assert migrate_rules.is_mechanical("grep -rn 'x' apps/a/", "any hit is a HIGH-severity finding.")
    assert migrate_rules.is_mechanical("grep -rnE 'x' apps/a --include='*.py'", "any remaining hit is a finding")
    assert migrate_rules.is_mechanical("grep -rnE 'apps\\.' apps/a/ | grep -vE 'apps\\.a'", "any remaining hit is a HIGH-severity finding")
    assert not migrate_rules.is_mechanical("grep -rn 'x' apps/a/ | wc -l", "any hit is a finding")
    assert migrate_rules.is_mechanical("grep -rnE 'create_all|DropSchema' apps/a --include='*.py'", "any hit is a HIGH-severity finding")
    assert not migrate_rules.is_mechanical("grep -rn 'x' apps/a/", "read each hit; a bad one is a finding")
    assert not migrate_rules.is_mechanical("grep -n 'x' a.py locates the thing; with", "any hit is a finding")
    assert not migrate_rules.is_mechanical("git diff <base>..HEAD | grep m", "any hit is a finding")

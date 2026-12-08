#!/usr/bin/env python3
"""dma — plugin CLI for the agents. Run via bin/dma (plugin venv).

    dma issue  <read|claim|comment|handoff> ...   one named issue      — scripts/issue.py
    dma board  <reconcile|list> ...               searches the board   — scripts/board.py
    dma branch <prepare|sync-epic|checkout> ...   a task branch        — scripts/task_branch.py
    dma worktree <bootstrap|remove> ...           a task worktree      — scripts/worktree.py
    dma workspace <prepare|remove> ...            worktree + branch    — scripts/workspace.py
    dma pr open ...                               a pull request       — scripts/pr.py
    dma sentinel flag ...                         a prompt defect      — scripts/sentinel.py
    dma migrate <settings|launch|all> ...         project-local files  — scripts/migrate.py
    dma checks <KEY> ...                          area check_commands  — scripts/checks.py
    dma test <KEY> ...                            area test_command    — scripts/testrun.py
    dma git <KEY> -- <args> ...                   git in the worktree  — scripts/gitcmd.py
    dma review <report|resolve> ...               the review stage     — scripts/review.py
    dma sign <KEY> [--squash] ...                 the human signs      — scripts/signing.py
    dma schema check                              config schema version — scripts/schema.py

Every command but `migrate` refuses a project whose `config.yml → schema_version`
is not the plugin's (CONFIG_OUTDATED, exit 15): stop the agents, `dma migrate all`.
"""

import sys

import board
import checks
import gitcmd
import issue
import migrate
import pr
import review
import schema
import sentinel
import signing
import task_branch
import testrun
import workspace
import worktree


def utf8_output():
    """Tracker text carries emoji and non-Latin scripts; a Windows console code
    page (cp1251, cp1252) cannot encode them and print() would crash mid-output."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv):
    utf8_output()
    if len(argv) < 2:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    group, rest = argv[1], argv[2:]
    if group == "schema":
        return schema.main(rest)
    if group != "migrate":
        schema.require(issue.CONFIG_PATH)   # an outdated project runs nothing but its migration
    if group == "issue":
        return issue.main(rest)
    if group == "branch":
        return task_branch.main(rest)
    if group == "worktree":
        return worktree.main(rest)
    if group == "workspace":
        return workspace.main(rest)
    if group == "pr":
        return pr.main(rest)
    if group == "sentinel":
        return sentinel.main(rest)
    if group == "board":
        return board.main(rest)
    if group == "migrate":
        return migrate.main(rest)
    if group == "checks":
        return checks.main(rest)
    if group == "review":
        return review.main(rest)
    if group == "sign":
        return signing.main(rest)
    if group == "test":
        return testrun.main(rest)
    if group == "git":
        return gitcmd.main(rest)
    print(__doc__.strip(), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

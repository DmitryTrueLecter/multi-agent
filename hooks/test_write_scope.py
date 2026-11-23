#!/usr/bin/env python3
"""Tests for write_scope.py (the PreToolUse Edit/Write fence).

A fence that lets a dev edit another area's files, or that blocks the files the
task is about, defeats its own purpose in opposite directions. These build a
fake linked worktree (a `.git` file pointing at a private directory holding the
task marker) and check both directions, plus every "no decision" case.

Run:
    python3 test_write_scope.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "write_scope.py")

DENY = "deny"
NONE = "none"


def run_hook(path: str, tool: str = "Edit") -> str:
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    proc = subprocess.run(
        [sys.executable, HOOK],
        input=json.dumps({"tool_name": tool, "tool_input": {key: path}}),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return f"other(exit={proc.returncode},stderr={proc.stderr.strip()!r})"
    if not proc.stdout.strip():
        return NONE
    return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"]


def make_worktree(base: str, marker: dict | None) -> str:
    """`<base>/repo/.worktrees/T-1` as git lays a linked worktree out."""
    git_dir = os.path.join(base, "repo", ".git", "worktrees", "T-1")
    worktree = os.path.join(base, "repo", ".worktrees", "T-1")
    os.makedirs(git_dir)
    os.makedirs(os.path.join(worktree, "apps", "api"))
    os.makedirs(os.path.join(worktree, "apps", "web"))
    os.makedirs(os.path.join(worktree, "deploy"))
    with open(os.path.join(worktree, ".git"), "w") as f:
        f.write(f"gitdir: {git_dir}\n")
    if marker is not None:
        with open(os.path.join(git_dir, "dma-task.json"), "w") as f:
            json.dump(marker, f)
    return worktree


DEV = {"key": "T-1", "area": "api", "role": "dev",
       "write": ["apps/api/**", "tests/unit/apps/api/**"],
       "devops_paths": ["Dockerfile", "**/Dockerfile", "deploy/**", "Justfile"]}

CASES = []


def case(name, marker, relative, expected, tool="Edit"):
    CASES.append((name, marker, relative, expected, tool))


case("dev edits inside its area", DEV, "apps/api/router.py", NONE)
case("dev edits a nested file inside its area", DEV, "apps/api/services/x/y.py", NONE)
case("dev edits its area's tests", DEV, "tests/unit/apps/api/test_x.py", NONE)
case("dev edits another area", DEV, "apps/web/page.tsx", DENY)
case("dev edits a top-level file", DEV, "pyproject.toml", DENY)
case("dev edits devops territory inside its tree", DEV, "apps/api/Dockerfile", DENY)
case("dev edits deploy/", DEV, "deploy/x.sh", DENY)
case("dev edits the Justfile", DEV, "Justfile", DENY)
case("dev notebook edit outside area", DEV, "apps/web/nb.ipynb", DENY, tool="NotebookEdit")
case("devops edits deploy/", {**DEV, "role": "devops"}, "deploy/x.sh", NONE)
case("devops edits application code", {**DEV, "role": "devops"}, "apps/api/router.py", DENY)
case("qa never writes", {**DEV, "role": "qa"}, "apps/api/router.py", DENY)
case("reviewer never writes", {**DEV, "role": "reviewer"}, "apps/api/tests/test_x.py", DENY)
case("review stage never writes", {**DEV, "role": "review"}, "apps/api/router.py", DENY)
case("review stage writes its report body under .dma/", {**DEV, "role": "review"}, ".dma/T-1-code.md", NONE)
case("dev writes its handoff body under .dma/", DEV, ".dma/T-1-handoff.md", NONE)
case("team-lead has no fence", {**DEV, "role": "team-lead"}, "anything.md", NONE)
case("marker without role", {**DEV, "role": None}, "apps/web/page.tsx", NONE)
case("worktree without marker", None, "apps/web/page.tsx", NONE)
case("dev with empty write scope", {**DEV, "write": []}, "apps/api/router.py", DENY)
case("Write tool follows the same fence", DEV, "apps/web/page.tsx", DENY, tool="Write")


def main() -> int:
    failures = []
    with tempfile.TemporaryDirectory() as base:
        for i, (name, marker, relative, expected, tool) in enumerate(CASES):
            sub = os.path.join(base, str(i))
            os.makedirs(sub)
            worktree = make_worktree(sub, marker)
            got = run_hook(os.path.join(worktree, relative), tool)
            if got != expected:
                failures.append((name, expected, got))

        # Outside any worktree (a plain repo) → no decision.
        plain = os.path.join(base, "plain")
        os.makedirs(os.path.join(plain, ".git"))
        got = run_hook(os.path.join(plain, "file.py"))
        if got != NONE:
            failures.append(("main checkout is not fenced", NONE, got))

        # A path outside the worktree root but resolved through it.
        sub = os.path.join(base, "escape")
        os.makedirs(sub)
        worktree = make_worktree(sub, DEV)
        got = run_hook(os.path.join(worktree, "..", "..", "other.py"))
        if got != NONE:
            failures.append(("a path that resolves outside the worktree is not fenced", NONE, got))

    total = len(CASES) + 2
    if failures:
        print(f"FAIL: {len(failures)} of {total} case(s) failed:")
        for name, expected, got in failures:
            print(f"  {name}: expected={expected} got={got}")
        return 1
    print(f"OK: all {total} cases passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

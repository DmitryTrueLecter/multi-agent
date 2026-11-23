#!/usr/bin/env python3
"""PreToolUse hook for Edit / Write / MultiEdit / NotebookEdit: the write fence.

`dma workspace prepare` leaves a marker in the worktree's private git directory
(`.git/worktrees/<KEY>/dma-task.json`) naming the role that works there and the
globs that bound it: `dev.yml → write` for dev, `config.yml → devops_paths` for
devops. This hook resolves the target file to its worktree, reads that marker
and denies a write outside the fence. The charters state the same fence in
prose; this is the copy the model cannot talk its way past.

No marker (the main checkout, a worktree made by hand, a role with no fence) →
no decision, the normal permission flow continues. The hook only narrows a
fenced worktree; it never widens anything.

Stdlib only: the globs come pre-resolved in the marker, so no YAML here, and
the hook runs under whatever python3 the host has.

Exit codes:
  0 - emit "deny" JSON for a write outside the fence; otherwise no decision
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import sys

TASK_MARKER = "dma-task.json"
PATH_KEYS = ("file_path", "notebook_path")


def glob_to_regex(pattern: str) -> re.Pattern:
    """`**` spans directories, `*` and `?` stay inside one segment. A pattern
    naming a directory (`apps/api/**` or `apps/api/`) covers everything below it."""
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif ch == "*":
            out.append("[^/]*")
            i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(ch))
            i += 1
    body = "".join(out)
    if pattern.endswith("/"):
        body += ".*"
    return re.compile(f"^(?:{body})$")


def matches_any(relative: str, globs) -> bool:
    return any(glob_to_regex(g).match(relative) for g in globs)


def find_worktree(path: str):
    """Walk up to the nearest `.git`; a *file* there means a linked worktree and
    points at its private directory, where the marker lives."""
    current = os.path.dirname(path) if not os.path.isdir(path) else path
    while True:
        dot_git = os.path.join(current, ".git")
        if os.path.isfile(dot_git):
            with open(dot_git) as f:
                line = f.read().strip()
            if line.startswith("gitdir:"):
                git_dir = line[len("gitdir:"):].strip()
                if not os.path.isabs(git_dir):
                    git_dir = os.path.normpath(os.path.join(current, git_dir))
                return current, git_dir
            return None, None
        if os.path.isdir(dot_git):
            return None, None
        parent = os.path.dirname(current)
        if parent == current:
            return None, None
        current = parent


def load_marker(git_dir: str):
    marker_path = os.path.join(git_dir, TASK_MARKER)
    if not os.path.isfile(marker_path):
        return None
    try:
        with open(marker_path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def fence_for(marker: dict):
    """(allowed globs, reason label) for the role in the marker, or None when the
    role has no fence of its own."""
    role = marker.get("role")
    devops_paths = marker.get("devops_paths") or []
    if role == "dev":
        return [g for g in (marker.get("write") or [])], devops_paths
    if role == "devops":
        return devops_paths, []
    if role in ("review", "qa", "reviewer"):
        return [], []          # read-only roles: every write is outside the fence
    return None


def decide(path: str):
    """The denial reason for writing `path`, or None to leave the decision to
    the normal flow."""
    root, git_dir = find_worktree(os.path.realpath(path))
    if root is None:
        return None
    marker = load_marker(git_dir)
    if not marker:
        return None
    fence = fence_for(marker)
    if fence is None:
        return None
    allowed, forbidden = fence
    relative = posixpath.normpath(os.path.relpath(os.path.realpath(path), root).replace(os.sep, "/"))
    if relative.startswith("../"):
        return (f"{marker['key']}: {path} lies outside the task worktree {root}. "
                f"Every edit for this task happens inside it.")
    if matches_any(relative, forbidden):
        return (f"{marker['key']}: {relative} is devops territory (config.yml → devops_paths); "
                f"dev never edits it. If the change genuinely needs it, hand the task to team-lead.")
    if not allowed and not forbidden:
        if relative.startswith(".dma/"):
            return None        # the report body a review role hands to `dma review report`
        return (f"{marker['key']}: the {marker['role']} role reads and reports; it never edits "
                f"{relative}. Findings go to the report, fixes go to dev.")
    if not matches_any(relative, allowed):
        scope = ", ".join(allowed) or "(empty)"
        return (f"{marker['key']}: {relative} is outside the {marker['role']} write scope "
                f"for area {marker.get('area')}: {scope}. Edit only inside it, or hand the task "
                f"to team-lead if the scope is wrong.")
    return None


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tool_input = payload.get("tool_input") or {}
    path = next((tool_input.get(k) for k in PATH_KEYS if tool_input.get(k)), None)
    if not path:
        sys.exit(0)
    reason = decide(path)
    if reason is None:
        sys.exit(0)
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"write_scope: {reason}",
        }
    }))
    sys.exit(0)


if __name__ == "__main__":
    main()

"""dma checks — the area's deterministic checks, run in a task's worktree.

    dma checks <KEY> [--area <area>] [--workspace <path>]
    dma checks --area <area>                 the same set against the project root (no task)

`area.yml → check_commands` is a list of shell commands (greps, linters,
architecture contracts) that must all exit 0 before dev's work leaves the
worktree. `dma issue handoff` runs them as its gate (CHECKS_FAILED, exit 5)
for a handoff from dev or devops to anyone but team-lead; this command runs
the same set on demand so dev sees the result before handing off.

Each command runs from the worktree root with `sh -c`; its output is printed
only when it fails. Exit 0 when every command passed or the area declares
none, 5 when any failed.
"""

import os
import subprocess
import sys

import issue
import worktree

CHECKS_FAILED = 5


def load_check_commands(area):
    """The area's `check_commands`; for a one-area project (no `areas/`), the
    top-level `check_commands` of config.yml (scripts/areaconf.py)."""
    import areaconf
    return areaconf.check_commands(area)


def run(commands, workspace):
    """[(command, returncode, output)] for every command, in order; nothing
    short-circuits, so one report names every failure."""
    results = []
    for command in commands:
        proc = subprocess.run(command, shell=True, cwd=workspace, capture_output=True, text=True)
        results.append((command, proc.returncode, (proc.stdout + proc.stderr).strip()))
    return results


def report(results):
    failed = [r for r in results if r[1] != 0]
    for command, code, output in results:
        if code == 0:
            print(f"ok    {command}")
        else:
            print(f"FAIL  {command}  (exit {code})")
            for line in output.splitlines()[:40]:
                print(f"      {line}")
    return not failed


def task_workspace(key, area, workspace_override=None):
    base = workspace_override or worktree.area_workspace(area)
    return os.path.join(worktree.repo_root(base), ".worktrees", key)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 1
    if argv[0] == "--area":
        # `dma checks --area <name>`: the area's commands against the project
        # root itself — what sentinel's migrate pass and a human run; no task.
        if len(argv) != 2:
            print("usage: dma checks --area <name>", file=sys.stderr)
            return 1
        commands = load_check_commands(argv[1])
        if not commands:
            print(f"no check_commands for area {argv[1]}")
            return 0
        # The area's workspace, not the project root: an area in a nested clone
        # writes its commands relative to that clone, as its worktrees are.
        import worktree
        return 0 if report(run(commands, worktree.area_workspace(None if argv[1] == "-" else argv[1]))) else CHECKS_FAILED
    key, rest = argv[0], argv[1:]
    options = dict(zip(rest[::2], rest[1::2]))
    area = options.get("--area")
    if area is None:
        import tracker as tracker_module
        import workspace as workspace_module
        area, _, _ = workspace_module.resolve(key, tracker_module.open_tracker(issue.load_config()))
    commands = load_check_commands(area)
    if not commands:
        print(f"no check_commands for area {area}")
        return 0
    path = task_workspace(key, area, options.get("--workspace"))
    if not os.path.isdir(path):
        print(f"NO_WORKTREE {path}", file=sys.stderr)
        return 1
    return 0 if report(run(commands, path)) else CHECKS_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

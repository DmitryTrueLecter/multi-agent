"""dma test — the area's test_command, run in a task's worktree.

    dma test <KEY> [--area <area>] [--workspace <path>] [-- <extra args>]

The sandbox lets a command reach the network only through its HTTP proxy, so
a test suite that talks TCP to the per-worktree database cannot run inside it.
`dma …` is excluded from the sandbox as a simple command; this wrapper runs
`area.yml → test_command` from the worktree root under that exclusion, streams
the runner's output and returns its exit code. Prints `TESTS_FAILED` first on
a non-zero exit.
"""

import os
import subprocess
import sys

import checks
import issue


def load_test_command(area):
    if not area:
        return None
    area_yml = os.path.join(issue.PROJECT_DIR, ".claude", "dma", "areas", area, "area.yml")
    if not os.path.exists(area_yml):
        return None
    import yaml
    with open(area_yml) as f:
        return (yaml.safe_load(f) or {}).get("test_command")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 1
    key, rest = argv[0], argv[1:]
    extra = []
    if "--" in rest:
        split = rest.index("--")
        rest, extra = rest[:split], rest[split + 1:]
    options = dict(zip(rest[::2], rest[1::2]))
    area = options.get("--area")
    if area is None:
        import tracker as tracker_module
        import workspace as workspace_module
        area, _, _ = workspace_module.resolve(key, tracker_module.open_tracker(issue.load_config()))
    command = load_test_command(area)
    if not command:
        print(f"NO_TEST_COMMAND area {area} declares none in area.yml", file=sys.stderr)
        return 1
    path = checks.task_workspace(key, area, options.get("--workspace"))
    if not os.path.isdir(path):
        print(f"NO_WORKTREE {path}", file=sys.stderr)
        return 1
    full = command + ("".join(f" {a}" for a in extra))
    print(f"running in {path}: {full}", flush=True)
    code = subprocess.run(full, shell=True, cwd=path).returncode
    if code != 0:
        print(f"TESTS_FAILED exit {code}: {full}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

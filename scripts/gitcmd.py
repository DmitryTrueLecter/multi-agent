"""dma git — git in a task's worktree, outside the sandbox, under the hook's deny rules.

    dma git <KEY> [--area <area>] [--workspace <path>] -- <git args…>

The sandbox keeps `.git/worktrees/*` read-only for every worktree the session
did not create itself, and `dma workspace prepare` creates them: inside the
sandbox `git add`, `commit`, `checkout` and `push` in a task worktree fail on
the index lock. `dma …` runs excluded from the sandbox as one simple command,
so this wrapper runs `git -C <worktree> <args>` on the agent's behalf. It is
not a way around the safety rules: the assembled command is screened by the
same DENY patterns `hooks/bash_safety.py` applies to every Bash call, and a
hit prints `GIT_REFUSED` with the hook's reason. Exit code is git's.

Commits are unsigned unless `config.yml → vcs.sign_agent_commits: true`; then the
human's key must sign without a dialog, or `SIGNING_UNAVAILABLE` (exit 8) is
printed and nothing is committed.
"""

import os
import subprocess
import sys

import checks
import issue

GIT_REFUSED = 7
HOOKS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "hooks")


def deny_reason(command):
    sys.path.insert(0, HOOKS_DIR)
    import bash_safety

    for pattern, reason in bash_safety.DENY:
        if pattern.search(command):
            return reason
    return None


def main(argv):
    if not argv or argv[0] in ("-h", "--help") or "--" not in argv:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    split = argv.index("--")
    head, git_args = argv[:split], argv[split + 1:]
    if not head or not git_args:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    key, rest = head[0], head[1:]
    options = dict(zip(rest[::2], rest[1::2]))
    area = options.get("--area")
    if area is None and options.get("--workspace") is None:
        import tracker as tracker_module
        import workspace as workspace_module
        area, _, _ = workspace_module.resolve(key, tracker_module.open_tracker(issue.load_config()))
    path = checks.task_workspace(key, area, options.get("--workspace"))
    if not os.path.isdir(path):
        print(f"NO_WORKTREE {path}", file=sys.stderr)
        return 1
    # Screened as the agent would have typed it (`git push …`), since the hook's
    # patterns anchor on the verb right after `git`.
    reason = deny_reason(" ".join(["git", *git_args]))
    if reason:
        print(f"GIT_REFUSED {reason}", file=sys.stderr)
        return GIT_REFUSED
    signing = signing_options(git_args)
    if signing is None:
        return SIGNING_UNAVAILABLE
    return subprocess.run(["git", "-C", path, *signing, *git_args]).returncode


SIGNING_UNAVAILABLE = 8


def signing_options(git_args):
    """Agent commits are unsigned unless `config.yml → vcs.sign_agent_commits`
    is true: a signature is the human's, made with the human's key and PIN, and
    an agent cannot answer a pinentry. With signing on, the key must sign
    without a dialog right now (PIN cached), or the commit is not attempted:
    `SIGNING_UNAVAILABLE` lets the task park for the human instead of a
    pinentry timeout. Returns the `-c` options, or None when signing is required
    but unavailable."""
    if "commit" not in git_args:
        return []
    config = issue.load_config() if os.path.exists(issue.CONFIG_PATH) else {}
    if not (config.get("vcs") or {}).get("sign_agent_commits"):
        return ["-c", "commit.gpgsign=false"]
    probe = subprocess.run(["gpg", "--batch", "--pinentry-mode", "error", "--detach-sign", "--output", "/dev/null"],
                           input=b"probe", capture_output=True)
    if probe.returncode != 0:
        print("SIGNING_UNAVAILABLE vcs.sign_agent_commits is true but the key cannot sign without a dialog "
              "(no cached PIN); the human commits this one, or caches the PIN and the task is re-run",
              file=sys.stderr)
        return None
    return ["-c", "commit.gpgsign=true"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""dma sign — the human signs a branch before opening its PR into a protected branch.

    dma sign <KEY> [--squash] [--into <branch>] [--area <area>] [--workspace <path>]

`config.yml → vcs.human_prs` lists the branches a pull request into is the
human's to open — `main` where the host requires signed commits there. Agents
commit unsigned everywhere (a signature is made with the human's key, PIN and
touch, which no agent has) and never open a PR into a listed branch:

  - the review stage, on approval of a task bound for one, parks it in
    `awaiting_sign` instead of opening the PR; epic close-out does the same
    for the epic (skills/team-lead-epic-closeout);
  - `dma pr open` into a listed branch refuses with `HUMAN_PR_ONLY`;
  - the human, when ready, runs `dma sign <KEY>` in their own terminal. It
    re-signs every commit the branch adds over its destination (`--squash`:
    one signed commit instead, one touch), checks the tree is byte-for-byte the
    one approved, pushes with a lease, moves the issue on — a task to
    awaiting_merge, an epic to awaiting_ops — and prints the link that opens
    the PR. The PR itself the human opens.

An epic is signed only once every child is done: signing rewrites the epic
branch, and a child PR still open into it would be left on the old history.

The destination is the task's epic branch when it has one, else the dev branch;
`--into` overrides it.

Exit codes: 0 signed, nothing to sign, or not required · 1 error
            16 HUMAN_PR_ONLY (from `dma pr open`) · 17 SIGN_FAILED (nothing was pushed)
"""

import os
import subprocess
import sys
import tempfile

import issue

HUMAN_PR_ONLY = 16
SIGN_FAILED = 17


def human_branches(config):
    return [str(b) for b in ((config.get("vcs") or {}).get("human_prs") or [])]


def required(config, destination):
    """A PR into `destination` is the human's, after `dma sign`."""
    return destination in human_branches(config)


def _git(workspace, *args):
    import task_branch

    return task_branch.git(workspace, *args)


def unsigned(workspace, base, tip):
    """The commits in base..tip that carry no signature at all, oldest first.
    Only `N` counts: a signature this machine cannot verify (someone else's key,
    a host's merge commit) is still a signature, and judging it is the host's."""
    out = _git(workspace, "log", "--reverse", "--format=%H %G?", f"{base}..{tip}")
    return [line.split()[0] for line in out.splitlines() if line.split()[1:] == ["N"]]


def refusal(source, destination, key):
    return (f"HUMAN_PR_ONLY a PR into {destination} is opened by the human, not an agent: hand {key} "
            f"off to awaiting_sign; the human runs `dma sign {key}` (signs {source}) and opens the PR")


def pr_link(remote_url, source, destination):
    """Where the human opens the PR, or None for a host this does not know."""
    import vcs as vcs_module

    for host, form in (("github.com", "https://github.com/{0}/{1}/compare/{3}...{2}?expand=1"),
                       ("bitbucket.org", "https://bitbucket.org/{0}/{1}/pull-requests/new?source={2}&dest={3}")):
        if host in remote_url:
            owner, repo = vcs_module.split_remote(remote_url, host)
            return form.format(owner, repo, source, destination)
    return None


# ------------------------------------------------------------------ dma sign

def _interactive(workspace, *args):
    """Git that may ask for the PIN and the touch: the human's terminal stays
    attached, nothing captured."""
    return subprocess.run(["git", "-C", workspace, *args]).returncode


def _sign_in(workspace, base, old_tip, squash, message):
    """Rewrite base..HEAD in `workspace` signed. Returns True, or restores HEAD
    to `old_tip` and returns False."""
    if squash:
        _git(workspace, "reset", "-q", "--soft", base)
        fd, path = tempfile.mkstemp(prefix="dma-sign-", suffix=".txt")
        with os.fdopen(fd, "w") as f:
            f.write(message)
        try:
            ok = _interactive(workspace, "-c", "commit.gpgsign=true", "commit", "-q", "-F", path) == 0
        finally:
            os.remove(path)
        if not ok:
            _git(workspace, "reset", "-q", "--soft", old_tip)
        return ok
    ok = _interactive(workspace, "-c", "commit.gpgsign=true", "rebase", "-q",
                      "--force-rebase", "--rebase-merges", base) == 0
    if not ok:
        subprocess.run(["git", "-C", workspace, "rebase", "--abort"], capture_output=True)
        _git(workspace, "reset", "-q", "--hard", old_tip)
    return ok


def squash_message(workspace, key, title, base, tip):
    subjects = _git(workspace, "log", "--reverse", "--no-merges", "--format=%s", f"{base}..{tip}")
    lines = [f"- {s}" for s in subjects.splitlines() if s]
    return f"{key} {title}\n\n" + "\n".join(lines) + "\n"


def destination_of(data, settings, into=None):
    parent = data["parent"]
    return into or (settings.branch(parent["key"]) if parent and parent["type"] == "group"
                    else settings.dev_branch)


def sign(key, data, settings, destination, squash=False, workspace_override=None, area=None):
    """Sign the branch of `key` over `destination` and push it. Returns the
    number of commits signed; raises task_branch.Stop for a defined refusal."""
    import checks
    import task_branch
    import worktree

    branch = settings.branch(key)
    remote = settings.remote

    task_ws = checks.task_workspace(key, area, workspace_override)
    home = task_ws if os.path.isdir(task_ws) else worktree.repo_root(
        workspace_override or worktree.area_workspace(area))
    _git(home, "fetch", "-q", remote)
    if not task_branch.on_remote(home, remote, branch):
        raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED {branch} is not on {remote}")
    remote_tip = _git(home, "rev-parse", f"{remote}/{branch}")
    base = _git(home, "merge-base", f"{remote}/{destination}", remote_tip)
    pending = unsigned(home, base, remote_tip)
    if not pending:
        return 0

    if os.path.isdir(task_ws):
        # The worktree agents work in keeps the signed branch: a later round
        # of dev work must build on what the remote now holds.
        current = _git(task_ws, "rev-parse", "--abbrev-ref", "HEAD")
        if current != branch:
            raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED {task_ws} is on {current}, not {branch}")
        if _git(task_ws, "status", "--porcelain", "--untracked-files=no"):
            raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED {task_ws} has uncommitted changes")
        if _git(task_ws, "rev-parse", "HEAD") != remote_tip:
            raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED {branch} in {task_ws} is not at the "
                                                f"remote tip {remote_tip}; nothing to sign until they agree")
        work, temporary = task_ws, None
    else:
        temporary = tempfile.mkdtemp(prefix=f"dma-sign-{key}-")
        os.rmdir(temporary)
        _git(home, "worktree", "add", "-q", "--detach", temporary, remote_tip)
        work = temporary

    try:
        tree = _git(work, "rev-parse", "HEAD^{tree}")
        print(f"signing {len(pending)} commit(s) on {branch} for {destination}"
              + (" — squashed into one" if squash else "") + "; the key will ask for the PIN / a touch")
        message = squash_message(work, key, data["title"], base, remote_tip) if squash else None
        if not _sign_in(work, base, remote_tip, squash, message):
            raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED signing did not complete; {branch} is "
                                                f"unchanged and nothing was pushed")
        if _git(work, "rev-parse", "HEAD^{tree}") != tree or unsigned(work, base, "HEAD"):
            _git(work, "reset", "-q", "--hard", remote_tip)
            raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED the signed branch does not match the "
                                                f"reviewed tree or still has unsigned commits; restored, nothing pushed")
        push = subprocess.run(["git", "-C", work, "push", "-q", f"--force-with-lease=refs/heads/{branch}:{remote_tip}",
                               remote, f"HEAD:refs/heads/{branch}"], capture_output=True, text=True)
        if push.returncode != 0:
            _git(work, "reset", "-q", "--hard", remote_tip)
            raise task_branch.Stop(SIGN_FAILED, f"SIGN_FAILED the push was refused — {branch} moved on "
                                                f"{remote} meanwhile? Restored, run again.\n{push.stderr.strip()}")
        _git(work, "fetch", "-q", remote)
    finally:
        if temporary:
            subprocess.run(["git", "-C", home, "worktree", "remove", "--force", temporary], capture_output=True)
    return len(pending)


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__.strip(), file=sys.stderr)
        return 1
    key, rest, options, squash = argv[0], argv[1:], {}, False
    while rest:
        if rest[0] == "--squash":
            squash, rest = True, rest[1:]
        elif rest[0] in ("--into", "--area", "--workspace") and len(rest) >= 2:
            options[rest[0][2:]] = rest[1]
            rest = rest[2:]
        else:
            issue.die(__doc__.strip())
    if not os.path.exists(issue.CONFIG_PATH):
        issue.die(f"config not found: {issue.CONFIG_PATH}")

    import task_branch
    import tracker as tracker_module

    config = issue.load_config()
    try:
        tracker = tracker_module.open_tracker(config)
        data = tracker.read(key)
    except tracker_module.Unsupported as e:
        issue.die(str(e), 2)
    except (tracker_module.TrackerError, issue.JiraError) as e:
        issue.die(str(e))
    area = options.get("area") or next((l[len("area:"):] for l in data["labels"] if l.startswith("area:")), None)
    settings = task_branch.Settings(area)
    destination = destination_of(data, settings, options.get("into"))
    branch = settings.branch(key)
    if not required(config, destination):
        print(f"NOT_REQUIRED {destination} is not in vcs.human_prs — the pipeline opens that PR itself")
        return 0

    statuses = config["tasks"]["workflow"]["statuses"]
    try:
        # An epic is signed whole and last: signing rewrites its branch, and a
        # child PR still open into it would stay on the old history.
        open_children = tracker.search(parent=key, status_not=statuses["done"])
    except (tracker_module.TrackerError, issue.JiraError) as e:
        issue.die(str(e))
    if open_children:
        issue.die(f"SIGN_FAILED {key} has children not done yet: "
                  f"{', '.join(r['key'] + ' (' + r['status'] + ')' for r in open_children)} — "
                  f"sign once they are merged into {branch}", SIGN_FAILED)

    try:
        count = sign(key, data, settings, destination, squash, options.get("workspace"), area)
    except task_branch.Stop as stop:
        issue.die(str(stop), stop.code)
    except task_branch.GitError as e:
        issue.die(f"SIGN_FAILED {e}", SIGN_FAILED)
    print(f"SIGNED {key}: {count} commit(s) on {branch} for {destination}" if count
          else f"ALREADY_SIGNED {branch} has no unsigned commit over {destination}")

    import vcs as vcs_module
    import worktree

    try:
        remote_url = vcs_module.git_remote_url(worktree.area_workspace(area), settings.remote)
    except vcs_module.VcsError:
        remote_url = ""
    link = pr_link(remote_url, branch, destination)
    tip = task_branch.git(worktree.area_workspace(area), "rev-parse", f"{settings.remote}/{branch}")
    opening = f"open the PR {branch} → {destination}: {link}" if link else f"open the PR {branch} → {destination}"

    if data["status"] == tracker.status_name("awaiting_sign"):
        # The issue moves on as if its PR had been opened: a task waits for the
        # merge (`dma board reconcile` finds the human's PR by its branch), an
        # epic for the human's word that it works on production.
        is_group = key in {r["key"] for r in tracker.search(status=tracker.status_name("awaiting_sign"), kind="group")}
        target = "awaiting_ops" if is_group else "awaiting_merge"
        # Written as the human's act, as board.py writes a merge or a decline.
        tracker.set_status(key, target)
        tracker.add_comment(key, f"🤖 user (sign): signed {branch} at {tip}; the human opens the PR — {opening}")
        print(f"status: {data['status']} → {tracker.status_name(target)}")
    print(f"NEXT {opening}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

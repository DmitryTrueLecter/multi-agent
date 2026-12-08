"""dma review — the review stage: parallel read-only roles, one decision.

    dma review report  <KEY> --role <role> --verdict pass|bounce (--body-file <path> | --body -)
    dma review resolve <KEY>

`report` is how a review role ends: it posts the role's report as a comment
whose first line is machine-readable — `🤖 review/<role> (<area>): verdict=PASS round=N`
— and touches nothing else: no status, no label, no PR. `resolve` is run by the
orchestrator once every role of the stage has reported for the current round,
and applies the rule, never a judgement:

    every role PASS            → verify the remote tip, open the PR, park at awaiting_merge
                                 (into a vcs.human_prs branch: park at awaiting_sign —
                                 the human signs with `dma sign` and opens the PR)
    any role BOUNCE            → one handoff to dev carrying every role's section
    round == stages.review.max_rounds and any BOUNCE → handoff to team-lead (on_hold)

A round is the reports posted since the last bounce the stage issued. Exit codes:
The first word of the output names the outcome the caller acts on: `RESOLVED`,
`REVIEW_INCOMPLETE` (a role has not reported this round, exit 6), `REMOTE_MISSING` /
`REMOTE_BEHIND` (the remote does not hold the reviewed tip, exit 14, task handed to dev),
`PR_FAILED`, `NO_BACKEND`. Exit codes are the contract for scripts and tests; prompts key on the word.
"""

import os
import re
import sys

import issue
import stages

REVIEW_INCOMPLETE = 6
REPORT_RE = re.compile(r"^🤖 review/(?P<role>[\w-]+) \((?P<area>[^)]*)\): verdict=(?P<verdict>PASS|BOUNCE) round=(?P<round>\d+)\s*$", re.M)
BOUNCE_RE = re.compile(r"^🤖 review \([^)]*\): handoff → (dev|team-lead)", re.M)


def parse_options(argv, allowed):
    options, i = {}, 0
    while i < len(argv):
        if argv[i] not in allowed or i + 1 >= len(argv):
            issue.die(__doc__.strip())
        options[argv[i]] = argv[i + 1]
        i += 2
    return options


def area_of(data):
    return next((l[len("area:"):] for l in data["labels"] if l.startswith("area:")), "-")


def current_round(comments):
    """1 + the bounces the stage has already issued. `comments` newest first."""
    return 1 + sum(1 for c in comments if BOUNCE_RE.search(c.get("body") or ""))


def reports_this_round(comments):
    """Newest report per role since the last bounce. `comments` newest first."""
    found = {}
    for comment in comments:
        body = comment.get("body") or ""
        if BOUNCE_RE.search(body):
            break
        match = REPORT_RE.search(body)
        if match and match.group("role") not in found:
            found[match.group("role")] = {
                "verdict": match.group("verdict"),
                "body": body[match.end():].strip(),
            }
    return found


# ------------------------------------------------------------------ report

def cmd_report(tracker, config, key, argv):
    stage = stages.review(config)
    options = parse_options(argv, ("--role", "--verdict", "--body-file", "--body"))
    role, verdict = options.get("--role"), (options.get("--verdict") or "").lower()
    if role not in stage["roles"]:
        issue.die(f"unknown review role '{role}'; stages.review.roles = {', '.join(stage['roles'])}")
    if verdict not in ("pass", "bounce"):
        issue.die("--verdict must be pass or bounce")
    if "--body-file" in options:
        body = issue.read_body("@" + options["--body-file"]).strip()
    elif "--body" in options:
        body = issue.read_body(options["--body"]).strip()
    else:
        issue.die("the report body is required: --body-file <path> or --body -")
    if not body:
        issue.die("the report body is empty")

    data = tracker.read(key)
    round_no = current_round(data["comments"])
    header = f"🤖 review/{role} ({area_of(data)}): verdict={verdict.upper()} round={round_no}"
    tracker.add_comment(key, f"{header}\n\n{body}")
    if "--body-file" in options:
        os.remove(options["--body-file"])    # the comment is the record; nothing stays in the worktree
    print(f"REPORTED {key}: role={role} verdict={verdict.upper()} round={round_no}")


# ------------------------------------------------------------------ resolve

def cmd_resolve(tracker, config, key):
    stage = stages.review(config)
    data = tracker.read(key)
    comments = data["comments"]
    round_no = current_round(comments)
    reports = reports_this_round(comments)
    missing = [r for r in stage["roles"] if r not in reports]
    if missing:
        issue.die(f"REVIEW_INCOMPLETE {key}: no report this round from {', '.join(missing)}", REVIEW_INCOMPLETE)

    sections = "\n\n".join(f"## {role}: {reports[role]['verdict']}\n\n{reports[role]['body']}"
                           for role in stage["roles"])
    bounced = [r for r in stage["roles"] if reports[r]["verdict"] == "BOUNCE"]

    if not bounced:
        return approve(tracker, config, key, data, sections)
    if round_no >= stage["max_rounds"]:
        body = (f"Review round {round_no} of {stage['max_rounds']} still bounces ({', '.join(bounced)}); "
                f"the task needs a decision, not another round.\n\n{sections}")
        issue.cmd_handoff(tracker, config, key, "team-lead", body)
        print(f"RESOLVED {key}: round {round_no} bounced by {', '.join(bounced)} → team-lead (max_rounds reached)")
        return 0
    issue.cmd_handoff(tracker, config, key, "dev", f"Review round {round_no}: fix every section below, then hand off again.\n\n{sections}")
    print(f"RESOLVED {key}: round {round_no} bounced by {', '.join(bounced)} → dev")
    return 0


def approve(tracker, config, key, data, sections):
    """Approval, as one function: remote holds the reviewed tip → PR → park.
    Into a `vcs.human_prs` branch it parks in awaiting_sign instead: the human
    signs with `dma sign` and opens the PR."""
    import checks
    import signing
    import task_branch
    import vcs as vcs_module

    area = area_of(data)
    settings = task_branch.Settings(None if area == "-" else area)
    workspace = checks.task_workspace(key, None if area == "-" else area)
    if not os.path.isdir(workspace):
        issue.die(f"no worktree at {workspace}; the stage reviews a prepared work area")
    try:
        task_branch.verify_remote(workspace, settings, key)
    except task_branch.Stop as stop:
        issue.cmd_handoff(tracker, config, key, "dev", f"The remote does not hold the reviewed tip:\n\n{stop}")
        issue.die(f"RESOLVED {key}: {stop} → dev", stop.code)
    tip = task_branch.git(workspace, "rev-parse", "HEAD")

    parent = data["parent"]
    destination = settings.branch(parent["key"]) if parent and parent["type"] == "group" else settings.dev_branch
    if signing.required(config, destination):
        # A PR into this branch is the human's: they sign the branch and open it.
        issue.cmd_handoff(tracker, config, key, "awaiting_sign",
                          f"Approved. A PR into {destination} is the human's: `dma sign {key}` signs "
                          f"{settings.branch(key)}, then the human opens the PR.\n\n{sections}")
        print(f"RESOLVED {key}: all roles PASS → awaiting_sign "
              f"(PR into {destination} is the human's: dma sign {key}, then open it)")
        return 0
    body = f"{sections}\n\n---\n**Local checkout:** `just task {key}`"
    try:
        host = vcs_module.open_vcs(workspace, issue.MCP_PATH, settings.remote)
        url = host.create_pull_request(settings.branch(key), destination, f"{key} {data['title']}", body)
    except vcs_module.Unsupported as e:
        issue.die(str(e), 2)
    except vcs_module.VcsError as e:
        tracker.add_comment(key, f"🤖 review ({area}): PR could not be opened, task stays in review.\n\n{e}")
        issue.die(f"PR_FAILED {e}")

    comment = f"{url}\n\n{sections}\n\nLocal checkout: just task {key}\nApproved tip: {tip}"
    issue.cmd_handoff(tracker, config, key, "awaiting_merge", comment)
    print(f"RESOLVED {key}: all roles PASS → PR {url} → awaiting_merge")
    return 0


# ------------------------------------------------------------------ main

def main(argv):
    if len(argv) < 2 or argv[0] not in ("report", "resolve"):
        print(__doc__.strip(), file=sys.stderr)
        return 1
    command, key, rest = argv[0], argv[1], argv[2:]
    if not os.path.exists(issue.CONFIG_PATH):
        issue.die(f"config not found: {issue.CONFIG_PATH}")
    import tracker as tracker_module

    config = issue.load_config()
    try:
        tracker = tracker_module.open_tracker(config)
    except tracker_module.Unsupported as e:
        issue.die(str(e), 2)
    except tracker_module.TrackerError as e:
        issue.die(str(e))
    try:
        if command == "report":
            cmd_report(tracker, config, key, rest)
            return 0
        return cmd_resolve(tracker, config, key)
    except tracker_module.TrackerError as e:
        issue.die(str(e))
    except issue.JiraError as e:
        issue.die(str(e))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

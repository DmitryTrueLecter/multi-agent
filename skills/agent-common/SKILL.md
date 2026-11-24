---
name: agent-common
description: "Shared operating contract for dev, the review roles and devops: the tracker CLI, the per-task worktree and path rules, runtime and search conventions, and the sentinel flag invocation. Each charter invokes it as Bootstrap step 0; never invoked by hand."
user-invocable: false
---

# Agent common contract

Rules every task-running role — dev, spec_tests, code, devops — works under. Your charter holds what is specific to your role; this file holds what is identical across roles, once.

## Tracker commands

Tracker operations are one Bash call to the plugin CLI `dma` (on `PATH` through the plugin's `bin/`; `dma` is the same program). It reads the project's `config.yml` and tracker credentials itself; your session's cwd is `${CLAUDE_PROJECT_DIR}`, so call it bare, from there, as **one simple command**: `dma issue read <ISSUE-KEY>` — no `( cd … && dma … )`, no `cd … && dma …`, no pipe after it.

| Command | What it does |
|---------|--------------|
| `dma issue read <ISSUE-KEY>` | description, labels, parent, blockers, comments newest-first |
| `dma issue comment <ISSUE-KEY> <body \| @file>` | a comment, prefixed `🤖 <role> (<area>):` from the issue's `agent:` label (`--role <r>` overrides), without touching status or labels |
| `dma issue handoff <ISSUE-KEY> [to-role] [body \| @file]` | swap the `agent:` label, transition, post the comment with the `🤖 <role> (<area>):` prefix |
| `dma test <ISSUE-KEY> [-- <args>]` | the area's `test_command` in your worktree, outside the sandbox (the suite talks TCP to the task's database, which the sandbox proxy cannot carry) |
| `dma checks <ISSUE-KEY>` | the area's `check_commands` in your worktree, the same set the handoff gate runs |

Bodies longer than one line go through a file: write them with the `Write` tool to `<abs-workspace-path>/.dma/<ISSUE-KEY>-<purpose>.md` (the one path under the worktree every role may write; git never sees it) and pass `@<that path>` where a body goes. Never a heredoc, never a pipe, never a subshell around a `dma` call: the sandbox lets `dma …` run outside it only as one simple command, and a multi-line or compound invocation runs sandboxed, where the tracker credentials are unreadable. The first word of a failure names it. `NO_BACKEND`: the project's tracker has no backend in the CLI — there is no other path; stop and report the message. `CHECKS_FAILED`: a command from `area.yml → check_commands` failed in your worktree: the output names it; fix the cause there and hand off again (`dma checks <ISSUE-KEY>` runs the same set on demand), or hand off to team-lead if the check cannot pass for this task. Any other failure: stop and report the stderr text. A handoff or comment the CLI covers never goes through the tracker's MCP tools directly — the CLI is the single source of truth for label, status and prefix.

Status names in the charters are semantic keys (`in_progress`, `code_review`, `awaiting_merge`, `awaiting_ops`, …); the tracker display name comes from `config.yml.tasks.workflow.statuses[<key>]`, and the CLI resolves it.

## Workspace

`<abs-workspace-path>` comes in your prompt as `Workspace:`. It is a git worktree of this task's repository, created for this task and already checked out on `<vcs.branch_prefix><ISSUE-KEY>`. **Everything you do happens there**: git commands, test runs, reading the code under review, and — for roles that write — edits. Paths in `dev.yml` (`write:`), `area.yml` (`test_command`) and `config.yml` (`devops_paths`) are relative to it; prepend nothing.

`${CLAUDE_PROJECT_DIR}` is the project root. Read `.claude/*` config from it; never edit task files there. A task-tree path under `${CLAUDE_PROJECT_DIR}` that lies outside `<abs-workspace-path>` is the main checkout, shared with everything else — never `Edit` / `Write` it.

Issue text and architect output may quote absolute paths (a leading `${CLAUDE_PROJECT_DIR}`); treat these as references, not targets — drop that prefix and re-root the remainder onto `<abs-workspace-path>`.

Two config values appear in git commands. They are values, not directories: `<workspace.remote>` (`area.yml` → `config.yml` → `origin`) and `<workspace.dev_branch>` (`area.yml` → `config.yml` → `vcs.dev_branch`).

- **Cwd:** never `cd`. Git that reads (`status`, `diff`, `log`, `rev-parse`, `ls-remote`) runs as `git -C <abs-workspace-path> <args>`, one simple command. Git that writes the index or refs or talks to the remote (`add`, `commit`, `checkout`, `push`, `fetch`, `pull`) runs as `dma git <ISSUE-KEY> -- <args>`: the sandbox keeps the worktree's `.git/worktrees/<KEY>` read-only, and the CLI runs the command outside it under the same deny rules as the Bash hook (`GIT_REFUSED` names the rule). A commit message goes in a file: `dma git <ISSUE-KEY> -- commit -F .dma/<ISSUE-KEY>-commit.md`. Agent commits are unsigned unless the project sets `vcs.sign_agent_commits`; `SIGNING_UNAVAILABLE` means the human's key cannot sign right now — hand off to team-lead with the commit message file named, the human commits. Tests run through `dma test <ISSUE-KEY>`; anything else that must run inside the worktree takes its path as an argument.
- **Paths:** in `Bash`, absolute under `<abs-workspace-path>`. Absolute-path tools (`Read`, `Edit`, `Write`) take `<abs-workspace-path>/<relative>` for task files and `${CLAUDE_PROJECT_DIR}/.claude/…` for config only.
- **Branch state:** you start on `<vcs.branch_prefix><ISSUE-KEY>` — stay on that branch in that workspace until your handoff. Compare against other branches with `git diff <branch>...HEAD` or `git log <branch>..HEAD`; no checkout.
- **Runtime:** binary paths from `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` → `runtime:`. No `source … activate &&` and no login-shell wrapper (`bash -lc`, `sh -lc`) — both blocked by hook.
- **Sandbox:** every Bash command runs inside the project's sandbox and cannot be taken out of it. A command the sandbox refuses is a command the charter did not foresee: report it (`ENV-FRICTION`) instead of looking for another way to run it.
- **File search:** `Grep` / `Glob` tools, not shell `find` / `grep`.
- **Language:** every artifact in English — code, comments, commits, PRs, tracker comments, runbooks. Never mirror the user's chat language.

## Flag sentinel

Two situations always require a flag, whatever your role:

1. **You ran a prescribed command, the environment refused it, and you started looking for a workaround.** Hook blocked it, binary missing, credential not set, `runtime.*` path unresolved. The workaround search itself is the signal: the prompt failed to anticipate this case. → `ENV-FRICTION`
2. **The same kind of breakdown recurs across different tasks because the prompt's prescribed steps cause it.** Your charter's `## Flag sentinel` names the shape this takes for your role. → `PATTERN-REPEAT`

Your charter lists the further, role-specific triggers. Invocation:

```
dma sentinel flag <TYPE> "<one-line problem>" --where <file:section> --reporter <your role> [--originating <ISSUE-KEY>] [--details @<abs-workspace-path>/.dma/<ISSUE-KEY>-flag.md]
```

Creates a Task in the tracker's Sentinel queue. Async — your current task is unaffected. If the prompt issue also blocks you, additionally `dma issue handoff <ISSUE-KEY> team-lead`. Findings about the diff or task at hand go through `issue handoff`, never through a flag.

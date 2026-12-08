---
description: "Show task board status: in progress, blocked, next up"
---

Show the current state of the task board.

**Setup:** Read `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` to get `tasks.project_key` and `tasks.workflow.statuses` (semantic key → tracker display name). Resolve every `<statuses.X>` reference below through that map.

Make the following `dma board list` calls and present a summary:

1. **Overview** — run these 7 queries in parallel and combine:
   - `dma board list --status <statuses.in_progress>`
   - `dma board list --status <statuses.on_hold>`
   - `dma board list --status <statuses.code_review>`
   - `dma board list --status <statuses.to_do>`
   - `dma board list --status <statuses.awaiting_merge>`
   - `dma board list --status <statuses.awaiting_ops>`
   - `dma board list --status <statuses.awaiting_sign>` — only when `vcs.human_prs` is set

   Report total counts per status. Include `awaiting_merge`, `awaiting_ops` and `awaiting_sign` even though tasks there carry no `agent:` label — the status is the queue signal.

2. **On hold** — from the `on_hold` results: list tasks with `agent:team-lead` (key, summary, area/agent labels) — these need attention first!

3. **Awaiting merge** — from the `awaiting_merge` results: list every task (key, summary, area). The user merges or declines the PR; `dma board reconcile` reconciles the result on the next `/dma:run`.

3a. **Awaiting signature** — from the `awaiting_sign` results: list every task and Epic (key, summary). The user runs `dma sign <KEY>` in their own terminal (their key's PIN and touch), then opens the PR from the link it prints.

4. **Awaiting ops** — from the `awaiting_ops` results, split by issue type. Tasks: list key and summary — the runbook is in the issue comments; the user executes it, then closes it manually via `dma issue handoff <KEY> done`. Epics: list key, summary and days waiting — these are integrated and deployed-or-deploying, and close on the user's confirmation that they work on production.

5. **In progress** — from the `in_progress` results: group by `agent:` label (shows who is doing what right now).

6. **Code Review** — list from the `code_review` result set (key, summary, area/agent labels).

7. **Next up** — from the `to_do` results: list tasks ready to launch (blocking links all `done`), grouped by agent — `agent:team-lead` (coordination — surface first), `agent:dev`, `agent:devops`.

8. **Recently completed** — `dma board list --status <statuses.done>` — show last 3-5 tasks (sort by last-updated descending).

Keep it concise. This is a status check, not a full board dump.

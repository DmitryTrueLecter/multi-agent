---
description: "Run a task through the agents: /dma:run [<ISSUE-KEY>] (full cycle) | /dma:run step [<ISSUE-KEY>] (one stage) | /dma:run all | /dma:run dev | /dma:run <area/role>"
---

Launch a subagent to work on a tracker task.

**Setup:** Read `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` to get `tasks.project_key`, `tasks.workflow.statuses` (semantic key → tracker display name), and known areas (scan `${CLAUDE_PROJECT_DIR}/.claude/dma/areas/` subdirectory names). Resolve every `<statuses.X>` reference below through that map. Tracker and VCS operations go through the plugin CLI `dma`, on `PATH` through the plugin's `bin/`: call it bare, as one simple command, never through a subshell, a pipe or a heredoc (the sandbox excludes exactly that form; any other form runs sandboxed, where the credentials are unreadable). Multi-line bodies go through a file written with the `Write` tool and passed as `@<path>`. `NO_BACKEND` in the output means the project's tracker or VCS host has no backend in the CLI — stop and tell the user; there is no fallback. `CONFIG_OUTDATED` means the project's `config.yml` is on an older schema than this plugin: nothing runs until the user stops the agents and runs `dma migrate all` — print the line and stop; do not work around it. No direct tracker or VCS MCP calls in this command.

**Usage patterns:**

| Command | What it does |
|---------|-------------|
| `/dma:run` | Pick the highest-priority claimable task and run it through the **full cycle** |
| `/dma:run <ISSUE-KEY>` | Full cycle for this task, from its current status |
| `/dma:run <KEY-1> <KEY-2>` | A full cycle per task, in parallel, each advanced on its own notifications |
| `/dma:run all` | Full cycles until the board is clear |
| `/dma:run step` | Pick the highest-priority claimable task and run **one stage** |
| `/dma:run step <ISSUE-KEY>` | One stage for this task (the role its `agent:` label names) |
| `/dma:run dev` | One stage: first available `to_do` task for **any** area's dev |
| `/dma:run review` | One stage: first available `code_review` task of the review stage |
| `/dma:run devops` | One stage: first available `to_do` task labelled `agent:devops` |
| `/dma:run sentinel` | One stage: first available `to_do` task labelled `agent:sentinel` |
| `/dma:run <area>/dev` | One stage: first available `to_do` task for that area's dev |
| `/dma:run <area>/<role> <ISSUE-KEY>` | One stage: a specific role on a specific issue (override role) |
| `/dma:run pipeline [<ISSUE-KEY>]` | Synonym of the full cycle, kept for one release; `/dma:run [<ISSUE-KEY>]` is the form to use |

The full cycle is the default because that is what a task is expected to do: go from `to_do` to a PR with nobody driving it stage by stage. A single stage is for re-running or debugging one role, hence the explicit `step` word and the role shortcuts.

**Role → queue mapping** (each role picks from one queue and claims by transitioning to `in_progress`):

| Role | Picks from status | Issue type |
|------|------------------|------------|
| `team-lead` | `to_do` | Task (coordination — sentinel-routed, scaffolding) |
| `team-lead` | `on_hold` | Task (decision needed) |
| `team-lead` | `code_review` | Epic (final epic close-out) |
| `sentinel` | `to_do` | Task (prompt-deliverable in area scope) |
| `review` | `code_review` | Task — the review stage (`config.yml → stages.review`): every role of the stage, in parallel |
| `dev` | `to_do` | Task |
| `devops` | `to_do` | Task |

The `agent:` label disambiguates queues that share a status: `code_review` splits into `agent:review` (Task, the review stage) and `agent:team-lead` (Epic); `to_do` splits into `agent:team-lead` (coordination), `agent:sentinel` (prompt-deliverable), `agent:dev` (application), and `agent:devops` (infra).

**Claim model.** Pickup = `dma issue claim <KEY>`, which transitions the task to `statuses.in_progress`. That transition is the atomic claim — the tracker rejects the second runner because the workflow disallows `in_progress` → `in_progress`, and the command prints `CLAIM_FAILED` without retrying. Every queue JQL filters by pre-claim status (`to_do` / `code_review` / `on_hold`), so a claimed task disappears from every queue automatically.

## PR feedback reconciliation (pre-flight, runs first in every mode)

Reviewer-approved tasks sit in `statuses.awaiting_merge` until the user merges or declines the PR in the VCS platform. Before searching for the next task to run, this pre-flight syncs those user decisions into the issue tracker.

**When to run.** As the very first step of every `/dma:run` invocation — full cycle, step mode, all mode, role shortcut. On `/dma:run all`, re-runs before each iteration's task pickup.

Run `dma board reconcile` — one Bash call. It finds the tasks sitting in `<statuses.awaiting_merge>`, matches each to the newest pull request on its branch, and applies the decision (declined → `agent:dev` + `to_do`; merged → `done`, with the stale-tip guard and group close-out). It reads `config.yml` and the credentials itself. `NO_BACKEND` in the output means the project's tracker or VCS host has no backend (the message names it) — stop and tell the user; there is no other path, and skipping the pre-flight would leave merged work unreconciled. Any other failure: stop and report the stderr. Single-PR failures are logged and skipped, and the next pre-flight retries them.

## Stuck task pre-flight (runs after PR feedback reconciliation, before queue search)

A task in `<statuses.in_progress>` with an `agent:<role>` label is either being worked on right now (this session or another) or was abandoned mid-flight by an externally-terminated subagent (usage limit, sandbox kill, OOM). The tracker alone cannot tell the two apart, and this session's `TaskList` only sees its own subagents. This pre-flight surfaces ambiguous tasks and asks the user — it never rolls back automatically.

**When to run.** Once per `/dma:run` invocation, immediately after the PR-feedback pre-flight, before the first queue search. Runs in every mode (`/dma:run`, `/dma:run <KEY>`, `/dma:run step …`, `/dma:run all`, role shortcut). On `/dma:run all`, does **not** re-run before each iteration — within a single invocation, the only new in-progress tasks are ones this session just spawned.

1. **List in-progress tasks** — one call, the `agent:<role>` label is in the output:
   ```
   dma board list --status <statuses.in_progress>
   ```

2. **Cross-reference with this session's live subagents** via `TaskList`. Every spawn prompt from "Steps" contains the issue key (`Issue: <KEY>`, `Coordination task: <KEY>`, `On Hold task: <KEY>`, `Group close-out: <KEY>`). A task is **active in this session** when some live `TaskList` entry's prompt mentions its key.

3. **Ambiguous tasks** are the in-progress tasks with no matching live subagent in this session. They are either running in another session or truly stuck after external termination.

4. **If no ambiguous tasks**, continue silently to queue search.

5. **If there are ambiguous tasks**, report them and wait for a per-task decision:
   ```
   ⚠ In-progress tasks with no live subagent in this session:
     - <KEY-1> (agent:<role>, area:<area>, claimed <duration> ago) — branch <branch>: <clean | N uncommitted files, M unpushed commits>
     - <KEY-2> ...
   For each, choose: roll back to <statuses.to_do> / leave alone.
   ```

   - **Roll back** — transition the task to `<statuses.to_do>`, keep the `agent:<role>` label, post a comment `🤖 team-lead: stuck-task recovery — external termination suspected, returned to queue.` The task re-enters normal queue pickup on the next iteration. If the branch shows uncommitted files or unpushed commits, repeat the warning with the file list and re-confirm before transitioning — the work survives in the branch, and the next dev that picks the task up decides what to do with it.
   - **Leave alone** — no tracker change; skip this task for the current `/dma:run` invocation. Use when the task is likely running in another session.

6. **Recency hint.** Tasks claimed within the last few minutes are almost certainly running in another session; tasks claimed hours or days ago are almost certainly stuck. Show the duration so the user has the signal — do not act on it automatically.

## Waiting for the user's signature (runs after the stuck-task pre-flight)

When `config.yml → vcs.human_prs` is set, a task or Epic whose PR would go into one of those branches stops in `<statuses.awaiting_sign>`: the PR is the user's to open, after they sign the branch with their own key. No agent works on it, and nothing else surfaces it, so report it here, once per `/dma:run` invocation:

```
dma board list --status <statuses.awaiting_sign>
```

Empty result → continue silently. Otherwise:

```
⚠ Waiting for your signature (run in your own terminal — the key asks for the PIN and a touch):
  - <KEY>: <summary> → dma sign <KEY>
Then open the PR from the link it prints.
```

Never run `dma sign`, never open these PRs, never move these issues: all three are the user's.

## Epics awaiting production confirmation (runs after the stuck-task pre-flight)

An Epic whose integration PR is open sits in `<statuses.awaiting_ops>` until the user confirms it works on production (`skills/team-lead-epic-closeout` step 7). Nothing else surfaces it, so report it here, once per `/dma:run` invocation:

```
dma board list --status <statuses.awaiting_ops> --type group
```

Empty result → continue silently. Otherwise list one line per Epic — key, summary, days since last update — and state what closes it:

```
⚠ Epics awaiting your production confirmation:
  - <EPIC-KEY> (<N> days): <summary>
Deployed and working → dma issue handoff <EPIC-KEY> done "<what you verified>"
```

Report and continue to queue search; the Epic blocks nothing and the answer can come whenever the user has it.

## Work area (called by step 7)

Every agent that operates on a specific branch's state — dev, the review roles, devops, sentinel Mode: task, team-lead at epic close-out — works in a git worktree of its own under `.worktrees/<KEY>`, checked out on the task branch. That isolates the working tree per task / epic so parallel agents on different keys do not collide.

**When called.** Step 7 prepares the area once per agent about to be spawned, **before** the spawn: the spawn prompt has to carry the path. For task-scoped agents the key is the task `ISSUE-KEY`; for team-lead epic close-out it is the `EPIC-KEY`, once per area-repo touched by the epic (see below).

```
dma workspace prepare <ISSUE-KEY>
```

One argument. The command reads the issue once and takes the rest from it: the `area:` label gives the checkout to work from, `parent` gives the base branch (an epic branch when the parent is a group), and the `agent:` label gives the role — dev, devops and sentinel may cut the task branch; for the review roles a branch dev never pushed stops here instead of handing them an empty one.

One call, one outcome: the worktree is created (or reused as it stands — no reinstalling dependencies on a re-claim), the project's `worktree.link_paths` are linked and `worktree.setup_commands` run on a fresh one, the epic branch is synced when the task is fresh and epic-parented, and the task branch is cut or checked out. The last line is `workspace: <abs-path>` — pass it to the agent as `Workspace:`.

A failure — nothing is ready, so **do not spawn**. The first word of the output names the case; every case below also **records the block on the task**, so the board shows why it stalled instead of leaving it `in_progress` with nobody working on it:

| Output | Meaning | What to do |
|------|---------|-----------|
| `EPIC_MISSING` | the epic branch is not on the remote | create it — `dma branch create-epic <EPIC-KEY> --area <area>` — then re-run the prepare. If it cannot be created, park the task: `dma issue handoff <ISSUE-KEY> team-lead "Epic branch missing on remote. Expected: <vcs.branch_prefix><EPIC-KEY>. <output>"` |
| `SYNC_CONFLICT` | `ARCH-EPIC-SYNC` conflict; the merge is aborted, nothing was pushed | the epic branch and `<dev_branch>` have diverged and resolving it is not this task's job: `dma issue handoff <ISSUE-KEY> team-lead "ARCH-EPIC-SYNC drift detected. <output>"`, then schedule a merge-resolution task |
| `REF_ABSENT` | the task branch or its base is missing on the remote | `dma issue handoff <ISSUE-KEY> team-lead "ref absent in workspace: <output>"` — the same route the agents used to take, because the cause may be a missing base branch rather than a dev who forgot to push |
| `WORKTREE_FAILED`, `SETUP_FAILED` | git refused, or a `setup_commands` step failed | the output names it. A setup failure leaves the worktree unprovisioned and the next prepare finishes it, so fix the cause (network, missing binary) and re-run; a git refusal usually means the branch is checked out in another worktree and the user closes it |

### Multi-repo team-lead epic close-out

When step 7 prepares a `team-lead` epic close-out spawn, the worktree is created in **every area-repo touched by the epic's children**, not just one.

1. Collect the set of areas touched by the epic — call `dma board list --parent <EPIC-KEY>` and union the `area:<area>` labels of the children.
2. For each area in that set, run `dma workspace prepare <EPIC-KEY> --area <area>` — the epic itself carries no `area:` label, so name the area explicitly here. Each iteration produces one worktree under that area-repo's `.worktrees/<EPIC-KEY>/`. Team-lead checks out branch `<vcs.branch_prefix><EPIC-KEY>` inside each per its agent prompt.
3. Pass the full list to team-lead as `Workspaces: <area1>=<abs-worktree-path-1>;<area2>=<abs-worktree-path-2>;…` (see step 9 spawn shape).

### Cleanup

`dma issue handoff <KEY> done` gives the work area back (it looks in every area's checkout). `/dma:run` does not clean up on its own. Orphaned work areas (task closed via UI, the PR-feedback pre-flight skipped, etc.) surface in `/dma:sentinel healthcheck` (HC-WT-001).

## Task pickup (no key given)

```
dma issue claim --any
```

The command walks the queues in the priority order of the **Role → queue mapping** table, skips tasks whose blockers are not all `done`, claims the first it can, and prints `role:`, `area:` and the full issue. `QUEUE_EMPTY` or `BOARD_CONTENDED` means nothing is claimable — the output says why (empty queues, which tasks were skipped as blocked, or that another runner won every race). Report that and stop. On success the claim is the stage's claim (step 6 of "Steps" is done): continue from step 7 with the `role`, `area` and key the command printed.

## Full cycle (`/dma:run [<ISSUE-KEY>]`; `/dma:run pipeline [<ISSUE-KEY>]` is a synonym)

Run one task from its current status until it reaches a status no agent role drives.

0. **Run pre-flights** — `dma board reconcile` (see "PR feedback reconciliation" above), then the stuck-task scan (see "Stuck task pre-flight" above).

1. **Find the task:** the given `ISSUE-KEY`, or "Task pickup" above when none was given. With several keys, run one cycle per key: spawn every first stage in the same response and advance each cycle on its own notifications.

2. **Run the stage for the current status** through "Steps" below (claim, prepare, spawn, wait, result line). Status and `agent:` label pick the stage:

   | Status + label | Stage |
   |---|---|
   | `to_do` + `agent:dev` | `dev` |
   | `code_review` + `agent:review` | the review stage: every role in parallel, then `dma review resolve` |
   | `code_review` Epic + `agent:team-lead` | epic close-out |
   | `to_do` + `agent:devops`, `agent:sentinel` or `agent:team-lead` | that role, once: what follows is human-driven (`awaiting_ops`, `awaiting_merge`) or the task was a coordination step |
   | `on_hold` | team-lead triage, once: it ends with an analysis and a proposal for the user, who decides. Nothing to continue automatically |

3. **After the stage's result line**, re-read the issue with `dma issue read <KEY>` and route on the new status:
   - `to_do` or `code_review` → next stage, from step 2. A send-back (review → dev) is a stage like any other.
   - `awaiting_merge`, `awaiting_ops` or `done` → the cycle is complete. Report `◆ <KEY> cycle complete — <status><, PR url when one was opened>`.
   - `awaiting_sign` → the cycle is complete up to the user's part. Report `◆ <KEY> waiting for your signature — dma sign <KEY>, then open the PR`.
   - `on_hold` reached during the run → report `◆ <KEY> parked — <one line from the handoff comment>` and stop. The user decides; `/dma:run <KEY>` then runs the triage.
   - still `in_progress` with an `agent:` label after a clean completion → the role ended without a handoff. Report `✗ <KEY> stalled — <role> finished without moving the task` and stop; the stuck-task pre-flight surfaces it next time.

4. **Round guard.** The review stage's `max_rounds` (config, default 2) ends review ↔ dev ping-pong by handing the task to team-lead, so the cycle ends by the rule above.

## Step mode (`/dma:run step [<ISSUE-KEY>]`, role shortcuts)

One stage, then stop: the given task's current stage, or the first claimable task's ("Task pickup" for `step` alone, the role's own queue for a shortcut). Steps 0–10 of "Steps" and nothing after the result line. For re-running or debugging one role; the full cycle is the normal form.

## All mode (`/dma:run all`)

Full cycles until the board is clear.

1. **Run pre-flights** — `dma board reconcile` (see "PR feedback reconciliation" above) runs before each iteration; the stuck-task scan (see "Stuck task pre-flight" above) runs only on the first iteration.
2. "Task pickup" for the next task.
3. Run its **full cycle**.
4. When the cycle ends (complete, parked or stalled), go back to step 1.
5. Stop when the pickup reports `QUEUE_EMPTY`.
6. Report a summary of what was completed.

**Guard**: after **3 consecutive** parked or stalled cycles, stop and report — the board likely needs human attention.

## Stop semantics

Subagents launched by `/dma:run` always run in **background mode** (see step 9 in "Steps"), so this main session is responsive to user messages while a subagent works. The user can interrupt the loop at any time.

**Stop intent.** A user message containing `stop`, `abort`, `cancel`, or equivalent phrasing means "kill the current subagent and exit the loop". Be conservative: a permission approval (`yes`, `ok`), a follow-up question, or any other message is **not** stop intent — only act on explicit signals.

**On stop:**

1. Call `TaskStop` with `task_id` set to the `agentId` you captured when spawning the current background subagent.
2. Do **not** spawn the next subagent. Exit the cycle (or all mode) cleanly.
3. Report to the user: `Stopped <ISSUE-KEY> mid-flight. Completed in this run: <list of issues that reached done or terminal state>.`

**Fallback** if `TaskStop` fails or returns an error: do not spawn the next agent, let the current one finish on its own, then exit the loop. Tell the user explicitly: "TaskStop failed — waiting for current subagent to complete, then will exit. New subagents will not be started."

**Kill latency.** `TaskStop` interrupts the subagent at its next decision point — between tool calls, not in the middle of one. If the subagent is currently inside a long-running Bash command (e.g. a slow test suite), it finishes that command first and exits afterwards. In typical multi-agent flows (many short tracker / git / file operations) the kill takes seconds.

## Steps (one stage)

Every mode runs its stages through these steps; the mode decides only what happens after step 10's result line.

0. **Run pre-flights** before parsing arguments — `dma board reconcile` (see "PR feedback reconciliation" above) and stuck-task scan (see "Stuck task pre-flight" above). Both apply even on `/dma:run <ISSUE-KEY>`, so a queued user-decline and any half-claimed in-progress task surface before this run picks anything up. Once per invocation, not per stage.

1. Parse `$ARGUMENTS`:
   - Empty, or one or more issue keys: **full cycle** (see above); with keys, one cycle per key. The role comes from the `agent:` label, the area from the `area:` label.
   - `pipeline` [+ optional key]: synonym of the full cycle.
   - `all`: all mode.
   - `step` [+ optional key]: step mode.
   - `dev`, `review`, `devops`, `sentinel`, `team-lead`, or `<area>/<role>` [+ optional key]: role shortcut, step mode.

2. Find target task(s):
   - If issue keys given: use `dma issue read <KEY>` on each — determine role from `agent:` label and area from `area:` label.
     - `agent:dev` → role is `dev`.
     - `agent:review` → the review stage: every role in `config.yml → stages.review.roles` (default `spec_tests`, `code`).
     - `agent:team-lead` → role is `team-lead`.
     - `agent:sentinel` → role is `sentinel`.
     - `agent:devops` → role is `devops`.
   - If role-only (`dev`, `review`, `devops`, `sentinel`, `team-lead`, or `<area>/<role>`): `dma issue claim --role <role>`. It resolves the queue from the **Role → queue mapping** table, skips blocked tasks and claims the first available one — steps 5 and 6 below are already done; continue from step 7.
   - Take the **first** result only (unless multiple keys given).

3. If no tasks found, report why and stop.

4. Determine area from `area:` label on the issue (e.g. `area:ai` → area is `ai`). No label → area is `-`: in a project without `.claude/dma/areas/` that is the one-area case and every spawn below carries `Area: -`; in a project with areas it is a mislabelled task — the write fence stays closed and the dev escalates, so fix the label first.

5. Verify blocked-by issues are all `done` — the `blocked by:` line of the `issue read` output lists each blocker with its status. If any is unfinished, report and stop. (Queue addressing in step 2 has already applied this filter.)

6. **Claim the task**: `dma issue claim <KEY>` (for every role). On `CLAIM_FAILED` (another runner claimed it first), drop this task and pick the next one. If the queue is now empty, report "board contended, nothing else to take" and stop. On success, the command prints the full task data — no separate read needed.

7. **Prepare the work area** (dev / the review roles / devops / sentinel Mode: task / team-lead epic close-out).
   ```
   dma workspace prepare <ISSUE-KEY>
   ```
   It prints `workspace: <abs-path>` — pass that as `Workspace:` to the agent. The agent arrives in a prepared worktree, already on `<vcs.branch_prefix><ISSUE-KEY>`; it does no branch setup of its own. On a non-zero exit do not spawn — see the table in **Work area** above. For team-lead epic close-out, repeat per area with `--area <area>` and pass the list as `Workspaces:`.

8. **Cwd contract.** Don't let cwd drift between `Agent(...)` spawns. Use a subshell for anything that needs another directory: `( cd <path> && <cmd> )`. Never bare `cd`.

9. Launch **one Agent tool per task** in **background mode** (see "Stop semantics" below). Report `▶ <role> on <ISSUE-KEY> (<area>)`. Use `run_in_background=true`. Capture `agentId` for `TaskStop`.

    The spawn prompt is closed: exactly the fields shown below, nothing appended — no "verification focus", no commands to run, no per-task hints. Everything the agent needs is in the issue, the area config, and its charter; a runtime gate belongs to `area.yml.test_command` (dev runs it, team-lead re-runs it at close-out), never to a prompt line — QA in particular is static-only and treats such a line as a scope leak.

    - `dev`:
      ```
      Agent(
        subagent_type="dma:<role>",
        prompt="Project: ${CLAUDE_PROJECT_DIR}. Area: <area>. Workspace: <abs-workspace-path>. Issue: <ISSUE-KEY>.",
        run_in_background=true,
      )
      ```
    - **review stage** (`agent:review`): one `Agent` call per role in `config.yml → stages.review.roles`, all in the same response so they run in parallel on the same worktree and SHA; capture every `agentId`:
      ```
      Agent(
        subagent_type="dma:<role>",
        prompt="Project: ${CLAUDE_PROJECT_DIR}. Area: <area>. Workspace: <abs-workspace-path>. Issue: <ISSUE-KEY>.",
        run_in_background=true,
      )
      ```
      The roles read and report (`dma review report`); none of them changes status, labels or opens a PR — step 10 does, through `dma review resolve`.
    - `team-lead` on Task in `to_do` (coordination):
      ```
      Agent(subagent_type="dma:team-lead", prompt="Coordination task: <ISSUE-KEY>.", run_in_background=true)
      ```
    - `team-lead` on Task in `on_hold`:
      ```
      Agent(subagent_type="dma:team-lead", prompt="On Hold task: <ISSUE-KEY>.", run_in_background=true)
      ```
    - `team-lead` on group issue in `code_review`:
      ```
      Agent(
        subagent_type="dma:team-lead",
        prompt="Project: ${CLAUDE_PROJECT_DIR}. Group close-out: <ISSUE-KEY>. Workspaces: <area1>=<abs-worktree-path-1>;<area2>=<abs-worktree-path-2>.",
        run_in_background=true,
      )
      ```
      Workspaces resolved by "Work area" → "Multi-repo team-lead epic close-out". One worktree per area-repo touched by the epic.
    - `sentinel` on Task in `to_do` (prompt-deliverable):
      ```
      Agent(
        subagent_type="dma:sentinel",
        prompt="Project: ${CLAUDE_PROJECT_DIR}. Workspace: <abs-workspace-path>. Mode: task. Issue: <ISSUE-KEY>.",
        run_in_background=true,
      )
      ```
    - `devops`:
      ```
      Agent(
        subagent_type="dma:devops",
        prompt="Project: ${CLAUDE_PROJECT_DIR}. Workspace: <abs-workspace-path>. Issue: <ISSUE-KEY>.",
        run_in_background=true,
      )
      ```
      Note: no `Area:` parameter — devops is project-scoped. Workspace resolves from `config.yml.workspace` (no area override).

10. **End your turn after the spawn** — do **not** poll, do **not** sleep. The harness will notify you automatically when the background subagent completes.

    **The first thing you do on a notification is print the result line** — the `✓` / `✗` / `⏸` line below, or the `RESOLVED` line for the review stage — before `dma issue read`, before the next spawn, in every mode. A cycle that advances silently looks exactly like one that hung.

    **Review stage:** wait until every role's notification has arrived (one task, several subagents). If any role ended by external termination (see below), stop the loop and run nothing: the task stays `in_progress` + `agent:review` for the stuck-task pre-flight. Otherwise run, once:
    ```
    dma review resolve <ISSUE-KEY>
    ```
    It applies the rule and reports what it did: `RESOLVED … → awaiting_merge` (PR opened), `… → awaiting_sign` (approved; the PR goes into a `vcs.human_prs` branch, so the user signs and opens it), `… → dev` (one bounce with every role's section), `… → team-lead` (max rounds reached). `REVIEW_INCOMPLETE` means a role never reported — treat it as an external termination. `REMOTE_MISSING` or `REMOTE_BEHIND` means the remote does not hold the reviewed tip; the command already handed the task to dev. Report the `RESOLVED` line and continue per the active mode.

    For every other spawn, classify the final result before reporting:

    - **Clean completion** — final result describes a handoff, a stop reason, or a normal terminal state. Report `✓ <ISSUE-KEY> done — <one-sentence summary>` or `✗ <ISSUE-KEY> blocked — <reason>` and continue per the active mode (next stage in the full cycle, next task in all mode, stop in step mode).
    - **External termination** — final result matches one of: `session limit`, `usage limit`, `rate limit`, `killed`, `aborted`, `OOM`, or other phrasing indicating the subagent did not exit on its own decision. Report `⏸ <ISSUE-KEY> interrupted (external — <quote the trigger phrase>)` and **stop the loop** — do not advance the pipeline, do not pick the next task in all-mode. Make no tracker changes: the task stays in `<statuses.in_progress>` with `agent:<role>` and will be surfaced by the stuck-task pre-flight on the next `/dma:run` invocation.

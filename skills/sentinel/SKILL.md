---
name: sentinel
description: "Sentinel: meta-agent for prompt quality and pipeline health. /dma:sentinel enters conversation mode; /dma:sentinel retrospective <EPIC-KEY>, /dma:sentinel healthcheck, /dma:sentinel healthcheck fix, or /dma:sentinel migrate runs immediately."
---

# Sentinel

Entry point to the sentinel agent — the meta-agent for prompt and process quality. Spawns `dma:sentinel` with a `Mode:` string; the agent's charter (`agents/sentinel.md`) dispatches each mode to its `skills/sentinel-<mode>` procedure.

## Usage

`/dma:sentinel [retrospective <EPIC-KEY> | healthcheck [fix] | migrate]`

| Form | What it does |
|------|--------------|
| `/dma:sentinel` | Enter conversation mode -- list the flag queue and ask what to do |
| `/dma:sentinel retrospective <KEY>` | Retrospective -- scoped to one Epic's children |
| `/dma:sentinel healthcheck` | Diagnose local setup -- project-local config, credentials, tracker alignment, worktrees |
| `/dma:sentinel healthcheck fix` | Diagnose + auto-fix mechanical findings (empty dirs, templates, inbox link) |
| `/dma:sentinel migrate [<area>]` | Bring this project's config to the v2 layout: `dma migrate` for the mechanical part, then a per-file judgment pass over the copied rules, each file on your OK; with an area name, that area only. It asks for your OK file by file, so it runs in a sentinel session (`just sentinel`), where this command runs the procedure directly; from a team-lead session it only prints that hint |

For contradictions and stale lines in the project's own instruction files (`CLAUDE.md`, `.claude/rules/`), run `/doctor prompt-audit`; it is not a sentinel mode.

## Steps

1. Capture `${CLAUDE_PROJECT_DIR}` = `pwd` (skills run from the project root).
2. Parse arguments:
   - No args -> **conversation mode** (see step 3a)
   - `retrospective <KEY>` -> `Mode: retrospective. Epic: <KEY>` (see step 3b)
   - `healthcheck` -> `Mode: healthcheck` (see step 3b)
   - `healthcheck fix` -> `Mode: healthcheck. Fix: true` (see step 3b)
   - `migrate [<area>]` -> if this session itself runs as `dma:sentinel` (started with `just sentinel`), invoke `dma:sentinel-migrate` with the `Skill` tool now, with `Area: <area>` when given, and follow it in this conversation. Otherwise print: "Migration takes your OK per file, so it runs in a sentinel session: `just sentinel`, then `/dma:sentinel migrate [<area>]`." Spawn nothing.
3. **Branch on mode:**

   **3a. Conversation mode** (no args):
   Spawn the sentinel agent with no `Mode:` tag; its charter lists the flag queue and offers the next step. Wait for the user's reply before doing anything else.
   When the user replies with a command, re-enter this skill with that command as the argument (i.e. execute step 3b).
   When the user replies with a command, re-enter this skill with that command as the argument (i.e. execute step 3b).

   **3b. Run mode** (argument provided):
   Spawn the sentinel agent (foreground -- wait for the report):
   ```
   Agent(
     subagent_type="dma:sentinel",
     prompt="Project: ${CLAUDE_PROJECT_DIR}. <mode-string>."
   )
   ```
   Relay the agent's report to the user verbatim.

# Healthcheck check catalogue

The checks `dma:sentinel-healthcheck` runs, stage by stage. Each check declares an ID (`HC-<STAGE>-NNN`), a one-sentence description, a severity (CRITICAL / WARN / INFO), a detection (the commands or reads that produce the verdict), an auto-fix (exact command, present only when the check is auto-fixable; applied only under `Fix: true`), and a manual fix (what to tell the user when auto-fix is absent or fails). New checks land here.

## Stage 1 — Filesystem & config files

`${CLAUDE_PLUGIN_ROOT}` is supplied pre-resolved by Claude Code; there is no plugin-root resolution step and no per-entry symlink to verify. A plugin loads atomically — if sentinel is running, the `dma` plugin is enabled and all its components are present. Claude Code surfaces any plugin load failure in `/plugin`, `claude plugin list`, and `/doctor`. This stage checks only project-local state the plugin cannot supply.

- **HC-FS-001** — `.claude/` exists at project root.
  - Severity: CRITICAL.
  - Detection: `test -d ${CLAUDE_PROJECT_DIR}/.claude`.
  - Auto-fix: none. Project not bootstrapped at all.
  - Manual fix: bootstrap the project — beyond healthcheck scope.

- **HC-FS-002** — Project-local dma state is consolidated under `.claude/dma/`; nothing dma-owned is left at the legacy `.claude/` root.
  - Severity: CRITICAL. Agents read `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` and `.../dma/areas/<area>/`; a project still on the old flat layout boots no agent.
  - Detection: none of `config.yml`, `arch.yml`, `areas/`, `devops/`, `Justfile` exists directly under `${CLAUDE_PROJECT_DIR}/.claude/` — each belongs under `.claude/dma/`. PASS when the legacy root is clean (a migrated project, or a fresh install scaffolded straight into `dma/`). FAIL listing each legacy path still present.
  - Auto-fix: per the layout-migration class in the auto-fix contract — `mkdir -p ${CLAUDE_PROJECT_DIR}/.claude/dma`, then `git mv`/`mv` each legacy path into `.claude/dma/` and rewrite the moved `Justfile` resume path. A legacy path whose `.claude/dma/<name>` counterpart already exists is a conflict: skip it and report it manual (both copies present — the user picks which wins). After the moves, emit the project-root `Justfile` import rewrite to `import '.claude/dma/Justfile'` as a manual follow-up line.
  - Manual fix: move each listed path into `.claude/dma/` with `git mv`, rewrite the project-root `Justfile` import to `import '.claude/dma/Justfile'`, then re-run.

- **HC-FS-005** — `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` parses as YAML.
  - Severity: CRITICAL.
  - Detection: read file; YAML parser returns without error.
  - Auto-fix: none. Parser errors require human-readable resolution.
  - SKIPPED when HC-FS-002 failed and this run applied no migration (diagnose mode) — the config still sits at the legacy `.claude/config.yml`; re-run with `Fix: true` to migrate first.
  - Manual fix: address the parse error at the cited line.

- **HC-FS-007** — If `config.yml → devops_paths` is declared OR the tracker has an `area:devops` label: `${CLAUDE_PROJECT_DIR}/.claude/dma/devops/environments.md` exists.
  - Severity: WARN.
  - Detection: precondition + `test -f ${CLAUDE_PROJECT_DIR}/.claude/dma/devops/environments.md`.
  - Auto-fix: `mkdir -p ${CLAUDE_PROJECT_DIR}/.claude/dma/devops && cp ${CLAUDE_PLUGIN_ROOT}/agents/sentinel/templates/environments.md ${CLAUDE_PROJECT_DIR}/.claude/dma/devops/environments.md`. Only when the destination is missing entirely; never overwrites. After materialization, the agent must still tell the user to populate the file with real environment facts.
  - Manual fix: copy the template from `${CLAUDE_PLUGIN_ROOT}/agents/sentinel/templates/environments.md` to `${CLAUDE_PROJECT_DIR}/.claude/dma/devops/environments.md` and populate.

- **HC-FS-009** — Each workspace has a local git identity (`user.email` AND `user.name`) set. Workspace set: project root if it is a git repo, plus every distinct path from `area.yml.workspace.path` (per area) and `config.yml.workspace.path` (if set); skip duplicates and non-git directories.
  - Severity: WARN.
  - Detection: per workspace, first `git -C <path> rev-parse --git-dir >/dev/null 2>&1` (skip the workspace silently if not a git repo); then `git -C <path> config user.email` and `git -C <path> config user.name` — both must return non-empty. One report line per workspace; never collapse.
  - Auto-fix: per workspace failing the check, **only if** `config.yml → git.identity.email` AND `git.identity.name` are both set — `git -C <path> config user.email <config.git.identity.email> && git -C <path> config user.name <config.git.identity.name>`. Sets only keys that are unset; never overwrites. When `git.identity` is absent from config, no auto-fix runs — manual fix reported instead.
  - Manual fix: declare `git.identity.email` and `git.identity.name` in `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` and re-run with `Fix: true`; or set them directly with `git -C <path> config user.email <your-email> && git -C <path> config user.name <your-name>`. Sentinel does not pick the identity — it is project- and user-specific (personal repo → personal identity; shared repo → conventional bot identity).

- **HC-FS-010** — `${CLAUDE_PROJECT_DIR}/.claude/dma/arch.yml` exists and parses as YAML.
  - Severity: WARN. `agents/architect.md` (bootstrap) and `agents/team-lead.md` (bootstrap) read it unconditionally, so an absent file makes both bootstrap reads fail. An empty file is valid — a fresh project ships it with `shared_interfaces: []`, `escalation_triggers: []`, `invariants: []`; presence, not content, is what this check enforces.
  - Detection: `test -f ${CLAUDE_PROJECT_DIR}/.claude/dma/arch.yml` succeeds AND a YAML parser returns without error. SKIPPED when HC-FS-002 failed and this run applied no migration — the file may still sit at the legacy `.claude/arch.yml`.
  - Auto-fix: when the file is absent, `cp ${CLAUDE_PLUGIN_ROOT}/agents/sentinel/templates/arch.yml ${CLAUDE_PROJECT_DIR}/.claude/dma/arch.yml` (template-materialization class; never overwrites). A file that is present but does not parse is not auto-fixed — parser errors require human resolution, as in HC-FS-005.
  - Manual fix: copy the template from `${CLAUDE_PLUGIN_ROOT}/agents/sentinel/templates/arch.yml`, or address the parse error at the cited line.

- **HC-FS-011** — The analyst's product description exists: `${CLAUDE_PROJECT_DIR}/.claude/dma/product/` holds `product.md`, `glossary.md`, `features.md`, `rules.md`, `non-goals.md`, and `drafts/.gitignore`.
  - Severity: WARN. `agents/analyst.md` (bootstrap) reads the five files unconditionally; without `drafts/.gitignore`, feature documents in progress land in git.
  - Detection: `test -f` per listed path. One report line naming every missing file.
  - Auto-fix: per missing file, `cp ${CLAUDE_PLUGIN_ROOT}/agents/sentinel/templates/product/<name> ${CLAUDE_PROJECT_DIR}/.claude/dma/product/<name>` (template-materialization class; `mkdir -p` the directory first; never overwrites). After materialization, tell the user the files are placeholders the analyst fills in its first conversation.
  - Manual fix: run `bash ${CLAUDE_PLUGIN_ROOT}/install.sh ${CLAUDE_PROJECT_DIR}` — it copies exactly these templates and skips files that exist.

- **HC-FS-012** — `${CLAUDE_PROJECT_DIR}/.claude/dma/arch.yml → architecture` holds text.
  - Severity: WARN. The architect reads the narrative at bootstrap; with the key absent or empty it reconstructs the structure inside every consultation and, as observed, proposes a narrative of its own as part of a feature design.
  - Detection: the parsed `arch.yml` has an `architecture` key whose value is a non-empty string. SKIPPED when HC-FS-010 failed.
  - Auto-fix: none — the text is judgment over the code.
  - Manual fix: `/dma:sentinel migrate` step 7 writes it from the code on the user's OK.

## Stage 2 — Config completeness

Read `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` once. All checks operate on the parsed structure. If HC-FS-005 failed, skip the entire stage.

No check in this stage has an auto-fix — every value here carries user-choice content (display names, branch names, paths, team keys), and silent injection of defaults would mask a real configuration intent.

- **HC-CFG-001** — `vcs.dev_branch` set.
  - Severity: CRITICAL. Detection: non-empty string. Manual fix: set in `config.yml`.

- **HC-CFG-003** — `tasks.provider` ∈ {`linear`, `jira`, `local`}. `local` is the board of Markdown files under `.claude/dma/tasks/<status key>/` (scripts/tracker.py `LocalTracker`): no server, no credentials.
  - Severity: CRITICAL. Detection: value match. Manual fix: set the value.

- **HC-CFG-004** — The tracker's project identity is set: `tasks.project_key` for `provider: jira` and for `provider: local` (there it is the issue prefix: `LOC` → `LOC-1`); `tasks.team_key` (and `tasks.project` when the team has several) for `provider: linear`.
  - Severity: CRITICAL. Detection: non-empty strings for the provider's keys only. Manual fix: set in `config.yml`; the Jira key is the issue prefix (`AITSAI-773` → `AITSAI`), the Linear team key likewise.

- **HC-CFG-005** — `tasks.workflow.statuses` has all required semantic keys: `to_do`, `in_progress`, `code_review`, `on_hold`, `awaiting_merge`, `awaiting_ops`, `sentinel_inbox`, `done`. Each maps to a non-empty string. Without `sentinel_inbox`, `dma sentinel flag` refuses to file — every agent's flag path is dead.
  - Severity: WARN. Detection: a key the project writes maps to a non-empty string; an absent key takes the plugin's default (`To Do`, `In Progress`, `Code Review`, `On Hold`, `Awaiting Merge`, `Awaiting Ops`, `Sentinel`, `Done`), so only an empty value fails. Whether every resulting name exists in the tracker is HC-BOARD-001.
  - Manual fix: write the project's display name for the key, or delete the key to take the default.

- **HC-CFG-006** — If `provider: jira` and `tasks.jira.transitions` is present: every value is a non-zero integer. The block is optional — the CLI resolves transitions from the status name at run time; a pinned id is an override for a workflow with two transitions to one name.
  - Severity: WARN. Detection: per present key, integer non-zero (0 means "resolve", not an error — report it as INFO).
  - Manual fix: delete the key to resolve at run time, or pin the real id (`/dma:sentinel-bootstrap-jira` lists them).

- **HC-CFG-008** — The project declares its area(s): either `${CLAUDE_PROJECT_DIR}/.claude/dma/areas/<area>/` directories, each with `area.yml` and `dev.yml`, or no `areas/` directory at all and a top-level `test_command` in `config.yml` (the one-area project, `scripts/areaconf.py`).
  - Severity: CRITICAL. Detection: `areas/` present → every subdirectory has both files; absent → `test_command` is a non-empty string. Manual fix: route through architect, or add `test_command` for a one-area project.

- **HC-CFG-009** — (WARN) `devops_paths` declared as a non-empty list.
  - Severity: WARN. Detection: key presence + list non-empty. Manual fix: add the list to `config.yml`.

If HC-CFG-003 fails, mark every tracker-side check downstream `– SKIPPED — HC-CFG-003 failed`.

## Stage 3 — Area config schema

For each subdirectory `<area>` under `${CLAUDE_PROJECT_DIR}/.claude/dma/areas/`. No auto-fix — schema population is architect's responsibility. A one-area project (no `areas/`) skips HC-AREA-001…003; HC-AREA-004 then reads `test_command` and `write` from `config.yml`.

- **HC-AREA-001** — `area.yml` parses and has required fields per `${CLAUDE_PLUGIN_ROOT}/agents/sentinel/area-config-schema.md`: `name`, `display_name`, `paths`, `test_command`, `test_levels`.
  - Severity: WARN. Manual fix: route through architect.

- **HC-AREA-002** — `dev.yml` parses and has `role`, `context`, `write`.
  - Severity: WARN. Manual fix: route through architect.

- **HC-AREA-003** — `qa.yml` exists for the area (the `spec_tests` role reads its `checks` and `edge_cases`).
  - Severity: WARN. Manual fix: decide whether QA is enforced; if yes, route through architect.

- **HC-AREA-004** — `dev.yml → write` covers the tests the area runs: the test path `area.yml → test_command` names (its last path argument, e.g. `tests/integration/apps/api` in `… pytest tests/integration/apps/api`) matches at least one `write` glob. Without it the write hook denies the dev its own tests and every test task escalates to team-lead.
  - Severity: WARN. Detection: take the last argument of `test_command` that looks like a path (contains `/` or ends in `.py`, `.ts`, `.spec.*`). The command runs from the worktree root unless it changes directory first: a leading `cd <dir> &&` or `cd <dir>;` (also inside `( … )`) makes that path relative to `<dir>` — `cd app && pytest tests/unit` tests `app/tests/unit`. Join them, then fnmatch the result and its parent directories against each `write` glob (globs are relative to the project root). SKIPPED when `test_command` names no path (the runner picks tests up by convention).
  - Manual fix: add the glob to `dev.yml → write` (sentinel `Mode: migrate` step 5 proposes it).

- **HC-MIG-002** — `config.yml → schema_version` is the plugin's (`dma schema check` exits 0). Below it every other CLI command refuses with `CONFIG_OUTDATED`, so this is the first thing to fix.
  - Severity: CRITICAL. Detection: `dma schema check`; its output names the version found and the one the plugin runs.
  - Auto-fix: none — `dma migrate all` runs inside sentinel `Mode: migrate` (its output opens the judgment pass) and stamps the version last. Manual fix: stop the agents, `/dma:sentinel migrate`, restart them.

- **HC-MIG-003** — Every `${CLAUDE_PROJECT_DIR}/.claude/rules/<area>.md` has been through the judgment pass: none still opens with the `Migrated verbatim from` header `dma migrate rules` writes.
  - Severity: WARN per file. Detection: `grep -l "Migrated verbatim from" ${CLAUDE_PROJECT_DIR}/.claude/rules/*.md`. PASS when the directory is absent.
  - Auto-fix: none. Manual fix: `/dma:sentinel migrate` (step 3).

## Stage 4 — Live integration

Skip entirely if any of HC-FS-005, HC-CFG-003, HC-CFG-005 failed. No auto-fix in this stage except HC-MIG-001 (the one-time flag migration) — other tracker mutations require admin-only API and user-choice naming.

- **HC-CRED-001** — the tracker credentials the CLI needs are readable.
  - Severity: CRITICAL. Every tracker command (`dma issue …`, `dma board …`) reads them and fails without them. The CLI talks to the tracker over HTTP itself — it does not go through MCP — so it reads `.mcp.json` purely as a credentials file, and a fresh edit takes effect on the next command with no restart.
  - Detection: `dma board list --status <statuses.to_do>` exits 0. A failure naming `JIRA_URL` / `LINEAR_API_KEY` means the credentials are missing; `NO_BACKEND` means `tasks.provider` names a tracker the CLI has no backend for. `local` reads no credentials: the same command passing means the board folder is readable.
  - Manual fix: for `jira`, `mcpServers.atlassian.env` in `${CLAUDE_PROJECT_DIR}/.mcp.json` needs `JIRA_URL`, `JIRA_USERNAME`, `JIRA_API_TOKEN`; for `linear`, `mcpServers.linear.env.LINEAR_API_KEY` (or the `LINEAR_API_KEY` environment variable). The same file still registers the MCP servers the agents use for anything outside the CLI, and *that* part does need a Claude Code restart after an edit.

- **HC-CRED-002** — the VCS credentials the CLI needs are readable.
  - Severity: CRITICAL. Without them `dma board reconcile` cannot see merge decisions and `dma pr open` cannot publish a branch, so approved work sits unreconciled.
  - Detection: `dma board reconcile` exits 0 (it is safe to run — with nothing in `<statuses.awaiting_merge>` it only reads). `NO_BACKEND` means the git remote is on a host with no backend.
  - Manual fix: Bitbucket needs `BITBUCKET_USERNAME` and `BITBUCKET_APP_PASSWORD` in `mcpServers.atlassian.env`; GitHub needs either the `gh` CLI authenticated on PATH or `GITHUB_TOKEN` in the environment.

- **HC-BOARD-001** — For each value in `tasks.workflow.statuses`: the tracker exposes that status display name. `awaiting_sign` is checked only when `vcs.human_prs` is set — nothing moves an issue there otherwise.
  - Severity: WARN per missing status.
  - Detection: `dma board list --status "<display name>"` per configured status; a failure naming the status means the tracker does not have it. On `linear` the message lists the states the team does have. On `local` every configured status is a folder the CLI makes itself, so this passes by construction.
  - Manual fix: create the missing status in the tracker, or correct the display name in `config.yml`.

- **HC-BOARD-002** — Required labels exist in tracker: `agent:dev`, `agent:review`, `agent:devops`, `agent:team-lead`, `needs-decision`.
  - Severity: WARN per missing label.
  - Detection: `dma board list --label <label>` per label. Exit 0 means the tracker knows it, whatever the result count; a non-zero exit naming the label means it does not.
  - Manual fix: create the missing label. On `linear` a label is created on first use by `dma issue create` / `dma issue handoff`, so a missing one there is only a warning about spelling. On `local` a label is free text in the issue file — nothing to create; HC-BOARD-002…004 pass by construction.

- **HC-BOARD-003** — For each `${CLAUDE_PROJECT_DIR}/.claude/dma/areas/<area>/`: label `area:<area>` exists in tracker. SKIPPED for a one-area project (no `areas/`, no area labels).
  - Severity: WARN. Detection: as HC-BOARD-002. Manual fix: create label.

- **HC-BOARD-004** — If `devops_paths` non-empty: label `area:devops` exists.
  - Severity: WARN. Detection: as HC-BOARD-002. Manual fix: create label.

- **HC-BOARD-005** — If `provider: jira`: every transition ID in `tasks.jira.transitions` matches a real workflow transition.
  - Severity: WARN.
  - Detection: `dma board list --status <display name>` per configured status exits 0, and every id in `tasks.jira.transitions` is a non-zero integer. A wrong id surfaces the first time a handoff uses it, as `jira refused transition`.
  - Manual fix: delete the pinned key so the CLI resolves the transition by name, or pin the current id (`/dma:sentinel-bootstrap-jira` lists them). Applies to pinned ids only; an unpinned key is resolved at run time and never drifts.
  - Note: `linear` has no transition ids at all; the check is skipped there.

- **HC-MIG-001** — No leftover file-based flags under `${CLAUDE_PROJECT_DIR}/.claude/sentinel-inbox/`; any legacy flag is migrated to the Sentinel queue. Covers the file→tracker cutover; once clean it is a permanent no-op.
  - Severity: WARN per leftover flag.
  - Detection: `ls ${CLAUDE_PROJECT_DIR}/.claude/sentinel-inbox/*.md 2>/dev/null` — each top-level match is an unmigrated flag. PASS when the directory is absent or holds no top-level `*.md`. SKIPPED when HC-CRED-001 failed, or (jira) `tasks.jira.transitions.sentinel_inbox` is `0` — migration cannot create issues.
  - Auto-fix: per leftover file, parse its frontmatter (`type`, `reporter`, `where`, `originating_task`) and `## Problem` / `## Details` body, then create the flag issue as `dma sentinel flag` would — `dma issue create task "[<TYPE>] <problem>" --labels sentinel-flag,flag-type:<type> --description @<path of a file holding the body>`. On a created key, delete the file (`git rm` if tracked, else `rm`). Emit one `↻` line per migrated flag with its new key.
  - Manual fix: re-file each via `dma sentinel flag`, or run `/dma:sentinel healthcheck fix` once the tracker responds and (jira) the `sentinel_inbox` transition id is populated via `/dma:sentinel-bootstrap-jira`.

## Stage 5 — Hygiene

Pure visibility; never a FAIL, never auto-fixed.

- **HC-HYG-001** — Count open flags in the Sentinel queue: `dma board list --status <S> --label sentinel-flag`, where `<S>` is the display name of `sentinel_inbox` from `config.yml.tasks.workflow.statuses`. Report count; if >20, suggest triage.
- **HC-HYG-002** — Tasks in `on_hold` for >7 days. Detection: tracker search with status filter and updated-before predicate. List keys and last-updated dates.
- **HC-HYG-003** — Tasks in `awaiting_merge` for >7 days. Same shape.
- **HC-HYG-004** — Tasks in `awaiting_ops` for >7 days. Same shape.

## Stage 6 — Security floor

The limits an agent cannot talk its way past live in the project's own `.claude/settings.json` (deny rules act in every permission mode, a hook cannot override them, and a plugin cannot ship them) and in the OS sandbox. `dma migrate settings` writes both additively; these checks say when it has not been run or the project drifted.

- **HC-SEC-001** — `${CLAUDE_PROJECT_DIR}/.claude/settings.json` → `permissions.deny` contains every rule `scripts/migrate.py → DENY_RULES` lists.
  - Severity: CRITICAL. Without `Read(./.mcp.json)` and the `.env` rules, any agent reads tracker and VCS credentials with one tool call.
  - Detection: parse the file; report each missing rule. A missing file fails every rule.
  - Auto-fix: `dma migrate settings` (additive; never removes or rewrites what the project set).
  - Manual fix: same command, or add the rules by hand.

- **HC-SEC-002** — `.claude/settings.json` → `sandbox.enabled` is `true` and `sandbox.excludedCommands` includes `dma *`.
  - Severity: CRITICAL. With the sandbox off, the deny rules are the only floor, and the docs state they are not a security boundary.
  - Detection: parse the file. `enabled` absent or `false` → FAIL; `dma *` absent → FAIL (the CLI reads credentials and runs git over SSH; sandboxed, every tracker command fails).
  - Auto-fix: `dma migrate settings`.
  - Manual fix: same command.

- **HC-SEC-003** — On Linux, `bwrap` and `socat` resolve on PATH.
  - Severity: CRITICAL on Linux when HC-SEC-002 passes with `failIfUnavailable: true` — every Bash call then fails. INFO on macOS (Seatbelt is built in).
  - Detection: `uname -s`; on `Linux`, `command -v bwrap` and `command -v socat`.
  - Auto-fix: none — a package install needs the user.
  - Manual fix: `sudo apt-get install bubblewrap socat` (Debian/Ubuntu) or `sudo dnf install bubblewrap socat` (Fedora), then re-run.

- **HC-SEC-004** — No launch recipe in `${CLAUDE_PROJECT_DIR}/.claude/dma/Justfile` uses `--permission-mode bypassPermissions`.
  - Severity: CRITICAL. The docs: the mode "offers no protection against prompt injection or unintended actions"; `auto` is its documented replacement and the interactive default since 2.1.283.
  - Detection: `grep -c 'permission-mode bypassPermissions' ${CLAUDE_PROJECT_DIR}/.claude/dma/Justfile` is `0`.
  - Auto-fix: `dma migrate launch`.
  - Manual fix: same command.

## Stage 7 — Worktrees

Persistent per-task worktrees created by `/dma:run → ## Work area` need one invariant: every worktree on disk belongs to an open task. Flags raised inside a worktree go straight to the tracker's Sentinel queue, so no project-local flag state needs sharing across worktrees. The `dma` plugin itself needs no replication either — Claude Code loads it globally, so subagents reach their prompts in every worktree without any per-worktree symlink.

- **HC-WT-001** — No orphaned worktree directories.
  - Severity: WARN.
  - Detection: enumerate candidate repos (project root + each area-repo from `area.yml.workspace.path`). For each, list `git -C <repo> worktree list --porcelain` entries whose path matches `<repo>/.worktrees/<KEY>`. For each `<KEY>`, query the tracker. Orphaned = task is `done` or the issue does not exist.
  - Auto-fix: `git -C <repo> worktree remove <repo>/.worktrees/<KEY>`. If removal fails on uncommitted changes, downgrade to WARN with the file list and do not force.
  - Manual fix: same command, or `git worktree remove --force` after reviewing uncommitted files yourself.

- **HC-WT-003** — every declared `worktree.link_paths` entry resolves at its repo root and is gitignored.
  - Severity: WARN per entry.
  - Detection: for each entry in `config.yml` → `worktree.link_paths` (unset or empty → skip the check), at each workspace repo root (project root + each `area.yml.workspace.path`): `<repo>/<entry>` exists on disk AND `git -C <repo> check-ignore -q <entry>` returns 0. Finding once per entry missing at the repo root (bootstrap step 5 silently skips it, leaving the worktree without it) or not gitignored (a tracked path needs no link).
  - Auto-fix: none — a missing or mistyped entry needs human judgment.
  - Manual fix: correct or remove the entry in `${CLAUDE_PROJECT_DIR}/.claude/dma/config.yml` → `worktree.link_paths`; an artifact a `setup_commands` step rebuilds belongs there, not in `link_paths`.

- **HC-WT-004** — Every `worktree.setup_commands` leading binary resolves on PATH.
  - Severity: CRITICAL — an unresolved binary aborts the worktree bootstrap (`commands/run.md` step 6), so no agent run on a fresh worktree can proceed.
  - Detection: for each entry in `config.yml` → `worktree.setup_commands` (unset or empty → skip the check): strip leading `NAME=value` env-assignment tokens, take the next token as `<bin>`, and run `command -v <bin>`. PASS when every `<bin>` resolves; FAIL once per unresolved `<bin>`. Detection runs in sentinel's own Bash, which carries the same session environment — including `settings.local.json` → `env.PATH` — that the bootstrap subshell inherits, so resolution here is a faithful proxy for bootstrap. SKIPPED when HC-FS-005 failed.
  - Auto-fix: per unresolved `<bin>`, search a fixed set of standard executable directories (`$HOME/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`, `/opt/local/bin`) for an executable named `<bin>`; on a hit, prepend its directory to `settings.local.json` → `env.PATH` per the env-PATH class in the auto-fix contract. No hit in the standard set → no auto-fix.
  - Manual fix: add the directory containing `<bin>` to `${CLAUDE_PROJECT_DIR}/.claude/settings.local.json` → `env.PATH` (per-machine, gitignored), or install `<bin>`. Version-manager-versioned directories (e.g. nvm node bins) are not auto-located — add them here explicitly.

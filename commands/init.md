---
description: "Bring a repository into dma: scaffold .claude/dma/, read the repository to draft config.yml and the area files, put the security floor in place, run the healthcheck. Idempotent — existing files are never overwritten; the draft is written only on your OK."
---

Set this repository up for dma. Everything mechanical runs through the plugin's installer and `dma migrate`; the one judgment call — how the repository splits into areas and what runs its tests and checks — is drafted from the code and written on the user's OK.

**Setup:** `${CLAUDE_PROJECT_DIR}` is the project root. The plugin CLI is `dma`, on `PATH` through the plugin's `bin/`; call it bare, as one simple command.

## Steps

1. **Scaffold.** `bash "${CLAUDE_PLUGIN_ROOT}/install.sh" "${CLAUDE_PROJECT_DIR}"` — copies `config.yml`, `arch.yml`, the Justfile and the analyst's `product/` templates where they are missing, never over an existing file. Report created vs skipped.

2. **Read the repository**, with `Glob`, `Grep` and `Read` only, before proposing anything:
   - stacks and runners: `pyproject.toml`, `package.json` (+ workspaces), `Cargo.toml`, `go.mod`, `Justfile`, `Makefile`, CI workflow files — the exact test, lint, typecheck and build commands the repository already runs;
   - layout: top-level and second-level directories with code, their test directories, shared libraries, deploy and infra files (`Dockerfile`, compose, CI, deploy scripts);
   - the tracker and the VCS host: the git remote (`git -C "${CLAUDE_PROJECT_DIR}" remote get-url origin`), issue keys in recent commit subjects (`git -C "${CLAUDE_PROJECT_DIR}" log --oneline -50`) for the project key and the branch naming.

3. **Draft.** Decide the shape from what step 2 showed, by these rules:
   - **One area** when the code is one deployable or one package with one test runner: no `areas/` directory; `test_command`, `check_commands` and `write` go at the top of `config.yml` (`config.example.yml` shows the block). This is the default; a repository earns a second area only by the next rule.
   - **Several areas** when there are separately deployed applications or separately tested packages with their own runners (`apps/api`, `apps/web`, `libs/core`): one `areas/<name>/` per unit with `area.yml` (`name`, `display_name`, `paths`, `test_command`, `test_levels`) and `dev.yml` (`role`, `context`, `write` — the unit's own paths plus its tests' paths), and `qa.yml` only when the repository already has named edge cases worth listing.
   - `check_commands`: only commands the repository already runs green today — a linter or typecheck from CI or the Justfile, in the `"# ID\n! ( … )"` or plain-command form; run each from the project root and keep the ones that exit 0.
   - `devops_paths`: the infra files found in step 2.
   - `tasks`: `provider` and `project_key` (or `team_key` for Linear) from the remote and the commit log; `vcs.dev_branch` from the branches that exist; `workspace.remote` only when it is not `origin`. Status names and the branch prefix stay at the plugin's defaults unless the tracker demonstrably uses others.
   Print the proposed `config.yml` and every area file in full, each with one line of reasoning per decision (which file told you). Then wait for the user's OK; a change they ask for is applied to the draft and printed again.

4. **Write** the approved files with the `Write` tool: `config.yml` over the blank template from step 1, the area files under `.claude/dma/areas/` when the draft has areas. Nothing else is written.

5. **Security floor and schema.** `dma migrate all` — deny rules and the sandbox in `.claude/settings.json`, `auto` mode in the launch recipes, credentials out of `.mcp.json` into `~/.config/dma/<project>/.env`, `schema_version` stamped last. Report its output. On a Linux host, say that the sandbox needs `bubblewrap` and `socat` (healthcheck HC-SEC-003).

6. **Verify.** Invoke `dma:sentinel` with `healthcheck`. Every CRITICAL it reports is the next thing to fix before the first `/dma:run`; a WARN about tracker labels is normal before the first task exists.

7. **Hand over.** Print how the user works from here: `just claude-start` for the team-lead session, `/dma:run <KEY>` for a task, `just dma <args>` for the CLI from a plain terminal, and where the credentials file lives.

Re-running `/dma:init` on an initialized project changes nothing it already has: step 1 skips existing files, step 3 is skipped when `config.yml` is not the blank template, step 5 is additive.

---
name: sentinel-migrate
description: "Sentinel migrate procedure: bring one project's dma config to the v2 layout with judgment — `dma migrate` for the mechanical part, then per area decide what of the copied rules and ENFORCEMENT clauses stays as a check, stays as a rule, or goes; one file at a time, each on the user's OK. Invoked by the sentinel agent on `Mode: migrate`."
user-invocable: false
---

# Sentinel migrate

Finish what `dma migrate` cannot decide. The CLI moves the mechanical part — settings, launch recipe, credentials, the verbatim copy of `guidelines` into `.claude/rules/<area>.md`, the ENFORCEMENT greps that pass today into `check_commands`. This procedure decides, per area and per file, what of the old prose survives, and the default is less. Run via `/dma:sentinel migrate`, one project at a time, never scheduled.

Invocation: `Mode: migrate`, optionally `Area: <name>` — then steps 3–6 run for that area alone and the report covers it alone; steps 2 and 7 are project-wide either way and are no-ops once done.

## Why the default is deletion

In 735 review comments of one project, one cited an area rule; the agents read the rules and bypassed them, and every line still cost attention on every task. A line survives this pass only when it (a) forbids something no hook or check catches and the code does not show, or (b) records a decision the repository cannot reveal. When unsure, delete and say so in the report: a rule that mattered comes back through a flag with its incident attached; a rule that never mattered never comes back.

## Procedure

1. Prime: `${CLAUDE_PLUGIN_ROOT}/agents/sentinel/area-config-schema.md` (fields and their readers) and `${CLAUDE_PLUGIN_ROOT}/agents/sentinel/agent-roles.md → ## Settled decisions`.
2. **Mechanical part.** `dma migrate all --dry-run`, with `--area <name>` when `Area:` is given (settings, launch and credentials are project-wide either way; the rules step then touches that area alone, so no verbatim rules file is written for an area whose judgment pass has not come). Print the output verbatim. On the user's OK, the same command without `--dry-run` and print what changed. Additive and idempotent: a migrated project prints `nothing to do` per step and this step is done. The `rules: <area>: N ENFORCEMENT clause(s) need judgment` lines are step 4's input.
3. **Rules file, per area.** Read `.claude/rules/<area>.md` (the verbatim copy) and the code its `paths:` cover, enough to see what the files already show. Classify every entry:
   - **keep** — a prohibition or a concrete threshold the code does not show and no grep can catch; the reason names why a grep cannot.
   - **convert** — a prescription whose violation a grep finds → a `check_commands` entry (`"# <ID>\n! ( <grep> )"`), run from the project root and passing on the current checkout; the prose line goes.
   - **delete** — the code under `paths:` already shows the pattern; a sibling entry states the same action; the entry explains how a mechanism works; the mechanism is gone.
   Print the area's table — entry, class, reason, destination — then wait for the OK on that file. On OK: `Write` the file with the kept entries, each through the charter's `## Writing replacements`; drop the `Migrated verbatim` header. Nothing kept → delete the file. An empty result is the expected outcome for most areas.
   The origin blocks go in the same pass: `area.yml → guidelines` and `dev.yml → guidelines` are removed when their files are written in steps 4 and 5, under those files' OKs. The kept text reaches every agent through the rules file — Claude Code injects `.claude/rules/<area>.md` on the first read of a file under its `paths:`, in subagents too (verified on 2.1.330) — while a `guidelines:` block left behind is read by the dev charter verbatim and undoes the pruning.
4. **ENFORCEMENT clauses left for judgment, per area.** Each "read each hit" clause in `area.yml → review_checks` becomes a `check_commands` entry when a sharper pattern or an exclusion path narrows the hits to violations; stays in `review_checks` for the `code` role when reading the hit is the only way to tell; is deleted when what it guards is gone. Same table, same OK, `Write` `area.yml` — without its `guidelines:` block (step 3).
5. **Write fence covers the tests, per area.** The test path `area.yml → test_command` names — relative to the directory a leading `cd <dir> &&` moves into — must match a `dev.yml → write` glob (HC-AREA-004); otherwise the write hook denies the dev its own tests. Propose the glob, OK, `Write` `dev.yml` — without its `guidelines:` block (step 3).
6. **Checks run clean.** `dma checks --area <name>` runs the area's `check_commands` against the project root; every entry added in steps 3–4 must exit 0 there. A failing one is either a real violation in the code — report it with the first hit, do not add the check — or a pattern too broad — narrow it or drop it. A grep over a tree that holds `__pycache__` takes `--include='*.py'`, or a stale `.pyc` fails it.
7. **Architecture narrative, project-wide.** Skip when `arch.yml → architecture` already holds text. Otherwise write it from the code, not from the old rules: the deployable units and what each owns (the compose or deploy files name them; the CLI entry points name their loops), the direction of dependencies as the units establish it (what each image copies and can resolve at run time; who calls whom over the network), and how units coordinate (which tables carry claim contracts, who inserts and who claims). It describes the structure, not every fact of the code: an import, call or write that a `check_commands` entry, a `review_checks` rule or this run's step 6 names as a violation is a departure from the structure and goes in the report, never in the narrative. It does not restate `shared_interfaces`, which stays the one home of the contracts; when the code contradicts an entry there (a listed consumer that does not import the location, an importer the entry omits), report it under `### Architecture` and fix the entry on the user's OK. One paragraph per deployable unit plus one on coordination; paths and symbols, no rule IDs, no recommendations. The narrative is description, not rule text: `## Writing replacements` and its checklist do not apply to it. Print it, wait for the OK, then `Edit` `arch.yml` to replace the commented placeholder with the `architecture:` key. The section exists for the architect: an empty one makes it reconstruct the structure inside every consultation and, twice in one day on one project, propose a narrative of its own as part of a feature design. Later changes to the text come only through an approved architect recommendation landed in `Mode: structure`.
8. Print the report. Resolve nothing in the tracker; this mode files no flags.

## Report format

```markdown
## Sentinel migrate — <YYYY-MM-DD>

**Project:** ${CLAUDE_PROJECT_DIR}
**Areas:** <comma-separated names>

### Mechanical
<`dma migrate all` output, or `nothing to do`>

### <area>
| Entry | Class | Reason | Destination |
|---|---|---|---|
| <first words of the entry …> | keep / convert / delete | <one line> | rules/<area>.md / check_commands / — |

ENFORCEMENT left for judgment: <N> → checks <n>, review_checks <n>, deleted <n>
Write fence: <ok | added `<glob>`>
Written: <files, or `pending OK`>

### Architecture
<`present, untouched` | `written (<n> paragraphs)` | `pending OK`>
Departures from the structure (violations named by checks, review rules or step 6): <none | path:line — which rule>
`shared_interfaces` contradicted by the code: <none | entry — what the code shows — fix pending OK>

### Summary
Entries: <kept> kept, <converted> converted, <deleted> deleted. Checks added: <n>, all passing. Files written: <n>. Pending OK: <files>.
```

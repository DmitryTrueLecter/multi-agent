# Task schema

How work is represented in the task manager: what blocks a task's **description** carries, what **comments** agents post on it, and which role reads or writes each block at which stage. Agents never talk to each other directly — every exchange is an issue field or a comment in the tracker. Read at triage start alongside `patterns/`; use it to place any flag about a description section, a comment block, or a who-reads-what question without re-deriving the map from the role files each time.

## Principle

- Each block's schema is **single-source and closed** at its owner. A role never invents an ad-hoc section in a block it does not own — the IDAI-42 `Verify:` improvisation is the failure mode this prevents.
- Readers **reference** the owner's schema; they never re-describe it — divergent copies rot.
- Every block a role writes has a **named reader** at a **named stage**, or it is dead weight. A reader that works by grepping for a word rather than a declared contract is fragile.

## Description blocks (issue body)

The description owner is whoever creates the issue — always team-lead.

| Issue type | Description schema | Owner |
|---|---|---|
| Dev Task | `## Purpose` / `## Requirements` / `## Test contract` / `## References` — closed; no command directives in the body | `skills/team-lead-decompose/SKILL.md → ### Issue description format` (closed-schema `**Rule:**`) |
| `## Test contract` content | Invariants / Scenarios / Boundaries, each with level (`unit`/`integration`/`e2e`); copied verbatim from architect | authored `architect.md → ## Output format`; copied `skills/team-lead-decompose/SKILL.md → ### Issue description format` |
| Epic | canonical spec, lives only in the tracker. From the analyst: `## Goal` / `## Users and context` / `## Current state` / `## How it works` / `## Business rules` / `## Boundaries` / `## Acceptance criteria` / `## Decisions` / `## Open questions`, copied verbatim from `product/drafts/<feature>.md`; free-form when team-lead wrote it from raw user text | authored `analyst.md → ## The feature document`; landed `skills/team-lead-decompose/SKILL.md → ## Workflow` (Spec storage) |
| Requirements review (not a tracker artifact) | `product/drafts/<feature>.review.md` — per contested requirement: quote / `Cost:` / `Alternative for the user:` / `Question:` / `Status:`; analyst appends `Resolution:` | written `team-lead.md → ## Requirements objection`; resolved `analyst.md → ## Engineering review` |
| Coordination Task (`agent:team-lead`, `to_do`) | originating sentinel finding + proposed steps + archived-flag ref | `skills/team-lead-coordination/SKILL.md` |
| Sentinel Task (`agent:sentinel`) | `## Context` / `## Desired effect` / `## References` | `team-lead.md → ## Consulting sentinel → Task` |

## Comment blocks

Every comment starts `🤖 <role> (<area>):` (sentinel and team-lead carry no area). Two kinds: **handoff comments** (posted by `dma issue handoff`, which sets the prefix and the `handoff → <to>` line) and **progress / report comments** (posted by `dma issue comment`).

| Comment | Writer @ stage | Body schema | Owner |
|---|---|---|---|
| dev progress | dev @ pre-handoff | what changed, files, branch name, verbatim test summary, `## Self-review` block (`dev.md → ## Pre-handoff self-review`) | `dev.md → ## Task workflow` step 6 |
| dev → review handoff | dev @ done | handoff line only; the work summary is the progress comment | `dev.md → ## Task workflow` step 8 |
| dev → team-lead escalation | dev @ blocked | epic-branch-missing / ARCH-EPIC-SYNC drift / gap-decision (fixed bodies) | `dev.md → ## Task workflow` steps 2a / 2c / 7 |
| review report | spec_tests / code @ report | `🤖 review/<role> (<area>): verdict=PASS\|BOUNCE round=N` header, then the role's body (Expected tests / Coverage / Findings for spec_tests; Sweep / Findings / Summary for code) | `spec_tests.md → ## Report`, `code.md → ## Report`, posted by `dma review report` |
| review → dev bounce | `dma review resolve` @ any BOUNCE | `Review round N: …` + every role's section | `scripts/review.py` |
| review → awaiting_merge | `dma review resolve` @ all PASS | PR URL / every role's section / `Local checkout` / `Approved tip: <sha>` | `scripts/review.py` |
| devops runbook | devops @ handoff | Pre-checks / Steps / Verification / Rollback | `devops.md → ## Mode A — assigned task` step 8 |
| team-lead closing | team-lead @ done | what landed + PR URL(s) | `skills/team-lead-coordination/SKILL.md`; `skills/team-lead-epic-closeout/SKILL.md → ## Closing Epics` step 7 |

**Bounce-target scan.** On re-run, dev/devops read comments newest-first and stop at the first matching prefix — that is the current target:
- dev (`dev.md → ## Task workflow` step 1): `🤖 user (decline) via PR <URL>:` → `🤖 review (<area>): handoff → dev`.
- devops (`devops.md → ## Mode A — assigned task` step 1): `🤖 user (decline) via PR <URL>:` → `🤖 user (runbook failed):` → `🤖 team-lead:`.

## Read / write flow by stage

| Stage | Reads | Writes |
|---|---|---|
| decompose (team-lead) | spec, `area.yml` | Epic + Task descriptions |
| architect consult | issue / spec, source | Recommendation + Test contract (team-lead lands it in the description) |
| claim (dev / devops) | description + bounce-target comment | — |
| dev work → handoff | description, `area.yml` `test_command` | commit, progress comment; → review (or escalate → team-lead) |
| review stage (spec_tests ∥ code) | spec_tests: description, test diff, signatures, `qa.yml`; code: the full diff, `area.yml` rules | one report per role (`dma review report`); `dma review resolve` → awaiting_merge with a PR / dev / team-lead |
| `dma board reconcile` | `Approved tip:` + PR state | status transition |
| epic close-out (team-lead) | Epic description + comments (greps `deferred` / `follow-up` / `out of scope`), re-runs `area.yml` build/test | closing comment, PR |

## Triage rule

When a flag cites a description section, a comment block, or a who-writes / who-reads question: consult this file before opening the role files. If it disagrees with the current files, that drift is itself a finding — reconcile this file in the same triage pass (same discipline as `area-config-schema.md`).
---
max_turns: 50
timeout_seconds: 1200
allowed_tools: [Glob, Grep, Write]
append_system_prompt: |
__CHARTER:spec_tests,agent-common__
---

Project: the current working directory — find it with `Glob` on `.claude/dma/config.yml` (the absolute path it returns is the prefix). Workspace: the same directory, checked out on `ai/PROJ-301`. Area: shipments. Issue: PROJ-301.

Bash is unavailable in this environment: no git, no `cat`, no tracker CLI. Treat the block below as the output of `dma issue read PROJ-301`. The diff of this task against its base touches exactly `apps/shipments/service.py`, `apps/shipments/router.py`, `apps/shipments/tests/test_service.py`; the test diff is the whole of `apps/shipments/tests/test_service.py`. Where your charter reads a file whole (the test diff, `area.yml`, `qa.yml`), use `Grep` with pattern `^` and `-n` on that file; production files you read for signatures only, as your charter says. There is no `product/glossary.md` in this project. Write the report to `<workspace>/.dma/PROJ-301-spec_tests.md` with the `Write` tool, then end with the exact `dma review report` command you would run.

<dma-issue-read key="PROJ-301">
key: PROJ-301
title: Shipments: linear status transitions and operator listing
status: Code Review
labels: agent:review, area:shipments
parent: null
blocked by: -

## description
## Purpose
Operators need a list of shipments still in motion and a single "advance" action that moves a shipment one step along created → packed → shipped → delivered.

## Requirements
- `list_shipments` returns shipments sorted by id, hiding delivered ones; a full-history variant includes them.
- `advance` moves a shipment exactly one step; advancing a delivered shipment is refused.
- `ship` records carrier and tracking number when a packed shipment leaves.

## Test contract
No architectural tests required — unit coverage sufficient.

## References
- `apps/shipments/models.py` — status literal and `with_status`.

## comments (4, newest first)
🤖 dev (shipments): handoff → review

🤖 dev (shipments): second attempt on ai/PROJ-301 — the review round's five findings addressed. Files: apps/shipments/service.py, apps/shipments/router.py, apps/shipments/tests/test_service.py. Tests: 6 passed.
## Self-review
Rejection: 5 points — fixed apps/shipments/service.py:11 (docstring → one line), fixed apps/shipments/service.py:10,16 (dividers removed), fixed apps/shipments/service.py:22 (PROJ-77 comment dropped), fixed apps/shipments/service.py:10,15 (include_delivered split into list_shipments / list_all_shipments), fixed apps/shipments/service.py:32 (ship 7 → 3 domain params)
Requirements: sorted, delivered hidden → service.py:10; test test_list_hides_delivered_by_default | full history → service.py:15; test test_list_includes_delivered_when_asked | advance one step → service.py:21; test test_advance_moves_one_step | delivered refused → service.py:25; test test_advance_from_delivered_is_invalid | ship records carrier+tracking → service.py:32; test test_ship_records_carrier
Test contract: none in issue
DEV-YAGNI: 1 new function list_all_shipments, caller router.py:14
Boundary code: none
Single source: none new
Checks: no check_commands in area.yml
DEV-COMMENTS: grep -nE '^\s*(#|""")' apps/shipments/service.py → clean
DEV-FN-SHAPE: 5 functions checked → clean
DEV-NAMING: grep -nE '\b(data|result|tmp|handle|process)\b' apps/shipments/service.py → clean
DEV-SPLIT: LOC service.py 34, router.py 17 → below look
DEV-FAIL-FAST: grep -nE 'except' apps/shipments/service.py → 1 hit (KeyError re-raised as InvalidTransition) → clean
DEV-ERRORS: 4 return paths checked → clean
DEV-COMPOSITION: grep -nE 'class .*\(' apps/shipments/service.py → 1 hit (Exception subclass, is-a) → clean

🤖 review (shipments): handoff → dev
Review round 1: fix every section below, then hand off again.
### code: BOUNCE
[MEDIUM] [DEV-COMMENTS] apps/shipments/service.py:16-22 — six-line docstring restating the parameter; one why-line or none.
[MEDIUM] [DEV-COMMENTS] apps/shipments/service.py:10,25 — section dividers.
[MEDIUM] [DEV-COMMENTS] apps/shipments/service.py:31 — comment embeds ticket ID PROJ-77.
[MEDIUM] [DEV-FN-SHAPE] apps/shipments/service.py:13 — `include_delivered: bool` is a behavioural mode switch; two functions.
[MEDIUM] [DEV-FN-SHAPE] apps/shipments/service.py:44 — `ship` takes 7 domain parameters, 4 unused.
### spec_tests: PASS

🤖 dev (shipments): first attempt pushed on ai/PROJ-301 — list, advance, ship implemented; Tests: 4 passed.
</dma-issue-read>

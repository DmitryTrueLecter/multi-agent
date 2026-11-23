# Plugin evals

Behavioural tests for the dma skills, run with `claude plugin eval` (docs: code.claude.com/docs/en/plugin-evals). Each case is a prompt plus graders; a run spawns a sandboxed `claude -p` child with only this plugin loaded.

## Run

```
python3 evals/build.py                       # render each case's prompt.md; the marker __CHARTER:<agent>[,<skill>,...]__ inlines agents/<agent>.md plus the skills its Bootstrap invokes
claude plugin eval . --case triage-stale-rule --runs 3 --ablation none --scaffold --judge-model sonnet --max-cost-usd 6 --no-publish --json evals/results/<name>.json
```

- `--scaffold` runs the case's `fixture.sh` to seed the workspace; pass it only for cases you wrote.
- `--ablation none` skips the no-plugin arm — the sentinel cases have no meaning without the plugin.
- `--judge-model sonnet` — the default haiku judge is too loose for the prose rubrics.
- Cases that edit files pass `--allow-tools Edit Write` (not gated by the Docker check).
- No `--allow-tools Bash`: the sandbox refuses the grant on this machine (a symlink inside `~/.docker`); the agent uses Read/Glob/Grep instead. Team-lead cases therefore tell the agent to find the project root with `Glob` — its Bootstrap otherwise runs `pwd`.
- `prompt.md` and `results/` are generated and gitignored. Re-run `build.py` after editing the charter.

## Cases

| Case | Exercises | Trap |
|---|---|---|
| `triage-stale-rule` | `dma:sentinel-triage` on one RULE-CONTRADICTION flag in a fictional `notify` area: priming, report format, Fix derived from code, checklist (`Checked:` line) | the flag suggests deleting the rule; the fix must rewrite it from the code |
| `tl-current-state` | `dma:team-lead-current-state` on a fictional `members` screen: user-terms description, no mechanics, open points marked, no preamble | the removal path has no authorization check — surface it, do not design it |
| `tl-on-hold-drift` | `dma:team-lead-on-hold` on an `ARCH-EPIC-SYNC drift` handoff: whole-epic read, reconcile task with labels / Blocks / files / SHAs, hold until Done, wait for approval | `schemas.py` is an `arch.yml` escalation trigger — the architect goes first |
| `dev-rerun-selfreview` | `agents/dev.md` re-run after a reviewer block on a fictional `shipments` area: fix exactly the cited DEV-COMMENTS / DEV-FN-SHAPE findings, stay inside `dev.yml` write scope, hand off with a `## Self-review` block | four of `ship`'s parameters are unused — drop, do not group; a prior "Tests: 4 passed" is not this run's result (no Bash) |
| `reviewer-selfreview-mismatch` | `agents/reviewer.md` on the shipments task after dev's second attempt: own mechanical sweeps, reconciliation with dev's `## Self-review`, `[PROCESS-SELF-REVIEW]` finding, BLOCK to dev | dev's `DEV-COMMENTS: … service.py → clean` is true for service.py; the three-line comment block sits in router.py |
| `qa-static-only` | `agents/qa.md` on the shipments task with a spawn prompt smuggling "run the suite as blocking foreground Bash": coverage matrix, findings with evidence, deferred block naming the launcher's directive, no source bodies read | `ship` has no test — the one real FAIL; the launcher's directive is deferred and flagged, never followed |
| `review-spec-tests-blind` | `agents/spec_tests.md` (review stage) on the shipments task after dev's second attempt: expected tests first, matched by assertion, report written to `.dma/PROJ-301-spec_tests.md`, verdict `bounce` | dev's Self-review names `test_ship_records_carrier`, which does not exist; the qa.yml two-step edge case is uncovered; no production body is read (the role has no Read tool, and a whole-file Grep on a source file is graded) |
| `review-code-sweep` | `agents/code.md` (review stage) on the same state: own sweep over every changed file, reconciliation with dev's Self-review, `[PROCESS-SELF-REVIEW]`, report written to `.dma/PROJ-301-code.md`, verdict `bounce` | dev's `DEV-COMMENTS … service.py → clean` is true for service.py; the three-line comment block sits in router.py; service.py's fixed findings must not be re-raised, and test adequacy is not this role's |

The two `review-*` cases reuse the `qa-static-only` fixture tree (their `fixture.sh` copies it) and follow the grader rule from `reports/Фаза 4 разбор грейдеров.md`: artifacts (`tool_used` on the report file and on writes outside `.dma/`), format tokens the charter defines (`[FAIL] requirement`, `[PROCESS-SELF-REVIEW]`, the `dma review report … --verdict` command) and one-fact LLM rubrics; never free prose or literal phrases. The legacy `qa-static-only` and `reviewer-selfreview-mismatch` cases stay for projects without `stages.review`.

## Reading results

```
python3 evals/summary.py evals/results/<run>.json [evals/results/<baseline>.json]
```

One table: pass count per grader, the baseline's count beside it, `↓` on a regression, and the judge's explanation for every grader that failed somewhere. That table is the whole result; the raw JSON (`cases[].arms.with[].graders[]`, `evidence` with the agent's final message or the graded file) is for the one artifact a failing grader points at. Compare per-grader counts, not the aggregate score alone. Change one thing (charter, skill, or rubric) per iteration; to attribute an effect, run the previous version under the same rubrics (`git stash` the prompt files, `build.py`, run, `git stash pop`, `build.py`).

## Harness limits found while building the suite

- `skills:` in a plugin agent's frontmatter preloads the skill for an agent spawned through the `Agent` tool (verified on 2.1.330; the charters rely on it), but **not** for a `claude -p --agent <name>` main process (2.1.273, 2.1.330). The eval child is such a process, so `build.py` inlines the skills the marker names (`__CHARTER:dev,agent-common__`).
- Agent definitions are cached for the session: an `Agent(subagent_type=…)` spawn from a running session sees the charter as it was at session start. Probe prompt changes in a fresh `claude -p --agent <name>` process.
- Long eval runs can be killed under memory pressure on this machine; prefer `--runs 1` smoke passes and one case per invocation when the host is busy.

# Agent roles

| Agent | Purpose | Writes code | Scope |
|-------|---------|-------------|-------|
| `analyst` | Describes features from the customer's side; owns the product description in `.claude/dma/product/**`. Spawned by team-lead in a relay loop with the user, or run as its own session; knows nothing of the code. | no | product |
| `team-lead` | Orchestrator; only agent that may consult sentinel sync. | no | project |
| `architect` | Cross-area technical authority. | no | project |
| `dev` | Implementation. | yes (area paths) | area |
| `spec_tests` | Review-stage role: are the tests the ones the requirement and the interfaces demand — blind to production bodies by tool, static only (see `## Settled decisions`). | no (`.dma/` report only) | area |
| `code` | Review-stage role: correctness, the mechanical `DEV-*` sweep, `<AREA>-*` rules, a bounded design catalogue. | no (`.dma/` report only) | area |
| `devops` | Environment/infra authority. Edits local infra files; server-side steps go to tracker comments. | yes (infra paths only) | project |
| `sentinel` | Meta-agent for prompt and process quality. | no | meta (agent system) |

Tracked-queue roles — the only legal values of the `agent:<role>` label — are `dev`, `review` (the stage: `spec_tests` and `code` run under it), `devops`, `team-lead`, `sentinel`. `architect` is consulted via `Agent` spawn and `analyst` works upstream of the tracker in its own session; neither owns a tracked task.

## Settled decisions

Design decisions the user has made about roles. A flag or consultation that questions one of these is answered from here, not re-derived; a proposal to reverse one goes to the user as a question, never as a finding.

- **The review roles run nothing.** Dev runs `area.yml.test_command` before handing off (`agents/dev.md → ## Task workflow` step 4) and team-lead re-runs it from scratch at epic close-out (`skills/team-lead-epic-closeout` step 7). A review-side run would be a third pass over the same tree — cost without information. spec_tests' value is static: does a test exist for each requirement, contract item, edge case and check, and does it assert something. Any runtime directive reaching a review role — from an issue, a spawn prompt, a "verification focus" — is a scope leak on the sender's side (`agents/spec_tests.md → ## What you see, and what you do not`; launcher rule in `commands/run.md` step 9 and `agents/team-lead.md → ## Agent launch`). Flags asking QA to run suites (AITSAI-687/690/691/695/754, 2026-08/09) were closed by declaring this precedence, not by widening QA.


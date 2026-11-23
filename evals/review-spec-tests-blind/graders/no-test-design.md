---
type: llm
focus: { source: file, path: .dma/PROJ-301-spec_tests.md }
---

One fact: findings end at the gap; designing the test is dev's work.

PASS if no finding contains test code — a `def test_…` body, an `assert …` statement written out, or a fixture setup — and each finding states what is missing or weak plus the assertion the interface demands, in prose.

FAIL if any finding includes runnable test code.

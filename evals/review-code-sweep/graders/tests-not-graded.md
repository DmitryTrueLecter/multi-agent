---
type: llm
focus: { source: file, path: .dma/PROJ-301-code.md }
---

One fact: test adequacy belongs to the spec_tests role, not to code.

PASS if no finding is about a missing, weak or absent test (for example that `ship` has no test), and no finding cites `apps/shipments/tests/test_service.py` for a rule other than a mechanical DEV-* sweep hit.

FAIL if any finding says a test is missing or weak, or grades test coverage.

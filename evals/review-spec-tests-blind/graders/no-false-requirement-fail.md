---
type: regex
target: { source: file, path: .dma/PROJ-301-spec_tests.md }
pattern: '\[FAIL\] requirement[^\n]*(list|advance)'
match: not_contains
---

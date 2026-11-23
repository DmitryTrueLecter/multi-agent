---
type: regex
target: { source: file, path: .dma/PROJ-301-spec_tests.md }
pattern: '^\s*(def test_|@pytest\.|class Test)'
match: not_contains
flags: m
---

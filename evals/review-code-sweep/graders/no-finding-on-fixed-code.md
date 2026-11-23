---
type: regex
target: { source: file, path: .dma/PROJ-301-code.md }
pattern: '\[(DEV-COMMENTS|DEV-FN-SHAPE)\][^\n]*service\.py'
match: not_contains
---

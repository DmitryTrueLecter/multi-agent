#!/usr/bin/env python3
"""One table per eval run: pass count per grader, against a baseline when given.

    python3 evals/summary.py evals/results/<run>.json [evals/results/<baseline>.json]

The run JSON is what `claude plugin eval … --json <path>` wrote. The table
answers the only question a run is for — which requirement of the charter
held in how many runs — and prints, for each grader that failed anywhere,
the judge's explanation, so the next step is reading one artifact, not a
report.
"""
from __future__ import annotations

import json
import sys


def table(path: str) -> dict[str, list[bool]]:
    data = json.load(open(path))
    out: dict[str, list[bool]] = {}
    for case in data["cases"]:
        for arm in case["arms"]["with"]:
            for grader in arm["graders"]:
                out.setdefault(grader["name"], []).append(bool(grader["passed"]))
    return out


def explanations(path: str) -> dict[str, list[str]]:
    data = json.load(open(path))
    out: dict[str, list[str]] = {}
    for case in data["cases"]:
        for i, arm in enumerate(case["arms"]["with"]):
            for grader in arm["graders"]:
                if not grader["passed"]:
                    out.setdefault(grader["name"], []).append(f"run {i}: {str(grader.get('explanation') or '').strip()[:300]}")
    return out


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    run = table(argv[0])
    base = table(argv[1]) if len(argv) > 1 else {}
    width = max(len(name) for name in run)
    header = f"{'grader':{width}}  run" + ("   base" if base else "")
    print(header)
    print("-" * len(header))
    regressions = []
    for name in sorted(run):
        passed, total = sum(run[name]), len(run[name])
        line = f"{name:{width}}  {passed}/{total}"
        if base:
            b = base.get(name)
            line += f"   {sum(b)}/{len(b)}" if b else "   new"
            if b and passed < sum(b):
                regressions.append(name)
                line += "   ↓"
        print(line)
    weak = {name for name, results in run.items() if not all(results)}
    if weak:
        print("\nfailed somewhere:")
        for name in sorted(weak):
            for text in explanations(argv[0]).get(name, []):
                print(f"  {name}: {text}")
    if regressions:
        print(f"\nregressions against the baseline: {', '.join(regressions)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

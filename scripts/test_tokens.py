"""The outcome tokens prompts branch on exist in the CLI, literally.

A prompt tells the model "on `CLAIM_FAILED`, pick the next task"; the CLI
prints that word. The two drift independently — a rename in scripts/ leaves a
prompt waiting for a word that never comes. This test reads every UPPER_CASE
token the prompts quote and checks that the CLI, hooks or git can produce it.

Run:  .venv/bin/pytest scripts/test_tokens.py
"""

import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

PROMPT_GLOBS = ("commands/*.md", "agents/*.md", "agents/*/*.md", "skills/*/SKILL.md", "skills/*/*.md")
SOURCE_GLOBS = ("scripts/*.py", "hooks/*.py", "bin/*")

# Backticked ALL_CAPS words with an underscore: the shape of an outcome token
# (`CLAIM_FAILED`), never of an env var we also quote (`CLAUDE_PROJECT_DIR`).
TOKEN_RE = re.compile(r"`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`")

# Quoted in prompts but produced elsewhere, or not an outcome at all.
NOT_CLI_OUTCOMES = {
    # environment and placeholders
    "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA", "CLAUDE_CODE_SUBAGENT_MODEL",
    "ISSUE_KEY", "EPIC_KEY",
    # tracker, git and tooling vocabulary
    "LOCAL_EMB_MODEL", "GIT_DIR", "CI_CD",
}


def prompt_tokens():
    found = {}
    for pattern in PROMPT_GLOBS:
        for path in glob.glob(os.path.join(ROOT, pattern)):
            text = open(path).read()
            for token in TOKEN_RE.findall(text):
                if token in NOT_CLI_OUTCOMES or token.startswith(("HC_", "ARCH_", "DEV_", "PROMPT_", "RULE_")):
                    continue
                found.setdefault(token, set()).add(os.path.relpath(path, ROOT))
    return found


def source_text():
    chunks = []
    for pattern in SOURCE_GLOBS:
        for path in glob.glob(os.path.join(ROOT, pattern)):
            if os.path.basename(path).startswith("test_"):
                continue
            chunks.append(open(path).read())
    return "\n".join(chunks)


def test_every_outcome_token_a_prompt_quotes_is_printed_by_the_cli():
    source = source_text()
    missing = {token: sorted(files) for token, files in prompt_tokens().items() if token not in source}
    assert not missing, (
        "prompts wait for words the CLI never prints:\n"
        + "\n".join(f"  {token}  ({', '.join(files)})" for token, files in sorted(missing.items())))


def test_the_outcome_vocabulary_is_covered():
    """The tokens the orchestration relies on are quoted somewhere — a prompt that
    stopped mentioning one would silently fall back to prose."""
    quoted = set(prompt_tokens())
    for token in ("CLAIM_FAILED", "CHECKS_FAILED", "REVIEW_INCOMPLETE", "REMOTE_BEHIND",
                  "EPIC_MISSING", "SYNC_CONFLICT", "REF_ABSENT", "NO_BACKEND", "QUEUE_EMPTY"):
        assert token in quoted, f"{token} is no longer quoted by any prompt"

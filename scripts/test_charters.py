"""Cross-checks over the prompts that need no judgment — what the sentinel's
full-audit used to do by reading everything once a quarter, run on every change
instead. A rule id a prompt cites must exist where the catalogue says it lives;
a status key a prompt names must exist in the example config every project
starts from.

Run:  .venv/bin/pytest scripts/test_charters.py
"""

import glob
import os
import re

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

PROMPT_FILES = sorted(
    glob.glob(os.path.join(ROOT, "agents", "**", "*.md"), recursive=True)
    + glob.glob(os.path.join(ROOT, "skills", "*", "*.md"))
    + glob.glob(os.path.join(ROOT, "commands", "*.md"))
)


EXAMPLE_BLOCK = re.compile(r"<example>.*?</example>", re.S)


def read(path):
    """The prompt without its `<example>` blocks: an example may invent a rule id
    or a status to show a shape, and that is not a citation."""
    with open(path) as f:
        return EXAMPLE_BLOCK.sub("", f.read())


def citations(pattern):
    """{token: [relative file, ...]} for every match of `pattern` in the prompts."""
    found = {}
    for path in PROMPT_FILES:
        for token in set(re.findall(pattern, read(path))):
            found.setdefault(token, []).append(os.path.relpath(path, ROOT))
    return found


def test_every_dev_rule_a_prompt_cites_is_defined_in_the_catalogue():
    """`agents/dev.md → ## Code standards` is the source of truth for `DEV-*`
    ids; `code.md` and `reviewer.md` cite from it. A cited id with no entry is a
    RULE-GHOST: the reviewer blocks on a rule the dev was never given."""
    catalogue = read(os.path.join(ROOT, "agents", "dev.md"))
    defined = set(re.findall(r"^\*\*(DEV-[A-Z][A-Z-]*[A-Z]) —", catalogue, re.M))
    cited = citations(r"\bDEV-[A-Z][A-Z-]*[A-Z]\b")
    ghosts = {rule: files for rule, files in cited.items() if rule not in defined}
    assert not ghosts, f"cited but not defined in agents/dev.md: {ghosts}"


def test_every_status_key_a_prompt_names_exists_in_the_example_config():
    """Prompts address statuses by semantic key (`<statuses.to_do>`), resolved
    through the project's `config.yml`; `config.example.yml` is what every
    project's config descends from, so a key missing there is schema drift."""
    with open(os.path.join(ROOT, "config.example.yml")) as f:
        example = yaml.safe_load(f)
    keys = set(example["tasks"]["workflow"]["statuses"])
    named = citations(r"statuses\.([a-z_]+)")
    unknown = {key: files for key, files in named.items() if key not in keys}
    assert not unknown, f"status keys named in prompts but absent from config.example.yml: {unknown}"


def test_every_skill_a_charter_dispatches_to_exists():
    """A `Mode:` row or a `skills:` preload naming `dma:<skill>` must point at a
    directory under skills/ — a renamed or deleted skill otherwise fails only at
    spawn time, in a live run."""
    existing = {os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "skills", "*"))}
    referenced = citations(r"`dma:([a-z][a-z0-9-]*)`")
    commands = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "commands", "*.md"))}
    missing = {name: files for name, files in referenced.items()
               if name not in existing and name not in commands and name not in AGENT_NAMES()}
    assert not missing, f"`dma:<name>` referenced but no skill, command or agent has that name: {missing}"


def AGENT_NAMES():
    return {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(ROOT, "agents", "*.md"))}

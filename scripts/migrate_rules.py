"""`dma migrate rules` — the mechanical half of moving prose rules into checks.

For every area under `.claude/dma/areas/<area>/`:

- `review_checks` entries whose `ENFORCEMENT:` clause has the exact mechanical
  shape `<grep …> — any hit is a <SEV>-severity finding` become candidates for
  `check_commands`, wrapped as `! ( <grep …> )` so that "no hit" is the passing
  exit, with the rule ID as a leading comment line so a failing check names
  the rule. A candidate is added only when it passes on the project checkout
  right now: one that fails would block every handoff from the first run,
  and the failure means either a real violation nobody fixed or a grep that
  matches more than the rule (byte-code, comments). Those are listed with
  their first hit, for a task or for a sharper pattern. Every other
  ENFORCEMENT clause ("read each hit …") needs judgment and stays where it
  is; the step lists them for the sentinel pass.
- `guidelines` (area.yml) and `dev.yml → guidelines` are copied verbatim into
  `.claude/rules/<area>.md` with `paths:` taken from `area.yml → paths`, so
  Claude Code loads them only when a matching file is touched. An existing
  rules file is left alone — the sentinel pass prunes it, and a re-run must
  not undo that.

Nothing is removed from `area.yml`: the plugin on the old charters keeps
reading `review_checks` and `guidelines` exactly as before.
"""

import os
import re
import subprocess

import yaml

MECHANICAL = re.compile(r"\s*any (remaining )?hit is a")
ENFORCEMENT = re.compile(r"ENFORCEMENT:?\s*(.*)", re.S)
RULE_ID = re.compile(r"\s*([A-Z][A-Z0-9-]+):")
RULES_HEADER = ("# Rules for area `{area}`\n\nMigrated verbatim from "
                "`.claude/dma/areas/{area}/` on {date}; prune through sentinel `Mode: migrate`.\n")


def split_enforcement(entry):
    """(rule id, command, rest) for a review_checks entry carrying ENFORCEMENT,
    else None."""
    if "ENFORCEMENT" not in entry:
        return None
    clause = ENFORCEMENT.search(entry).group(1)
    command, sep, rest = clause.partition(" — ")
    rule = RULE_ID.match(entry)
    return (rule.group(1) if rule else None), command.strip(), (rest if sep else "")


def is_mechanical(command, rest):
    """The clause is a grep pipeline whose every hit is a finding: every segment
    is a grep, no placeholder, no prose trailing the search (the first segment
    ends in a path, a glob or an option)."""
    if not rest or not MECHANICAL.match(rest) or "<" in command:
        return False
    segments = [seg.strip() for seg in split_pipeline(command)]
    if not all(seg.startswith(("grep ", "rg ")) for seg in segments):
        return False
    last = segments[0].split()[-1].strip("'\"")
    return "/" in last or last.startswith("-") or last.startswith("*") or last.startswith(".")


def split_pipeline(command):
    """Split on `|` outside quotes: a `|` inside a grep pattern is alternation."""
    segments, current, quote = [], [], None
    for ch in command:
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "|":
            segments.append("".join(current))
            current = []
            continue
        current.append(ch)
    segments.append("".join(current))
    return segments


def check_command_for(rule_id, command):
    label = f"# {rule_id}\n" if rule_id else ""
    return f"{label}! ( {command} )"


def convert_area(area_dir):
    """(area config, [(rule id, check command)], judgment-only rule ids)."""
    with open(os.path.join(area_dir, "area.yml")) as f:
        area = yaml.safe_load(f) or {}
    candidates, judgment = [], []
    for entry in area.get("review_checks") or []:
        parts = split_enforcement(entry)
        if parts is None:
            continue
        rule_id, command, rest = parts
        if is_mechanical(command, rest):
            candidates.append((rule_id, check_command_for(rule_id, command)))
        else:
            judgment.append(rule_id or entry[:60])
    return area, candidates, judgment


def passes_now(command, project_dir):
    """(passed, first hit line) for a candidate run from the project root."""
    proc = subprocess.run(command, shell=True, cwd=project_dir, capture_output=True, text=True)
    first = next((line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()), "")
    return proc.returncode == 0, first


def guideline_text(entry):
    """An unquoted entry such as `Follow router patterns: prefix, tags` parses
    as a one-key mapping; the author meant the sentence, so it is restored."""
    if isinstance(entry, dict) and len(entry) == 1:
        key, value = next(iter(entry.items()))
        return f"{key}: {value}" if value is not None else str(key)
    return str(entry)


def rules_paths(area):
    """`.claude/rules` globs are project-root relative; an area whose workspace
    is a nested clone writes its `paths` relative to that clone, so the clone's
    directory goes in front (`**` → `apps/backend/**`)."""
    prefix = ((area.get("workspace") or {}).get("path") or "").strip("/")
    globs = list(area.get("paths") or ["**"])
    if not prefix or os.path.isabs(prefix):
        return globs
    return [f"{prefix}/{g.lstrip('./')}" for g in globs]


def rules_markdown(area_name, area, dev, date):
    lines = ["---", "paths:"]
    for glob_ in rules_paths(area):
        lines.append(f'  - "{glob_}"')
    lines += ["---", "", RULES_HEADER.format(area=area_name, date=date).rstrip(), ""]
    if area.get("guidelines"):
        lines += ["## Guidelines", ""] + [f"- {guideline_text(g)}" for g in area["guidelines"]] + [""]
    if dev.get("guidelines"):
        lines += ["## Dev guidelines", ""] + [f"- {guideline_text(g)}" for g in dev["guidelines"]] + [""]
    return "\n".join(lines).rstrip() + "\n"


def step_rules(project_dir, dry_run, today, only_area=None):
    """`only_area` scopes the step to one area: the judgment pass that follows
    runs one area at a time, and a verbatim rules file written for an area whose
    pass has not come yet would sit in every agent's context meanwhile."""
    areas_dir = os.path.join(project_dir, ".claude", "dma", "areas")
    rules_dir = os.path.join(project_dir, ".claude", "rules")
    if not os.path.isdir(areas_dir):
        print("rules: no areas, skipped")
        return
    if only_area and not os.path.isdir(os.path.join(areas_dir, only_area)):
        print(f"rules: no area named {only_area} under .claude/dma/areas/")
        return
    parse_failed = False
    for name in sorted(os.listdir(areas_dir)):
        if only_area and name != only_area:
            continue
        area_dir = os.path.join(areas_dir, name)
        area_yml = os.path.join(area_dir, "area.yml")
        if not os.path.isfile(area_yml):
            continue
        try:
            area, candidates, judgment = convert_area(area_dir)
            dev_yml = os.path.join(area_dir, "dev.yml")
            dev = {}
            if os.path.isfile(dev_yml):
                with open(dev_yml) as f:
                    dev = yaml.safe_load(f) or {}
        except yaml.YAMLError as e:
            # A hand-edited file with an unquoted backtick or a stray tab: say
            # where, skip the area, and let the caller withhold the stamp.
            mark = getattr(e, "problem_mark", None)
            where = f" (line {mark.line + 1})" if mark else ""
            print(f"rules: {name}: area.yml does not parse{where}: {getattr(e, 'problem', e)}")
            parse_failed = True
            continue
        if "guidelines" not in area and "guidelines" not in dev:
            # The judgment pass removes both blocks last; what it left in
            # review_checks — ENFORCEMENT clauses the code role reads — is a
            # decision, not a backlog, and is not listed again.
            print(f"rules: {name}: migrated, nothing to do")
            continue
        existing = list(area.get("check_commands") or [])
        new, failing = [], []
        for rule_id, command in candidates:
            if command in existing:
                continue
            ok, first_hit = passes_now(command.split("\n")[-1], project_dir)
            (new if ok else failing).append((rule_id, command, first_hit))
        if new:
            print(f"rules: {name}: check_commands +{len(new)}: " + ", ".join(r for r, _, _ in new))
        for rule_id, _, first_hit in failing:
            print(f"rules: {name}: {rule_id} fails on the current checkout, not added — "
                  f"a violation to fix or a grep to sharpen; first hit: {first_hit[:160]}")
        if judgment:
            print(f"rules: {name}: {len(judgment)} ENFORCEMENT clause(s) need judgment, left for sentinel: "
                  + ", ".join(judgment[:6]) + (" …" if len(judgment) > 6 else ""))
        rules_path = os.path.join(rules_dir, f"{name}.md")
        has_guidelines = bool(area.get("guidelines") or dev.get("guidelines"))
        write_rules = not os.path.exists(rules_path) and has_guidelines
        if write_rules:
            print(f"rules: {name}: .claude/rules/{name}.md "
                  f"({len(area.get('guidelines') or [])} + {len(dev.get('guidelines') or [])} guidelines)")
        elif os.path.exists(rules_path):
            print(f"rules: {name}: .claude/rules/{name}.md exists, kept")
        if dry_run or (not new and not write_rules):
            continue
        if new:
            append_check_commands(area_yml, [c for _, c, _ in new])
        if write_rules:
            os.makedirs(rules_dir, exist_ok=True)
            with open(rules_path, "w") as f:
                f.write(rules_markdown(name, area, dev, today))
    if dry_run:
        print("rules: dry run, nothing written")
    return not parse_failed


def append_check_commands(area_yml, commands):
    """Append to `check_commands` without re-serializing the file: the area
    files carry comments and hand formatting that a YAML dump would flatten."""
    with open(area_yml) as f:
        text = f.read()
    block = "".join(f"  - {yaml_scalar(c)}\n" for c in commands)
    match = re.search(r"^check_commands:[ \t]*\n((?:  - .*\n|    .*\n|\n)*)", text, re.M)
    if match:
        end = match.end(1)
        text = text[:end].rstrip("\n") + "\n" + block + text[end:]
    else:
        text = text.rstrip("\n") + "\n\ncheck_commands:\n" + block
    with open(area_yml, "w") as f:
        f.write(text)


def yaml_scalar(value):
    """Multi-line commands as a literal block scalar (the rule-id comment line
    stays readable); single-line ones through the YAML dumper for escaping."""
    if "\n" in value:
        body = "".join(f"    {line}\n" for line in value.split("\n"))
        return "|-\n" + body.rstrip("\n")
    return yaml.safe_dump(value, default_style=None, allow_unicode=True, width=10_000).strip().removesuffix("\n...")

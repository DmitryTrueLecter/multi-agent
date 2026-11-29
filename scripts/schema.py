"""Config schema version: the one switch between a project and the plugin.

`config.yml → schema_version` says which layout the project's dma files are
in. The plugin serves exactly one version; a project on an older one is not
run with compatibility shims — every CLI command but `migrate` refuses with
`CONFIG_OUTDATED`, so the user stops the agents, runs `dma migrate all`
(which writes the current version last), and starts them again.

    dma schema check        exit 0 when current, 15 with the notice otherwise
"""

import os
import re
import sys

import yaml

SCHEMA_VERSION = 2
CONFIG_OUTDATED = 15

HISTORY = {
    1: "guidelines in area.yml, dev → qa → reviewer, no check_commands, no sandbox floor",
    2: "rules in .claude/rules, dev → review stage, check_commands gate, settings floor, credentials in the env file",
}


def version_of(config):
    try:
        return int((config or {}).get("schema_version") or 1)
    except (TypeError, ValueError):
        return 1


def notice(config_path, found):
    return (f"CONFIG_OUTDATED {config_path}: schema_version {found}, this plugin runs {SCHEMA_VERSION} "
            f"({HISTORY.get(SCHEMA_VERSION, '')}). Stop every agent session of this project, run "
            f"`dma migrate all` from the project root, then start them again.")


def check(config_path):
    """None when the project is current (or has no config yet — the command
    that needs one says so itself); the notice text otherwise."""
    if not os.path.exists(config_path):
        return None
    with open(config_path) as f:
        found = version_of(yaml.safe_load(f))
    return None if found == SCHEMA_VERSION else notice(config_path, found)


def require(config_path):
    text = check(config_path)
    if text:
        print(text, file=sys.stderr)
        sys.exit(CONFIG_OUTDATED)


def stamp(text):
    """The config text with `schema_version: <current>` as its first key:
    replaced in place when present, inserted after the leading comments
    otherwise. Comments and hand formatting stay untouched."""
    line = f"schema_version: {SCHEMA_VERSION}"
    if re.search(r"^schema_version:", text, re.M):
        return re.sub(r"^schema_version:.*$", line, text, count=1, flags=re.M)
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines) and (lines[i].startswith("#") or not lines[i].strip()):
        i += 1
    return "".join(lines[:i]) + line + "\n\n" + "".join(lines[i:])


def main(argv):
    import issue

    if argv[:1] == ["check"]:
        text = check(issue.CONFIG_PATH)
        if text:
            print(text)
            return CONFIG_OUTDATED
        print(f"schema_version {SCHEMA_VERSION}: current")
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

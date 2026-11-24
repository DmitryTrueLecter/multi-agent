"""Area configuration, with the one-area project as a first-class case.

A project with `.claude/dma/areas/<area>/` describes each area in `area.yml`
(`paths`, `test_command`, `check_commands`, `review_checks`, …) and `dev.yml`
(`write`). A project without that directory is one area: the same keys live at
the top of `config.yml`, `paths` is everything, and `write` defaults to
everything (the write hook still keeps `devops_paths` out). Tasks there carry
no `area:` label and the CLI prints the area as `-`.

A project that has `areas/` but a task without an `area:` label is not the
one-area case: the task is mislabelled, and the fence stays closed (`write`
empty) until team-lead fixes the label.
"""

import os

import yaml

import issue

SINGLE = None      # the area value for a one-area project

PROJECT_LEVEL_KEYS = ("paths", "test_command", "build_command", "test_levels",
                      "check_commands", "review_checks", "write")


def areas_dir():
    return os.path.join(issue.PROJECT_DIR, ".claude", "dma", "areas")


def has_areas():
    return os.path.isdir(areas_dir())


def normalize(area):
    """`-` (the CLI's spelling of "no area label") and `None` mean the same."""
    return None if area in (None, "-", "") else area


def _read(path):
    if not os.path.isfile(path):
        return None
    with open(path) as f:
        return yaml.safe_load(f) or {}


def area_yml(area):
    """The area's `area.yml`; for a one-area project, the project-level keys
    of `config.yml` in the same shape — whatever `area:` label a task still
    carries from before the project collapsed to one area; `{}` for an unknown
    area of a project that has areas."""
    area = normalize(area)
    if has_areas():
        return (_read(os.path.join(areas_dir(), area, "area.yml")) or {}) if area else {}
    config = issue.load_config()
    data = {k: config[k] for k in PROJECT_LEVEL_KEYS if k in config and k != "write"}
    data.setdefault("paths", ["**"])
    return data


def dev_yml(area):
    """The area's `dev.yml`; for a one-area project, `write` from `config.yml`
    or everything; `{}` for an unknown area (fence closed)."""
    area = normalize(area)
    if has_areas():
        return (_read(os.path.join(areas_dir(), area, "dev.yml")) or {}) if area else {}
    config = issue.load_config()
    return {"write": list(config.get("write") or ["**"])}


def test_command(area):
    return area_yml(area).get("test_command")


def check_commands(area):
    return list(area_yml(area).get("check_commands") or [])


def write_globs(area):
    return list(dev_yml(area).get("write") or [])

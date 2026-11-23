"""dma migrate — bring a project's dma-local files up to the current plugin.

    dma migrate settings [--dry-run]   permissions.deny + sandbox in .claude/settings.json
    dma migrate launch   [--dry-run]   `auto` instead of `bypassPermissions` in .claude/dma/Justfile
    dma migrate rules    [--dry-run]   mechanical ENFORCEMENT greps → check_commands, guidelines → .claude/rules
    dma migrate all      [--dry-run]   every step above, in order

Every step is additive and idempotent: it never removes a key, never rewrites a
value the project already set, and a second run reports nothing to do. The
project keeps working on the old plugin after a step, and on the new plugin
before it — the plugin reads what is there, and these steps only add.

`settings` puts the hard limits where Claude Code enforces them in every
permission mode: `permissions.deny` in `.claude/settings.json` (a hook cannot
override a deny rule, and a plugin cannot ship one — verified on 2.1.330), and
the OS sandbox with a network allowlist derived from the project: its tracker
host, its VCS host, the package registries its stack needs, and the Anthropic
API. Two sandbox facts shape the shape of the block, both verified on 2.1.330:
`excludedCommands` matches only a simple command, so the plugin CLI is excluded
under its bare name (`dma *`, on PATH through the plugin's `bin/`) and under its
absolute path for callers that still spell it out — the latter is machine-
specific and lands in `settings.local.json`; and `credentials.files` denies the
file to excluded commands too, so `.mcp.json` is kept readable for the CLI and
guarded by the Read deny rule plus the Bash hook instead.
"""

import datetime
import json
import os
import subprocess
import sys

import migrate_rules

PROJECT_DIR = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

SETTINGS_PATH = os.path.join(PROJECT_DIR, ".claude", "settings.json")
LOCAL_SETTINGS_PATH = os.path.join(PROJECT_DIR, ".claude", "settings.local.json")
MCP_PATH = os.path.join(PROJECT_DIR, ".mcp.json")
JUSTFILE_PATH = os.path.join(PROJECT_DIR, ".claude", "dma", "Justfile")

DENY_RULES = [
    "Read(./.env)",
    "Read(./.env.*)",
    "Read(./**/.env)",
    "Read(./.mcp.json)",
    "Bash(git push --force *)",
    "Bash(git push -f *)",
    "Bash(git reset --hard *)",
]

# git over SSH never reaches the sandbox proxy, and the CLI runs git and reads
# credentials on the agent's behalf — both stay outside the sandbox (verified
# 2.1.330: a bare-name pattern matches only a simple command, never a pipeline).
EXCLUDED_COMMANDS = [
    "git fetch *",
    "git pull *",
    "git push *",
    "git ls-remote *",
    "git -C * fetch *",
    "git -C * pull *",
    "git -C * push *",
    "git -C * ls-remote *",
    "dma *",
]

ALWAYS_ALLOWED_DOMAINS = ["api.anthropic.com"]
REGISTRY_DOMAINS = {
    "python": ["pypi.org", "files.pythonhosted.org"],
    "node": ["registry.npmjs.org"],
}
VCS_DOMAINS = {
    "bitbucket.org": ["bitbucket.org", "api.bitbucket.org"],
    "github.com": ["github.com", "api.github.com"],
}
LINEAR_DOMAINS = ["api.linear.app"]

LAUNCH_OLD = "--permission-mode bypassPermissions"
LAUNCH_NEW = "--permission-mode auto"


# ------------------------------------------------------------------ helpers

def read_json(path):
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def union_into(target, key, values):
    """Append the values `target[key]` lacks, in order; return how many were added."""
    existing = target.setdefault(key, [])
    added = [v for v in values if v not in existing]
    existing.extend(added)
    return len(added)


def tracker_host(project_dir):
    mcp = read_json(os.path.join(project_dir, ".mcp.json"))
    env = (mcp.get("mcpServers", {}).get("atlassian") or {}).get("env", {})
    url = env.get("JIRA_URL") or os.environ.get("JIRA_URL") or ""
    host = url.split("//", 1)[-1].split("/", 1)[0]
    return host or None


def vcs_host(project_dir):
    result = subprocess.run(["git", "-C", project_dir, "remote", "get-url", "origin"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return None
    url = result.stdout.strip()
    for host in VCS_DOMAINS:
        if host in url:
            return host
    return None


def stacks(project_dir):
    found = []
    if any(os.path.exists(os.path.join(project_dir, f)) for f in ("pyproject.toml", "uv.lock", "requirements.txt")):
        found.append("python")
    if any(os.path.exists(os.path.join(project_dir, f)) for f in ("package.json", "pnpm-lock.yaml", "package-lock.json")):
        found.append("node")
    return found


def tracker_provider(project_dir):
    config_path = os.path.join(project_dir, ".claude", "dma", "config.yml")
    if not os.path.exists(config_path):
        return None
    import yaml
    with open(config_path) as f:
        config = yaml.safe_load(f) or {}
    return (config.get("tasks") or {}).get("provider")


def allowed_domains(project_dir):
    domains = list(ALWAYS_ALLOWED_DOMAINS)
    provider = tracker_provider(project_dir)
    if provider == "linear":
        domains += LINEAR_DOMAINS
    host = tracker_host(project_dir)
    if host and provider != "linear":
        domains.append(host)
    vcs = vcs_host(project_dir)
    if vcs:
        domains += VCS_DOMAINS[vcs]
    for stack in stacks(project_dir):
        domains += REGISTRY_DOMAINS[stack]
    seen, ordered = set(), []
    for d in domains:
        if d not in seen:
            seen.add(d)
            ordered.append(d)
    return ordered


# ------------------------------------------------------------------ steps

def step_settings(project_dir, dry_run):
    settings_path = os.path.join(project_dir, ".claude", "settings.json")
    local_path = os.path.join(project_dir, ".claude", "settings.local.json")
    settings = read_json(settings_path)
    local = read_json(local_path)
    changes = []

    permissions = settings.setdefault("permissions", {})
    n = union_into(permissions, "deny", DENY_RULES)
    if n:
        changes.append(f"permissions.deny: +{n} rule(s)")

    sandbox = settings.setdefault("sandbox", {})
    for key, value in (("enabled", True), ("failIfUnavailable", True), ("allowUnsandboxedCommands", False)):
        if key not in sandbox:
            sandbox[key] = value
            changes.append(f"sandbox.{key}: {json.dumps(value)}")
    n = union_into(sandbox, "excludedCommands", EXCLUDED_COMMANDS)
    if n:
        changes.append(f"sandbox.excludedCommands: +{n}")
    network = sandbox.setdefault("network", {})
    if "allowLocalBinding" not in network:
        # Test suites, fakes and dev servers listen on local ports; this opens no
        # outbound route (loopback connects still go through the proxy rules).
        network["allowLocalBinding"] = True
        changes.append("sandbox.network.allowLocalBinding: true")
    n = union_into(network, "allowedDomains", allowed_domains(project_dir))
    if n:
        changes.append(f"sandbox.network.allowedDomains: +{n}")

    # The absolute CLI path differs per machine: it goes to the gitignored local file.
    local_sandbox = local.setdefault("sandbox", {})
    n = union_into(local_sandbox, "excludedCommands", [f"{PLUGIN_ROOT}/bin/dma *"])
    local_changes = [f"settings.local.json sandbox.excludedCommands: +{n}"] if n else []

    if not changes and not local_changes:
        print("settings: nothing to do")
        return
    for line in changes:
        print(f"settings: {line}")
    for line in local_changes:
        print(f"settings: {line}")
    if dry_run:
        print("settings: dry run, nothing written")
        return
    if changes:
        write_json(settings_path, settings)
        print(f"settings: wrote {settings_path}")
    if local_changes:
        write_json(local_path, local)
        print(f"settings: wrote {local_path}")


def step_launch(project_dir, dry_run):
    path = os.path.join(project_dir, ".claude", "dma", "Justfile")
    if not os.path.exists(path):
        print("launch: no .claude/dma/Justfile, skipped")
        return
    with open(path) as f:
        text = f.read()
    count = text.count(LAUNCH_OLD)
    if not count:
        print("launch: nothing to do")
        return
    print(f"launch: {count} recipe(s) switch {LAUNCH_OLD} -> {LAUNCH_NEW}")
    if dry_run:
        print("launch: dry run, nothing written")
        return
    with open(path, "w") as f:
        f.write(text.replace(LAUNCH_OLD, LAUNCH_NEW))
    print(f"launch: wrote {path}")


def step_rules(project_dir, dry_run):
    migrate_rules.step_rules(project_dir, dry_run, datetime.date.today().isoformat())


STEPS = {"settings": step_settings, "launch": step_launch, "rules": step_rules}


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 1
    step, rest = argv[0], argv[1:]
    dry_run = "--dry-run" in rest
    project_dir = PROJECT_DIR
    if "--project" in rest:
        project_dir = os.path.realpath(rest[rest.index("--project") + 1])
    if step == "all":
        for name in ("settings", "launch", "rules"):
            STEPS[name](project_dir, dry_run)
        return 0
    if step not in STEPS:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    STEPS[step](project_dir, dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

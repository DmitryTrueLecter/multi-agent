"""dma migrate — bring a project's dma-local files up to the current plugin.

    dma migrate settings [--dry-run]   permissions.deny + sandbox in .claude/settings.json
    dma migrate launch   [--dry-run]   current launch recipes in .claude/dma/Justfile (auto mode, env file)
    dma migrate credentials [--dry-run] secrets out of the MCP config into ~/.config/dma/<project>/.env
    dma migrate rules    [--dry-run] [--area <name>]   mechanical ENFORCEMENT greps → check_commands, guidelines → .claude/rules
    dma migrate schema   [--dry-run]   stamp config.yml with the plugin's schema_version (the CLI serves the project again)
    dma migrate all      [--dry-run] [--area <name>]   every step above, in order, schema last (`--area` scopes the rules step)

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

    # A team-lead session waits minutes for its agents and a dev works longer
    # than five minutes between turns: the one-hour prompt cache keeps both
    # warm (keys documented since Claude Code 2.1.242, values "5m" | "1h").
    for key in ("promptCacheTtl", "subagentPromptCacheTtl"):
        if key not in settings:
            settings[key] = "1h"
            changes.append(f'{key}: "1h"')

    # The absolute CLI path differs per machine: it goes to the gitignored local file.
    # Both spellings a caller may use: the repository's real path and the
    # skills-dir symlink `${CLAUDE_PLUGIN_ROOT}` resolves to when loaded that way.
    local_sandbox = local.setdefault("sandbox", {})
    absolute_paths = [f"{PLUGIN_ROOT}/bin/dma *"]
    skills_dir = os.path.join(os.path.expanduser("~"), ".claude", "skills", "dma")
    if os.path.islink(skills_dir) and os.path.realpath(skills_dir) == PLUGIN_ROOT:
        absolute_paths.append(f"{skills_dir}/bin/dma *")
    n = union_into(local_sandbox, "excludedCommands", absolute_paths)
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


def template_history():
    """Every version of the plugin's Justfile template, as installed and as
    `migrate launch` once patched it: a project copy equal to any of them is
    unmodified and can take the current template whole."""
    log = subprocess.run(["git", "-C", PLUGIN_ROOT, "log", "--format=%H", "--", "Justfile"],
                         capture_output=True, text=True)
    versions = set()
    for sha in log.stdout.split():
        shown = subprocess.run(["git", "-C", PLUGIN_ROOT, "show", f"{sha}:Justfile"],
                               capture_output=True, text=True)
        if shown.returncode == 0:
            versions.add(shown.stdout)
            versions.add(shown.stdout.replace(LAUNCH_OLD, LAUNCH_NEW))
    return versions


def step_launch(project_dir, dry_run):
    path = os.path.join(project_dir, ".claude", "dma", "Justfile")
    if not os.path.exists(path):
        print("launch: no .claude/dma/Justfile, skipped")
        return
    with open(path) as f:
        text = f.read()
    with open(os.path.join(PLUGIN_ROOT, "Justfile")) as f:
        current = f.read()
    if text == current:
        print("launch: nothing to do")
        return
    if text in template_history():
        print("launch: the project's Justfile is an unmodified older template; replacing it with the current one")
        if dry_run:
            print("launch: dry run, nothing written")
            return
        with open(path, "w") as f:
            f.write(current)
        print(f"launch: wrote {path}")
        return
    count = text.count(LAUNCH_OLD)
    if count:
        print(f"launch: {count} recipe(s) switch {LAUNCH_OLD} -> {LAUNCH_NEW}")
        if not dry_run:
            with open(path, "w") as f:
                f.write(text.replace(LAUNCH_OLD, LAUNCH_NEW))
            print(f"launch: wrote {path}")
    print("launch: the project's Justfile is customized; carry over the `load_env` prefix from the "
          "plugin's Justfile by hand so the launch exports ~/.config/dma/<project>/.env")


def step_credentials(project_dir, dry_run):
    """Secrets out of the MCP config into ~/.config/dma/<project>/.env (0600);
    `${VAR}` placeholders stay behind for Claude Code and the CLI to expand.
    The sandbox then hides the variables from sandboxed commands
    (credentials.envVars, settings.json) and the env file from them
    (credentials.files, absolute path, settings.local.json)."""
    import creds as creds_module

    mcp_path = os.path.join(project_dir, ".mcp.json")
    env_path = creds_module.env_file(project_dir)
    if not os.path.exists(mcp_path):
        # Absent, or hidden from this process by the project's own deny rule once
        # the floor is in place — in a Claude session the file reads as missing.
        if os.path.exists(env_path):
            print(f"credentials: already in {env_path}; the MCP config is not readable from here, nothing to do")
        else:
            print("credentials: no readable MCP config, skipped (run `just dma migrate credentials` from a terminal "
                  "if the project has one with secrets in it)")
        return
    mcp = read_json(mcp_path)
    moved, changes = {}, []
    for server in ("atlassian", "linear"):
        env = ((mcp.get("mcpServers") or {}).get(server) or {}).get("env") or {}
        for key in creds_module.SECRET_KEYS:
            value = env.get(key)
            if value and not creds_module.PLACEHOLDER.match(str(value)):
                moved[key] = value
                env[key] = "${" + key + "}"
                changes.append(f"{server}.env.{key} → ${{{key}}}")

    settings_path = os.path.join(project_dir, ".claude", "settings.json")
    local_path = os.path.join(project_dir, ".claude", "settings.local.json")
    settings, local = read_json(settings_path), read_json(local_path)
    present = set(creds_module.read_env_file(env_path)) | set(moved)
    env_keys = sorted(k for k in creds_module.SECRET_KEYS if k in present)
    sandbox_creds = settings.setdefault("sandbox", {}).setdefault("credentials", {})
    existing_vars = {e.get("name") for e in sandbox_creds.get("envVars") or []}
    new_vars = [{"name": k, "mode": "deny"} for k in env_keys if k not in existing_vars]
    if new_vars:
        sandbox_creds.setdefault("envVars", []).extend(new_vars)
        changes.append(f"sandbox.credentials.envVars: +{len(new_vars)} (deny for sandboxed commands)")
    local_creds = local.setdefault("sandbox", {}).setdefault("credentials", {})
    local_files = {e.get("path") for e in local_creds.get("files") or []}
    if env_keys and env_path not in local_files:
        local_creds.setdefault("files", []).append({"path": env_path, "mode": "deny"})
        changes.append(f"settings.local.json sandbox.credentials.files: +{env_path}")

    if not changes:
        print("credentials: nothing to do")
        return
    for line in changes:
        print(f"credentials: {line}")
    if dry_run:
        print("credentials: dry run, nothing written")
        return
    if moved:
        os.makedirs(os.path.dirname(env_path), mode=0o700, exist_ok=True)
        existing = creds_module.read_env_file(env_path)
        existing.update(moved)
        with open(env_path, "w") as f:
            for key, value in existing.items():
                f.write(f"{key}={value}\n")
        os.chmod(env_path, 0o600)
        print(f"credentials: wrote {env_path} ({len(moved)} value(s) moved)")
        write_json(mcp_path, mcp)
        print(f"credentials: wrote {mcp_path} (placeholders)")
    if new_vars:
        write_json(settings_path, settings)
        print(f"credentials: wrote {settings_path}")
    if env_keys and env_path not in local_files:
        write_json(local_path, local)
        print(f"credentials: wrote {local_path}")


def step_rules(project_dir, dry_run, only_area=None):
    """True when every area file parsed; a broken one is reported, not raised."""
    return migrate_rules.step_rules(project_dir, dry_run, datetime.date.today().isoformat(), only_area)


def step_schema(project_dir, dry_run):
    """Stamp `schema_version` last: every other step has run, and from here the
    CLI serves the project again (scripts/schema.py)."""
    import schema

    path = os.path.join(project_dir, ".claude", "dma", "config.yml")
    if not os.path.exists(path):
        print("schema: no config.yml, skipped")
        return
    with open(path) as f:
        text = f.read()
    stamped = schema.stamp(text)
    if stamped == text:
        print(f"schema: nothing to do (schema_version {schema.SCHEMA_VERSION})")
        return
    print(f"schema: config.yml → schema_version {schema.SCHEMA_VERSION}")
    if dry_run:
        return
    with open(path, "w") as f:
        f.write(stamped)


STEPS = {"settings": step_settings, "launch": step_launch, "credentials": step_credentials,
         "rules": step_rules, "schema": step_schema}


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 1
    step, rest = argv[0], argv[1:]
    dry_run = "--dry-run" in rest
    project_dir = PROJECT_DIR
    if "--project" in rest:
        project_dir = os.path.realpath(rest[rest.index("--project") + 1])
    only_area = rest[rest.index("--area") + 1] if "--area" in rest else None
    if step == "all":
        for name in ("settings", "launch", "credentials"):
            STEPS[name](project_dir, dry_run)
        if step_rules(project_dir, dry_run, only_area) is False:
            print("schema: not stamped — fix the area file(s) reported above and run `dma migrate all` again "
                  "(the finished steps are additive and skip)")
            return 1
        step_schema(project_dir, dry_run)
        return 0
    if step not in STEPS:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    if step == "rules":
        return 0 if step_rules(project_dir, dry_run, only_area) is not False else 1
    STEPS[step](project_dir, dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

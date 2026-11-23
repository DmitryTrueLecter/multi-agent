"""Credentials: environment first, the per-project env file second, placeholders expanded.

The MCP config used to carry the tracker and VCS secrets as literals, which
made the file itself a secret: unreadable to sandboxed commands, which is why
the CLI had to run outside the sandbox. `dma migrate credentials` moves the
secrets to `~/.config/dma/<project>/.env` (mode 0600) and leaves `${VAR}`
placeholders behind, which Claude Code expands for the MCP server and this
module expands for the CLI. The launch recipes export the file before
`claude` starts; the CLI also reads it itself, so a `dma` call from any shell
works the same.
"""

import os
import re

PLACEHOLDER = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*))?\}$")
SECRET_KEYS = ("JIRA_USERNAME", "JIRA_API_TOKEN", "BITBUCKET_USERNAME", "BITBUCKET_APP_PASSWORD", "LINEAR_API_KEY")


def env_file(project_dir):
    return os.path.join(os.path.expanduser("~"), ".config", "dma", os.path.basename(project_dir), ".env")


def read_env_file(path):
    values = {}
    if not os.path.exists(path):
        return values
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def expand(value, project_dir):
    """A literal stays; `${VAR}` resolves from the environment, then from the
    project's env file, then to the `:-default`; unresolved → None."""
    if value is None:
        return None
    match = PLACEHOLDER.match(str(value))
    if not match:
        return value
    name, default = match.group(1), match.group(2)
    if os.environ.get(name):
        return os.environ[name]
    from_file = read_env_file(env_file(project_dir)).get(name)
    if from_file:
        return from_file
    return default


def resolve(creds, key, project_dir):
    """The value for `key`: the (expanded) config entry, else the environment,
    else the project's env file."""
    value = expand(creds.get(key), project_dir)
    if value:
        return value
    return os.environ.get(key) or read_env_file(env_file(project_dir)).get(key)

---
description: "Initialize dma project-local scaffolding (config.yml, arch.yml, Justfile, the analyst's product/ templates) into .claude/dma/. Idempotent — never overwrites existing files."
---

Run the dma plugin's installer against this project and report what it created or skipped:

`bash "${CLAUDE_PLUGIN_ROOT}/install.sh" "${CLAUDE_PROJECT_DIR}"`

If `.claude/dma/config.yml` was just created, tell the user to fill it in — it ships as a blank template (tracker provider, project/team key, workflow statuses).

Then put the security floor in place — deny rules and the sandbox in `.claude/settings.json`, `auto` mode in the launch recipes:

`"${CLAUDE_PLUGIN_ROOT}/bin/dma" migrate all`

Report its output. Both steps are additive and idempotent, so re-running `/dma:init` on an initialized project changes nothing it already has. On a Linux host, remind the user that the sandbox needs `bubblewrap` and `socat` installed (healthcheck HC-SEC-003).

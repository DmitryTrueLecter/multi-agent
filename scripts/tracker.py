"""One shape for an issue, whichever tracker it came from.

`dma issue` and `dma board` used to read Jira's payload directly —
`data["fields"]["status"]["name"]`, JQL strings, numeric transition ids. That
tied every command to one tracker. Here each backend answers in the same shape,
so the commands are written once:

    {"key", "title", "status", "labels", "parent": {"key", "type"} | None,
     "description", "blockers": [{"key", "status"}],
     "comments": [{"author", "created", "body"}]}   # newest first

`status` and the `status_key` arguments are two different things: a status_key is
a semantic name from `config.yml` (`to_do`, `code_review`), and the backend turns
it into whatever that project's tracker calls it — a display name plus, for Jira,
the numeric transition id it insists on.
"""

import contextlib
import datetime
import os
import re

import yaml

import issue as issue_module

BLOCKED_BY = "is blocked by"


def issue_number(key):
    """`DMI-150` → 150; a key with no numeric tail sorts first."""
    tail = key.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else -1


class TrackerError(Exception):
    pass


class Unsupported(Exception):
    """The configured provider has no backend here; the caller falls back."""


# --------------------------------------------------------------------- jira

class JiraTracker:
    provider = "jira"

    def __init__(self, config):
        self.config = config
        self.api = issue_module.Jira(*issue_module.load_credentials())
        self.statuses = config["tasks"]["workflow"]["statuses"]
        self.project = config["tasks"]["project_key"]

    # -- naming ---------------------------------------------------------

    def status_name(self, status_key):
        return self.statuses[status_key]

    def pinned_transition(self, status_key):
        """An id the project wrote under `tasks.jira.transitions` — an override,
        never a requirement."""
        return ((self.config.get("tasks", {}).get("jira") or {}).get("transitions") or {}).get(status_key) or None

    def validate_status(self, status_key, key=None):
        """Fail before any write when the target status is out of reach: a pinned
        id is taken on trust; otherwise the name must exist in the project's
        workflow and, when the issue is known, a transition to it must be on
        offer from where the issue stands now."""
        if self.pinned_transition(status_key):
            return
        name = self.status_name(status_key)
        known = self.project_statuses()
        if name not in known:
            raise TrackerError(f"status \"{name}\" (tasks.workflow.statuses.{status_key}) is not in the "
                               f"project's workflow; it has: {', '.join(sorted(known))}")
        if key:
            self.transition_id(status_key, key)

    def project_statuses(self):
        if not hasattr(self, "_project_statuses"):
            self._project_statuses = self.api.project_statuses(self.project)
        return self._project_statuses

    def transition_id(self, status_key, key):
        """The transition that takes `key` to the status: the pinned id when the
        project wrote one, else the one whose `to.name` is the status name among
        the transitions Jira offers from the issue's current status."""
        pinned = self.pinned_transition(status_key)
        if pinned:
            return pinned
        name = self.status_name(status_key)
        offered = self.api.get_transitions(key)
        for transition in offered:
            if (transition.get("to") or {}).get("name") == name:
                return transition["id"]
        reachable = ", ".join(sorted((t.get("to") or {}).get("name", "?") for t in offered)) or "none"
        raise TrackerError(f"no transition to \"{name}\" from {key}'s current status; the workflow offers: {reachable}")

    # -- reads ----------------------------------------------------------

    def read(self, key):
        return self._normalize(self.api.get_issue(key))

    def _normalize(self, data):
        fields = data["fields"]
        parent = fields.get("parent")
        blockers = []
        for link in fields.get("issuelinks") or []:
            inward = link.get("inwardIssue")
            if inward and (link.get("type") or {}).get("inward") == BLOCKED_BY:
                blockers.append({"key": inward["key"], "status": inward["fields"]["status"]["name"]})
        comments = [{"author": (c.get("author") or {}).get("displayName", "?"),
                     "created": c.get("created", ""), "body": c.get("body") or ""}
                    for c in reversed(((fields.get("comment") or {}).get("comments") or []))]
        return {
            "key": data["key"],
            "title": fields.get("summary", ""),
            "status": fields["status"]["name"],
            "labels": list(fields.get("labels") or []),
            "parent": {"key": parent["key"],
                       "type": "group" if parent["fields"]["issuetype"]["name"] == "Epic" else "task"}
            if parent else None,
            "description": fields.get("description") or "",
            "blockers": blockers,
            "comments": comments,
        }

    def comments(self, key):
        return [{"author": (c.get("author") or {}).get("displayName", "?"),
                 "created": c.get("created", ""), "body": c.get("body") or ""}
                for c in self.api.get_comments(key)]

    def search(self, status=None, status_not=None, label=None, labels=None, parent=None,
               kind=None, exclude_key=None, oldest_first=False):
        """Every filter is part of the query. Keeping one of them client-side would
        mean filtering a page that the server already truncated."""
        clauses = [f'parent = "{parent}"'] if parent else [f"project = {self.project}"]
        if status:
            clauses.append(f'status = "{status}"')
        if status_not:
            clauses.append(f'status != "{status_not}"')
        for name in ([label] if label else []) + list(labels or []):
            clauses.append(f'labels = "{name}"')
        if kind:
            clauses.append(f"issuetype {'=' if kind == 'group' else '!='} Epic")
        if exclude_key:
            clauses.append(f"key != {exclude_key}")
        jql = " AND ".join(clauses) + (" ORDER BY created ASC" if oldest_first else "")
        rows = self.api.search(jql, fields="summary,status,labels,parent")
        return [{"key": r["key"],
                 "title": r["fields"].get("summary", ""),
                 "status": r["fields"]["status"]["name"],
                 "labels": list(r["fields"].get("labels") or []),
                 "parent": (r["fields"].get("parent") or {}).get("key")}
                for r in rows]

    # -- writes ---------------------------------------------------------

    def set_status(self, key, status_key):
        self.api.transition(key, self.transition_id(status_key, key))

    def set_labels(self, key, labels):
        self.api.set_labels(key, labels)

    def add_comment(self, key, body):
        self.api.add_comment(key, body)

    def create(self, kind, summary, description=None, labels=None, parent=None, state_key=None):
        fields = {"project": {"key": self.project},
                  "summary": summary,
                  "issuetype": {"name": "Epic" if kind == "group" else "Task"}}
        if description:
            fields["description"] = description
        if labels:
            fields["labels"] = list(labels)
        if parent:
            fields["parent"] = {"key": parent}
        created = self.api.call("POST", "issue", {"fields": fields})
        key = created["key"]
        # The project's create-time status is whatever its workflow says — not
        # necessarily to_do — so the requested one is applied unless it matched,
        # and then read back: an issue parked in the wrong queue is invisible to
        # whoever picks that queue.
        if state_key and self.read(key)["status"] != self.status_name(state_key):
            # Whatever goes wrong from here, the issue already exists — say which
            # one, or the caller is left with an orphan it cannot name.
            try:
                self.set_status(key, state_key)
            except issue_module.JiraError as e:
                raise TrackerError(f"created {key}, but the move to "
                                   f"'{self.status_name(state_key)}' was refused: {e}")
            actual = self.read(key)["status"]
            if actual != self.status_name(state_key):
                raise TrackerError(f"created {key}, but it is in '{actual}' and not "
                                   f"'{self.status_name(state_key)}'")
        return key

    def add_blocks(self, key, blocked_keys):
        """`key` blocks each of `blocked_keys`. Verified against a live tracker:
        in a Blocks link the *inward* issue is the blocker, so the new issue goes
        there and the blocked one is outward."""
        for blocked in blocked_keys:
            self.api.call("POST", "issueLink", {
                "type": {"name": "Blocks"},
                "inwardIssue": {"key": key},
                "outwardIssue": {"key": blocked}})

    def claim(self, key):
        """The transition to in_progress is the claim: the workflow refuses the
        second runner, and that refusal is not retried."""
        try:
            self.api.transition(key, self.transition_id("in_progress", key))
        except issue_module.JiraError as e:
            return False, str(e)
        except TrackerError as e:
            # No transition to in_progress on offer: the issue is already there
            # (another runner's claim) or the workflow never allows it from here.
            return False, str(e)
        return True, ""


# ------------------------------------------------------------------- linear

class LinearTracker:
    provider = "linear"

    def __init__(self, config):
        import linear_api

        self.linear_api = linear_api
        key = linear_api.load_key(issue_module.MCP_PATH)
        if not key:
            raise TrackerError(
                "Linear API key not found: set LINEAR_API_KEY, or LINEAR_API_KEY_FILE, or "
                f"mcpServers.linear.env.LINEAR_API_KEY in {issue_module.MCP_PATH}")
        tasks = config["tasks"]
        if not tasks.get("team_key"):
            raise TrackerError("tasks.team_key is not set in config.yml — Linear needs the team key")
        self.api = linear_api.Linear(key, tasks["team_key"])
        self.statuses = tasks["workflow"]["statuses"]
        self.project = tasks.get("project")

    def status_name(self, status_key):
        return self.statuses[status_key]

    def validate_status(self, status_key, key=None):
        """Resolving the state name now means a typo is reported before any write,
        and the message lists what the team actually has. Linear states need no
        transition, so `key` is not consulted."""
        try:
            self.api.state_id(self.status_name(status_key))
        except self.linear_api.LinearError as e:
            raise TrackerError(str(e))

    # -- reads ----------------------------------------------------------

    def read(self, key):
        data = self.api.issue(key)
        parent = data.get("parent")
        return {
            "key": data["identifier"],
            "title": data.get("title", ""),
            "status": data["state"]["name"],
            "labels": [n["name"] for n in data["labels"]["nodes"]],
            # Linear has no epics; a parent issue is this system's "group".
            "parent": {"key": parent["identifier"], "type": "group"} if parent else None,
            "description": data.get("description") or "",
            "blockers": [{"key": b["identifier"], "status": b["state"]["name"]}
                         for b in self.api.blockers(key)],
            "comments": self.comments(key),
        }

    def comments(self, key):
        return [{"author": ((c.get("user") or c.get("botActor") or {}).get("name", "?")),
                 "created": c.get("createdAt", ""), "body": c.get("body") or ""}
                for c in self.api.comments(key)]

    def search(self, status=None, status_not=None, label=None, labels=None, parent=None,
               kind=None, exclude_key=None, oldest_first=False):
        # Linear has one issue type; the grouping this system calls a group is a
        # parent issue, so `kind` filters on whether the issue has sub-issues.
        rows = self.api.search(status=status, status_not=status_not,
                               labels=([label] if label else []) + list(labels or []),
                               parent=parent, project=self.project if not parent else None,
                               exclude_key=exclude_key, kind=kind)
        found = [{"key": r["identifier"],
                  "title": r.get("title", ""),
                  "status": r["state"]["name"],
                  "labels": [n["name"] for n in r["labels"]["nodes"]],
                  "parent": (r.get("parent") or {}).get("identifier")}
                 for r in rows]
        # Identifiers grow with creation: DMI-99 is older than DMI-150, which a
        # string sort would put first.
        return sorted(found, key=lambda r: issue_number(r["key"])) if oldest_first else found

    # -- writes ---------------------------------------------------------

    def set_status(self, key, status_key):
        self.api.set_state(key, self.status_name(status_key))

    def set_labels(self, key, labels):
        self.api.set_labels(key, labels)

    def add_comment(self, key, body):
        self.api.add_comment(key, body)

    def create(self, kind, summary, description=None, labels=None, parent=None, state_key=None):
        # Linear has one issue type; `kind` only decides whether a parent is set.
        payload = {"teamId": self.api.team_id(), "title": summary}
        if self.project:
            # search() scopes the board by project; an issue outside it is invisible.
            payload["projectId"] = self.api.project_id(self.project)
        if description:
            payload["description"] = description
        if labels:
            payload["labelIds"] = self.api.label_ids(list(labels))
        if parent:
            payload["parentId"] = self.api.issue(parent)["id"]
        if state_key:
            payload["stateId"] = self.api.state_id(self.status_name(state_key))
        created = self.api.call(
            "mutation Make($input: IssueCreateInput!) { issueCreate(input: $input)"
            " { success issue { identifier state { name } } } }", {"input": payload})
        issue = created["issueCreate"]["issue"]
        key = issue["identifier"]
        # Linear falls back to the team's default state when it will not take the
        # one asked for; say so rather than leaving the caller to discover it.
        if state_key and issue["state"]["name"].lower() != self.status_name(state_key).lower():
            try:
                self.set_status(key, state_key)
            except self.linear_api.LinearError as e:
                raise TrackerError(f"created {key}, but the move to "
                                   f"'{self.status_name(state_key)}' failed: {e}")
            actual = self.api.issue(key)["state"]["name"]
            if actual.lower() != self.status_name(state_key).lower():
                raise TrackerError(f"created {key}, but it is in '{actual}' and not "
                                   f"'{self.status_name(state_key)}'")
        return key

    def add_blocks(self, key, blocked_keys):
        """`key` blocks each of `blocked_keys` — the relation is stored from the
        blocking issue, which is how `dma issue read` finds it on the other side."""
        issue_id = self.api.issue(key)["id"]
        for blocked in blocked_keys:
            self.api.call(
                "mutation Relate($input: IssueRelationCreateInput!) {"
                " issueRelationCreate(input: $input) { success } }",
                {"input": {"issueId": issue_id, "relatedIssueId": self.api.issue(blocked)["id"],
                           "type": "blocks"}})

    def claim(self, key):
        """Linear has no transition the workflow can refuse, so the claim is a
        write followed by a read-back: whoever the tracker reports as in progress
        after the dust settles is the one that got it."""
        wanted = self.status_name("in_progress")
        # Without a workflow to refuse in_progress → in_progress, an issue another
        # runner already holds is refused here; the read-to-write window remains.
        before = self.api.issue(key)["state"]["name"]
        if before.lower() == wanted.lower():
            return False, f"already {before}"
        self.api.set_state(key, wanted)
        current = self.api.issue(key)["state"]["name"]
        if current.lower() != wanted.lower():
            return False, f"state is {current}, not {wanted}"
        return True, ""


# -------------------------------------------------------------------- local

class LocalTracker:
    """A board of Markdown files in the project, for when there is no tracker:

        .claude/dma/tasks/<status_key>/<KEY>.md

    The folder an issue sits in is its status — nothing in the file repeats it —
    so dragging a file from `to_do/` to `on_hold/` in an editor is a transition.
    Folders are named by the semantic keys of `tasks.workflow.statuses`; what
    `read` and `search` report as `status` is the display name beside the key, as
    with the other backends. The file:

        ---
        title: Add the export endpoint
        kind: task              # or group
        parent: LOC-1
        labels: [area:api, agent:dev]
        blocks: [LOC-7]         # this issue blocks LOC-7
        created: 2026-12-08T10:00:00Z
        ---
        the description

        <!-- dma:comment created=2026-12-08T10:05:00Z author=dma -->
        a comment, oldest first in the file

    The board is per-checkout state: a branch must not carry its own copy of
    who-is-where, so the folder ignores itself (`tasks/.gitignore` holds `*`).
    Every read and write takes one lock on `tasks/.lock`; the claim is a move
    out of the issue's folder under that lock, so of two runners one wins.
    """

    provider = "local"
    KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-\d+$")
    COMMENT = re.compile(r"^<!-- dma:comment created=(\S+) author=(\S+) -->$")

    def __init__(self, config, root=None):
        tasks = config["tasks"]
        self.prefix = tasks.get("project_key")
        if not self.prefix or not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", str(self.prefix)):
            raise TrackerError("tasks.project_key is not set in config.yml — the local board "
                               "needs it as the issue prefix (e.g. LOC → LOC-1)")
        self.statuses = tasks["workflow"]["statuses"]
        self.by_name = {name: key for key, name in self.statuses.items()}
        self.root = root or os.path.join(issue_module.PROJECT_DIR, ".claude", "dma", "tasks")
        # A folder per status to drag files into — awaiting_sign only where the
        # project uses it (`vcs.human_prs`); a move there makes its folder.
        signing = bool((config.get("vcs") or {}).get("human_prs"))
        for status_key in self.statuses:
            if status_key != "awaiting_sign" or signing:
                os.makedirs(os.path.join(self.root, status_key), exist_ok=True)
        ignore = os.path.join(self.root, ".gitignore")
        if not os.path.exists(ignore):
            with open(ignore, "w") as f:
                f.write("*\n")

    def status_name(self, status_key):
        return self.statuses[status_key]

    def validate_status(self, status_key, key=None):
        """Any status can follow any other: there is no workflow to consult, only
        the folder to exist."""
        if status_key not in self.statuses:
            raise TrackerError(f"status key '{status_key}' is not in tasks.workflow.statuses; "
                               f"it has: {', '.join(self.statuses)}")

    # -- storage --------------------------------------------------------

    @contextlib.contextmanager
    def _locked(self):
        # Imported here: fcntl is POSIX-only, and the Jira and Linear backends
        # must not depend on it.
        import fcntl

        with open(os.path.join(self.root, ".lock"), "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _check_key(self, key):
        # The key becomes a path: nothing but PREFIX-N gets near the filesystem.
        if not self.KEY.match(key or ""):
            raise TrackerError(f"'{key}' is not an issue key (PREFIX-N)")

    def _locate(self, key):
        """(status_key, path) of the issue; an issue in two folders is a board a
        human copied instead of moved, and no guess is made between them."""
        self._check_key(key)
        found = [(s, os.path.join(self.root, s, key + ".md")) for s in self.statuses
                 if os.path.isfile(os.path.join(self.root, s, key + ".md"))]
        if not found:
            raise TrackerError(f"{key} not found under {self.root}")
        if len(found) > 1:
            raise TrackerError(f"{key} is in more than one status folder: "
                               f"{', '.join(s for s, _ in found)} — keep one")
        return found[0]

    def _all(self):
        """Every issue on the board, as (status_key, key, record)."""
        for status_key in self.statuses:
            folder = os.path.join(self.root, status_key)
            if not os.path.isdir(folder):
                continue
            for name in sorted(os.listdir(folder)):
                key = name[:-3]
                if name.endswith(".md") and self.KEY.match(key):
                    yield status_key, key, self._load(os.path.join(folder, name))

    @classmethod
    def _load(cls, path):
        """Lenient: a file a human dropped in with no front matter is an issue
        whose title is its first line."""
        with open(path) as f:
            text = f.read()
        meta, body = {}, text
        if text.startswith("---\n"):
            end = text.find("\n---\n", 4)
            if end == -1 and text.rstrip("\n").endswith("\n---"):
                end = len(text.rstrip("\n")) - 4
            if end != -1:
                try:
                    meta = yaml.safe_load(text[4:end])
                except yaml.YAMLError as e:
                    raise TrackerError(f"{path}: the front matter is not valid YAML: {e}")
                meta = meta if isinstance(meta, dict) else {}
                body = text[end + 5:]
        description, comments, current = [], [], None
        for line in body.split("\n"):
            marker = cls.COMMENT.match(line)
            if marker:
                current = {"author": marker.group(2), "created": marker.group(1), "lines": []}
                comments.append(current)
            elif current is not None:
                current["lines"].append(line)
            else:
                description.append(line)
        description = "\n".join(description).strip("\n")
        if not meta.get("title"):
            first = next((l for l in description.split("\n") if l.strip()), "")
            meta["title"] = first.lstrip("# ").strip()
        return {
            "title": str(meta.get("title") or ""),
            "kind": "group" if meta.get("kind") == "group" else "task",
            "parent": meta.get("parent") or None,
            "labels": [str(l) for l in meta.get("labels") or []],
            "blocks": [str(b) for b in meta.get("blocks") or []],
            "created": str(meta.get("created") or ""),
            "description": description,
            "comments": [{"author": c["author"], "created": c["created"],
                          "body": "\n".join(c["lines"]).strip("\n")} for c in comments],
        }

    @classmethod
    def _escape(cls, text):
        """A line of a body that reads as a comment marker would split it on the
        next load; a leading space keeps it text."""
        return "\n".join(" " + l if l.startswith("<!-- dma:") else l for l in text.split("\n"))

    @classmethod
    def _render(cls, record):
        meta = {"title": record["title"], "kind": record["kind"]}
        if record["parent"]:
            meta["parent"] = record["parent"]
        meta["labels"] = record["labels"]
        if record["blocks"]:
            meta["blocks"] = record["blocks"]
        if record["created"]:
            meta["created"] = record["created"]
        out = ["---", yaml.safe_dump(meta, sort_keys=False, allow_unicode=True,
                                     default_flow_style=None).rstrip("\n"), "---", ""]
        if record["description"]:
            out += [cls._escape(record["description"]), ""]
        for c in record["comments"]:
            out += [f"<!-- dma:comment created={c['created']} author={c['author']} -->",
                    cls._escape(c["body"]), ""]
        return "\n".join(out)

    @staticmethod
    def _write(path, text):
        """Whole-file replace: a reader never sees half a file."""
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)

    def _update(self, key, change):
        with self._locked():
            _, path = self._locate(key)
            record = self._load(path)
            change(record)
            self._write(path, self._render(record))

    @staticmethod
    def _now():
        return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # -- reads ----------------------------------------------------------

    def read(self, key):
        with self._locked():
            status_key, path = self._locate(key)
            record = self._load(path)
            parent = None
            if record["parent"]:
                # A parent that is gone is a broken board, not a task without an
                # epic: answering "no group" would quietly move the work off the
                # epic branch onto dev.
                try:
                    _, parent_path = self._locate(record["parent"])
                except TrackerError as e:
                    raise TrackerError(f"{key} names parent {record['parent']}, which is not on the board: {e}")
                parent = {"key": record["parent"], "type": self._load(parent_path)["kind"]}
            blockers = [{"key": k, "status": self.statuses[s]}
                        for s, k, r in self._all() if key in r["blocks"]]
        return {
            "key": key,
            "title": record["title"],
            "status": self.statuses[status_key],
            "labels": record["labels"],
            "parent": parent,
            "description": record["description"],
            "blockers": sorted(blockers, key=lambda b: issue_number(b["key"])),
            "comments": list(reversed(record["comments"])),
        }

    def comments(self, key):
        return self.read(key)["comments"]

    def search(self, status=None, status_not=None, label=None, labels=None, parent=None,
               kind=None, exclude_key=None, oldest_first=False):
        """`status` and `status_not` are display names, as the other backends take
        them; a name no folder carries matches nothing."""
        wanted = ([label] if label else []) + list(labels or [])
        with self._locked():
            rows = [{"key": k, "title": r["title"], "status": self.statuses[s],
                     "labels": r["labels"], "parent": r["parent"]}
                    for s, k, r in self._all()
                    if (status is None or self.statuses[s] == status)
                    and (status_not is None or self.statuses[s] != status_not)
                    and all(w in r["labels"] for w in wanted)
                    and (parent is None or r["parent"] == parent)
                    and (kind is None or (r["kind"] == "group") == (kind == "group"))
                    and k != exclude_key]
        # Keys grow with creation; newest first unless asked otherwise, as a
        # tracker's default listing would.
        return sorted(rows, key=lambda r: issue_number(r["key"]), reverse=not oldest_first)

    # -- writes ---------------------------------------------------------

    def set_status(self, key, status_key):
        self.validate_status(status_key)
        with self._locked():
            current, path = self._locate(key)
            if current != status_key:
                os.makedirs(os.path.join(self.root, status_key), exist_ok=True)
                os.rename(path, os.path.join(self.root, status_key, key + ".md"))

    def set_labels(self, key, labels):
        def change(record):
            record["labels"] = list(labels)
        self._update(key, change)

    def add_comment(self, key, body):
        def change(record):
            record["comments"].append({"author": "dma", "created": self._now(), "body": body})
        self._update(key, change)

    def _next_number(self):
        """One past the highest number ever issued: `.seq` remembers it, so a
        deleted issue's key is not handed out again; issues a human created by
        hand count too."""
        seq = os.path.join(self.root, ".seq")
        last = 0
        if os.path.exists(seq):
            with open(seq) as f:
                text = f.read().strip()
            last = int(text) if text.isdigit() else 0
        for _, key, _ in self._all():
            if key.startswith(self.prefix + "-"):
                last = max(last, issue_number(key))
        with open(seq, "w") as f:
            f.write(f"{last + 1}\n")
        return last + 1

    def create(self, kind, summary, description=None, labels=None, parent=None, state_key=None):
        state_key = state_key or "to_do"
        self.validate_status(state_key)
        with self._locked():
            if parent:
                # As in Jira, only a group takes children: a task under a task
                # would read as having no epic and be built off dev.
                _, parent_path = self._locate(parent)
                if self._load(parent_path)["kind"] != "group":
                    raise TrackerError(f"parent {parent} is a task, not a group — only a group takes children")
            key = f"{self.prefix}-{self._next_number()}"
            os.makedirs(os.path.join(self.root, state_key), exist_ok=True)
            record = {"title": summary, "kind": "group" if kind == "group" else "task",
                      "parent": parent, "labels": list(labels or []), "blocks": [],
                      "created": self._now(), "description": description or "", "comments": []}
            self._write(os.path.join(self.root, state_key, key + ".md"), self._render(record))
        return key

    def add_blocks(self, key, blocked_keys):
        """`key` blocks each of `blocked_keys`; stored on the blocker, found from
        the other side by `read`."""
        with self._locked():
            for blocked in blocked_keys:
                self._locate(blocked)
            _, path = self._locate(key)
            record = self._load(path)
            record["blocks"] += [b for b in blocked_keys if b not in record["blocks"]]
            self._write(path, self._render(record))

    def claim(self, key):
        """The move into in_progress, under the lock: the second runner finds the
        issue already there and is refused."""
        with self._locked():
            try:
                current, path = self._locate(key)
            except TrackerError as e:
                return False, str(e)
            if current == "in_progress":
                return False, f"already {self.statuses['in_progress']}"
            os.rename(path, os.path.join(self.root, "in_progress", key + ".md"))
        return True, ""


# ------------------------------------------------------------------- factory

BACKENDS = {"jira": JiraTracker, "linear": LinearTracker, "local": LocalTracker}


def open_tracker(config):
    provider = (config.get("tasks") or {}).get("provider")
    backend = BACKENDS.get(provider)
    if not backend:
        raise Unsupported(f"NO_BACKEND provider '{provider}' has no backend — expected one of {', '.join(BACKENDS)}")
    return backend(config)

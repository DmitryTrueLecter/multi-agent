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


# ------------------------------------------------------------------- factory

BACKENDS = {"jira": JiraTracker, "linear": LinearTracker}


def open_tracker(config):
    provider = (config.get("tasks") or {}).get("provider")
    backend = BACKENDS.get(provider)
    if not backend:
        raise Unsupported(f"NO_BACKEND provider '{provider}' has no backend — expected one of {', '.join(BACKENDS)}")
    return backend(config)

"""Stages: a tracker status is a stage, a stage runs 1..N roles.

`config.yml → stages` declares them; a project without the key runs the
legacy pipeline (dev → qa → reviewer, one agent per status) unchanged. With it,
the review stage is two read-only roles run in parallel on one SHA, reporting
through `dma review report`, decided by `dma review resolve`.

    stages:
      review:
        roles: [spec_tests, code]   # each role has an agent charter
        max_rounds: 2               # bounces to dev before team-lead takes over

Only `review` is configurable in this version; dev stays one role.
"""

REVIEW_DEFAULTS = {"roles": ["spec_tests", "code"], "max_rounds": 2}
REVIEW_LABEL = "agent:review"
REVIEW_STATUS_KEY = "code_review"


def enabled(config):
    return isinstance(config.get("stages"), dict) and "review" in config["stages"]


def review(config):
    """The review stage with defaults filled in, or None on the legacy pipeline."""
    if not enabled(config):
        return None
    declared = config["stages"].get("review") or {}
    stage = dict(REVIEW_DEFAULTS)
    stage.update({k: v for k, v in declared.items() if v is not None})
    stage["roles"] = list(stage["roles"])
    return stage

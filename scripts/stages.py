"""Stages: a tracker status is a stage, a stage runs 1..N roles.

The review stage is the plugin's pipeline: two read-only roles run in parallel
on one SHA, report through `dma review report`, and `dma review resolve`
applies the rule. `config.yml → stages.review` only overrides the defaults —
the role list, the number of bounces before team-lead takes over:

    stages:
      review:
        roles: [spec_tests, code]
        max_rounds: 2

Only `review` is configurable in this version; dev stays one role.
"""

REVIEW_DEFAULTS = {"roles": ["spec_tests", "code"], "max_rounds": 2}
REVIEW_LABEL = "agent:review"
REVIEW_STATUS_KEY = "code_review"


def review(config):
    """The review stage: the defaults with the project's overrides applied."""
    declared = ((config or {}).get("stages") or {}).get("review") or {}
    stage = dict(REVIEW_DEFAULTS)
    stage.update({k: v for k, v in declared.items() if v is not None})
    stage["roles"] = list(stage["roles"])
    return stage

"""Allowed resume checkpoints for cooperative Project Agent execution.

The list is intentionally explicit: no arbitrary project metadata can turn into
an execution stage. A stale checkpoint outside this set requires a fresh build.
"""

RESUMABLE_CHECKPOINTS = frozenset({
    "charter_preparation",
    "domain_generation",
    "contract_acceptance",
    "planner",
    "optimizer",
    "coder",
    "builder",
    "reviewer",
    "fixer",
    "reporter",
})

CODE_AGENT_CHECKPOINTS = frozenset({
    "planner", "coder", "builder", "optimizer", "reviewer", "fixer", "reporter",
})

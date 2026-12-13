"""Isolated worktree plan and a generic runner registry."""
from __future__ import annotations

import json
from pathlib import Path

from swarm_factory.pilot_adapters import normalize_effort


def load_registry(path) -> list[dict]:
    """Load runners. The optional ``effort`` field is normalized; absent = "default"."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    runners = data.get("runners")
    if not isinstance(runners, list) or not runners:
        raise ValueError("registry needs a non-empty runners list")
    return [dict(row, effort=normalize_effort(row.get("effort"))) for row in runners]


def worktree_branch(item_id: str) -> str:
    return f"swarm/{item_id}"


def loop_plan(item_ids, registry) -> list[dict]:
    return [
        {"item": item_id, "branch": worktree_branch(item_id), "runners": [row["id"] for row in registry]}
        for item_id in item_ids
    ]

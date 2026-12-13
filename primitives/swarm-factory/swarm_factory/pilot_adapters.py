"""Runner identity helpers shared by the registry and the routing scorecard."""
from __future__ import annotations

import re


def normalize_effort(effort=None) -> str:
    """Normalize a declared effort level; keep custom provider levels; None = "default"."""
    if effort is None:
        return "default"
    if not isinstance(effort, str):
        raise ValueError("invalid_runner_effort")
    return re.sub(r"[\s_]+", "-", effort.strip().lower()) or "default"

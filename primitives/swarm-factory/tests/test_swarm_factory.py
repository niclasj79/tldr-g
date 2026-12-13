"""Standalone checks for the starter kit. No product imports."""
import json
from pathlib import Path

import pytest

from swarm_factory.authority import Authority, AuthorityError
from swarm_factory.dashboard import replay_html, write_tutorial_replay
from swarm_factory.gate import check
from swarm_factory.runner import load_registry, loop_plan
from swarm_factory.work_items import load, problems, ready


def _write_item(root: Path, item_id: str, scopes: str, blocked: str = "[]", status: str = "open") -> None:
    items = root / "items"
    items.mkdir(parents=True, exist_ok=True)
    (items / f"{item_id}.md").write_text(
        "---\n"
        f"id: {item_id}\n"
        f"title: {item_id}\n"
        f"status: {status}\n"
        f"blocked_by: {blocked}\n"
        f"scopes: [{scopes}]\n"
        "holdout_tests: [tests/hold_me.py]\n"
        "---\n\nBody.\n",
        encoding="utf-8",
    )


def test_validation_overlap_and_tutorial_ready(tmp_path):
    root = Path(__file__).resolve().parents[1] / "examples" / "hello-swarm"
    batch = load(root)
    assert problems(batch) == []
    assert ready(batch) == ["TASK-01", "TASK-02"]
    bad = tmp_path / "overlap"
    _write_item(bad, "A", "tools/shared.py")
    _write_item(bad, "B", "tools/shared.py")
    assert any("overlaps" in line for line in problems(load(bad)))
    sequenced = tmp_path / "sequenced"
    _write_item(sequenced, "A", "tools/shared.py")
    _write_item(sequenced, "B", "tools/shared.py", blocked="[A]")
    assert problems(load(sequenced)) == []
    hold = tmp_path / "hold"
    _write_item(hold, "C", "tests/hold_me.py")
    assert any("holdout" in line for line in problems(load(hold)))


def test_cross_family_review_blocks_self_and_accepts_cycle_two(tmp_path):
    auth = Authority(tmp_path / "queue.json")
    auth.claim("TASK-01", "builder", "alpha")
    auth.complete("TASK-01", "builder", "sha-1")
    key = auth.request_review("TASK-01", "sha-1")
    with pytest.raises(AuthorityError, match="self_family"):
        auth.finish_review(key, "same", "alpha", "accept", [])
    with pytest.raises(AuthorityError, match="important_required"):
        auth.finish_review(key, "other", "beta", "changes_requested", [{"severity": "Nit", "text": "typo"}])
    first = auth.finish_review(
        key, "other", "beta", "changes_requested", [{"severity": "Important", "text": "holdout edited"}],
    )
    assert first["cycle"] == 1
    assert auth.doc["claims"]["TASK-01"]["status"] == "rework"
    auth.complete("TASK-01", "builder", "sha-2")
    key2 = auth.request_review("TASK-01", "sha-2")
    second = auth.finish_review(key2, "other", "beta", "accept", [])
    assert second["cycle"] == 2 and second["verdict"] == "accept"


def test_gate_refuses_holdout_and_scope_escape():
    assert check(["tools/hello.py"], ["tools/hello.py"], ["tests/test_hello.py"])["verdict"] == "GO"
    hold = check(["tests/test_hello.py"], ["tools/hello.py"], ["tests/test_hello.py"])
    assert hold["verdict"] == "NO_GO" and any("holdout" in reason for reason in hold["reasons"])
    escaped = check(["tools/other.py"], ["tools/hello.py"], ["tests/test_hello.py"])
    assert escaped["verdict"] == "NO_GO" and any("out of scope" in reason for reason in escaped["reasons"])


def test_replay_html_has_step_controls(tmp_path):
    target = tmp_path / "replay.html"
    write_tutorial_replay(target)
    html = target.read_text(encoding="utf-8")
    assert html.lower().startswith("<!doctype html>")
    for token in ("Play", "Pause", "Step", "speed", "scrubber", "dark"):
        assert token in html
    assert "cycle 1 changes requested" in html
    assert "cycle 2 fix" in html
    registry = load_registry(Path(__file__).resolve().parents[1] / "runners.example.json")
    plan = loop_plan(["TASK-01"], registry)
    assert plan[0]["branch"] == "swarm/TASK-01"
    assert "claude-code" in plan[0]["runners"]
    json.dumps(plan)

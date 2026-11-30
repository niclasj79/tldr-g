"""Tests for the markdown-native work-items primitive.

Each test names the failure mode it prevents: prose dependencies no tool can
parse, blockers whose close is missed, discovered follow-ups hijacking a batch,
and corrupted stores silently reading as empty queues.

Run from the repo root with ``pytest primitives/``.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PRIMITIVES = Path(__file__).resolve().parents[1]
WORK_ITEMS_PATH = PRIMITIVES / "agent-harness" / "tools" / "work_items.py"


def _load_work_items():
    spec = importlib.util.spec_from_file_location("primitive_work_items", WORK_ITEMS_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["primitive_work_items"] = mod
    spec.loader.exec_module(mod)
    return mod


wi = _load_work_items()


def _item(batch: Path, item_id: str, **fields) -> Path:
    items = batch / "items"
    items.mkdir(parents=True, exist_ok=True)
    lines = [
        "---",
        f"id: {item_id}",
        f"title: {fields.pop('title', 'Title of ' + item_id)}",
        f"status: {fields.pop('status', 'open')}",
    ]
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"{key}: [{', '.join(value)}]")
        else:
            lines.append(f"{key}: {value}")
    lines += ["---", "", "## Goal", "", f"Complete {item_id}.", ""]
    path = items / f"{item_id}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


@pytest.fixture()
def batch(tmp_path: Path) -> Path:
    b = tmp_path / "batch"
    _item(b, "WI-01", priority=1)
    _item(b, "WI-02", priority=1, blocked_by=["WI-01"])
    _item(b, "WI-03", priority=2, blocked_by=["WI-02"])
    _item(b, "WI-04", priority=0, blocked_by=["WI-01", "WI-03"])
    return b


def test_ready_is_computed_from_blocking_edges(batch: Path):
    assert [i.id for i in wi.ready(wi.load(batch))] == ["WI-01"]
    blocked = {i.id: deps for i, deps in wi.blocked(wi.load(batch))}
    assert blocked == {
        "WI-02": ["WI-01"],
        "WI-03": ["WI-02"],
        "WI-04": ["WI-01", "WI-03"],
    }


def test_closing_a_blocker_unblocks_dependents_automatically(batch: Path):
    wi.claim(batch, "WI-01", by="agent-1")
    assert wi.ready(wi.load(batch)) == []
    wi.close(batch, "WI-01", note="verified parser", sha="abc123")
    assert [i.id for i in wi.ready(wi.load(batch))] == ["WI-02"]
    # WI-04 waits on BOTH blockers; closing only one must not unblock it.
    assert "WI-04" not in {i.id for i in wi.ready(wi.load(batch))}
    for item_id in ("WI-02", "WI-03"):
        wi.claim(batch, item_id, by="agent-1")
        wi.close(batch, item_id, note="done")
    assert [i.id for i in wi.ready(wi.load(batch))] == ["WI-04"]


def test_ready_orders_by_priority_then_id(tmp_path: Path):
    b = tmp_path / "b"
    _item(b, "A-2", priority=1)
    _item(b, "A-1", priority=1)
    _item(b, "A-3", priority=0)
    assert [i.id for i in wi.ready(wi.load(b))] == ["A-3", "A-1", "A-2"]


def test_claim_refuses_blocked_or_already_taken_items(batch: Path):
    with pytest.raises(wi.WorkItemError, match="not ready: waiting on WI-01"):
        wi.claim(batch, "WI-02", by="agent-1")
    wi.claim(batch, "WI-01", by="agent-1")
    with pytest.raises(wi.WorkItemError, match="in_progress, not open"):
        wi.claim(batch, "WI-01", by="agent-2")


def test_close_refuses_silent_close_and_open_blockers(batch: Path):
    with pytest.raises(wi.WorkItemError, match="silent-close"):
        wi.close(batch, "WI-01", note="   ")
    with pytest.raises(wi.WorkItemError, match="open blockers: WI-01"):
        wi.close(batch, "WI-02", note="tried to skip ahead")


def test_release_returns_item_to_ready_and_logs_reason(batch: Path):
    wi.claim(batch, "WI-01", by="agent-1")
    wi.release(batch, "WI-01", reason="rate limit reached before commit")
    item = wi.load(batch).items["WI-01"]
    assert item.status == "open" and item.fields.get("claimed_by") is None
    assert "released: rate limit reached before commit" in item.body
    assert [i.id for i in wi.ready(wi.load(batch))] == ["WI-01"]


def test_wake_date_defers_item_until_due(tmp_path: Path):
    b = tmp_path / "b"
    _item(b, "W-1", wake="2026-12-01")
    assert wi.ready(wi.load(b), today=dt.date(2026, 11, 30)) == []
    assert [i.id for i in wi.ready(wi.load(b), today=dt.date(2026, 12, 1))] == ["W-1"]


def test_discovered_items_stay_out_of_default_ready_until_triaged(batch: Path):
    wi.claim(batch, "WI-01", by="agent-1")
    filed = wi.file_item(batch, title="Adjacent regression", goal="Add pin", discovered_from="WI-01")
    assert filed.id == "WI-D01"
    assert wi.file_item(batch, title="Second finding", goal="Check edge", discovered_from="WI-01").id == "WI-D02"
    wi.close(batch, "WI-01", note="done")
    default_ready = {i.id for i in wi.ready(wi.load(batch))}
    assert "WI-D01" not in default_ready and "WI-02" in default_ready
    assert "WI-D01" in {i.id for i in wi.ready(wi.load(batch), include_discovered=True)}
    assert "Discovered, awaiting triage (2)" in wi.prime(batch)


def test_events_log_is_append_only_and_typed(batch: Path):
    wi.claim(batch, "WI-01", by="agent-1")
    wi.note(batch, "WI-01", text="halfway through verification")
    wi.close(batch, "WI-01", note="done")
    rows = [json.loads(line) for line in (batch / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in rows] == ["claim", "note", "close"]
    assert all(r["event"] in wi.EVENT_KINDS for r in rows)


@pytest.mark.parametrize(
    "fields, match",
    [
        ({"blocked_by": ["NOPE-1"]}, "not in this batch"),
        ({"surprise": "x"}, "unknown key 'surprise'"),
        ({"status": "doing"}, "is not one of"),
        ({"blocked_by": "WI-01"}, r"must be written \[a, b\]"),
        ({"wake": "next week"}, "not an ISO date"),
    ],
)
def test_unreadable_store_raises_never_reads_empty(tmp_path: Path, fields: dict, match: str):
    b = tmp_path / "b"
    _item(b, "WI-01")
    _item(b, "WI-09", **fields)
    with pytest.raises(wi.WorkItemError, match=match):
        wi.ready(wi.load(b))


def test_cycles_id_mismatch_and_empty_batch_raise(tmp_path: Path):
    b = tmp_path / "b"
    _item(b, "C-1", blocked_by=["C-2"])
    _item(b, "C-2", blocked_by=["C-1"])
    with pytest.raises(wi.WorkItemError, match="cycle in blocked_by"):
        wi.ready(wi.load(b))

    mismatch = tmp_path / "mismatch"
    path = _item(mismatch, "M-1")
    path.rename(path.with_name("M-2.md"))
    with pytest.raises(wi.WorkItemError, match="does not match the file name"):
        wi.load(mismatch)

    (tmp_path / "empty" / "items").mkdir(parents=True)
    with pytest.raises(wi.WorkItemError, match="zero items"):
        wi.load(tmp_path / "empty")


def test_round_trip_preserves_body_and_quotes_special_characters(batch: Path):
    wi.claim(batch, "WI-01", by="agent-1")
    wi.close(batch, "WI-01", note='split: "#12", done, ok')
    item = wi.load(batch).items["WI-01"]
    assert item.fields["close_note"] == 'split: "#12", done, ok'
    assert "## Goal" in item.body and "Complete WI-01." in item.body


def test_prime_stays_under_char_cap_and_names_what_it_cut(tmp_path: Path):
    b = tmp_path / "b"
    for n in range(1, 41):
        _item(b, f"P-{n:02d}", title="A fairly long title for item number " + str(n) * 8)
    out = wi.prime(b, max_chars=900)
    assert len(out) <= 900
    assert "more: python work_items.py ready --batch <batch>" in out


def test_report_summarizes_optional_session_metrics(batch: Path):
    (batch / "metrics.jsonl").write_text(
        json.dumps(
            {
                "id": "WI-01",
                "attempt": 1,
                "closed": True,
                "commits": 2,
                "wall_s": 600,
                "num_turns": 24,
                "cost_usd": 1.25,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = wi.report(batch)
    assert "WI-01 attempt 1 · closed · commits 2 · 10.0 min · turns 24 · cost $1.25" in out
    assert "total: 1 sessions" in out


def test_cli_exit_codes_clean_and_broken(batch: Path):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    ok = subprocess.run(
        [sys.executable, str(WORK_ITEMS_PATH), "check", "--batch", str(batch)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert ok.returncode == 0
    assert "clean" in ok.stdout

    _item(batch, "WI-05", blocked_by=["MISSING-1"])
    bad = subprocess.run(
        [sys.executable, str(WORK_ITEMS_PATH), "check", "--batch", str(batch)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert bad.returncode == 1
    assert "MISSING-1" in bad.stdout

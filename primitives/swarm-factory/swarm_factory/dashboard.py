"""Offline control-room replay and per-run routing metrics. No network."""
from __future__ import annotations

import json
from pathlib import Path

TUTORIAL_TRACE = [
    {"id": "TASK-01", "column": "active", "note": "claimed"},
    {"id": "TASK-02", "column": "active", "note": "claimed in parallel"},
    {"id": "TASK-01", "column": "review", "note": "cycle 1 changes requested: Important holdout edit"},
    {"id": "TASK-01", "column": "active", "note": "cycle 2 fix"},
    {"id": "TASK-01", "column": "done", "note": "cycle 2 accept"},
    {"id": "TASK-02", "column": "done", "note": "accept"},
    {"id": "TASK-03", "column": "done", "note": "unblocked, then accept"},
]


def replay_html(trace) -> str:
    payload = json.dumps(trace)
    return """<!DOCTYPE html>
<html lang=\"en\">
<head>
<meta charset=\"utf-8\">
<title>Swarm replay</title>
<style>
body.dark { background:#141414; color:#f2f2f2; font:16px sans-serif; margin:1.5rem; }
.controls { display:flex; gap:.75rem; align-items:center; margin-bottom:1rem; }
.board { display:flex; gap:1rem; }
.col { flex:1; border:1px solid #555; min-height:10rem; padding:.5rem; }
.card { background:#243044; margin:.4rem 0; padding:.4rem; }
</style>
</head>
<body class=\"dark\">
<div class=\"controls\">
<button id=\"play\" type=\"button\">Play</button>
<button id=\"pause\" type=\"button\">Pause</button>
<button id=\"step\" type=\"button\">Step</button>
<label>speed <input id=\"speed\" type=\"range\" min=\"1\" max=\"5\" value=\"1\"></label>
<label>scrubber <input id=\"scrubber\" type=\"range\" min=\"0\" value=\"0\"></label>
</div>
<div class=\"board\">
<section class=\"col\" id=\"open\"><h2>Open</h2></section>
<section class=\"col\" id=\"active\"><h2>Active</h2></section>
<section class=\"col\" id=\"review\"><h2>Review</h2></section>
<section class=\"col\" id=\"done\"><h2>Done</h2></section>
</div>
<pre id=\"log\"></pre>
<script>
const TRACE = """ + payload + """;
const scrubber = document.getElementById("scrubber");
scrubber.max = String(Math.max(TRACE.length - 1, 0));
let cursor = 0;
let timer = null;
function render() {
  for (const name of ["open", "active", "review", "done"]) {
    const node = document.getElementById(name);
    node.innerHTML = "<h2>" + name + "</h2>";
  }
  const seen = {};
  TRACE.slice(0, cursor + 1).forEach((event) => { seen[event.id] = event; });
  Object.values(seen).forEach((event) => {
    const card = document.createElement("div");
    card.className = "card";
    card.textContent = event.id + " — " + event.note;
    document.getElementById(event.column).appendChild(card);
  });
  document.getElementById("log").textContent = TRACE[cursor] ? TRACE[cursor].note : "";
  scrubber.value = String(cursor);
}
function step() {
  cursor = Math.min(TRACE.length - 1, cursor + 1);
  render();
}
document.getElementById("step").addEventListener("click", step);
document.getElementById("play").addEventListener("click", () => {
  if (timer) return;
  timer = setInterval(step, 800 / Number(document.getElementById("speed").value));
});
document.getElementById("pause").addEventListener("click", () => {
  clearInterval(timer);
  timer = null;
});
scrubber.addEventListener("input", () => {
  cursor = Number(scrubber.value);
  render();
});
render();
</script>
</body>
</html>
"""


def write_tutorial_replay(path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(replay_html(TUTORIAL_TRACE), encoding="utf-8")


# --- Run metrics: per (archetype, runner, model, effort) rollups --------------
# The by_archetype_runner rows below are the input format of
# swarm_factory.pilot_model_routing (one run-metrics.json per run directory).

from swarm_factory.pilot_adapters import normalize_effort  # noqa: E402

RUN_METRICS_SCHEMA = "run-metrics/1"


def run_metrics(attempts, *, run_id: str = "run") -> dict:
    """Roll attempt records up per (archetype, runner, model, effort).

    Each attempt is a dict with ``archetype``, ``runner``, ``model``; optional
    ``effort``, ``accepted`` (bool), ``review_rounds`` (int, 0 = never
    reviewed), ``important``/``nit`` finding counts, ``tokens``, ``api_cost``
    plus ``currency``. Unknown tokens and costs stay None, never zero.
    """
    groups: dict = {}
    for attempt in attempts:
        labels = tuple(attempt.get(k) for k in ("archetype", "runner", "model"))
        if any(not isinstance(v, str) or not v.strip() for v in labels):
            raise ValueError("invalid_attempt_identity")
        key = (*labels, normalize_effort(attempt.get("effort")))
        row = groups.setdefault(key, {
            "archetype": key[0], "runner": key[1], "model": key[2], "effort": key[3],
            "attempted_items": 0, "accepted": 0, "reviewed": 0, "first_pass_accepts": 0,
            "total_review_rounds": 0, "important_findings": 0, "nit_findings": 0,
            "tokens": None, "api_cost": None, "currency": None,
        })
        accepted = bool(attempt.get("accepted"))
        rounds = int(attempt.get("review_rounds") or 0)
        row["attempted_items"] += 1
        row["accepted"] += int(accepted)
        if rounds:
            row["reviewed"] += 1
            row["total_review_rounds"] += rounds
            row["first_pass_accepts"] += int(accepted and rounds == 1)
        row["important_findings"] += int(attempt.get("important") or 0)
        row["nit_findings"] += int(attempt.get("nit") or 0)
        if attempt.get("tokens") is not None:
            row["tokens"] = (row["tokens"] or 0) + attempt["tokens"]
        if attempt.get("api_cost") is not None:
            currency = str(attempt.get("currency") or "").strip().upper()
            if not currency:
                raise ValueError("cost_without_currency")
            if row["currency"] not in (None, currency):
                raise ValueError("mixed_currency_in_rollup")
            row["currency"] = currency
            row["api_cost"] = (row["api_cost"] or 0) + attempt["api_cost"]
    rows = [groups[key] for key in sorted(groups)]
    for row in rows:
        row["items"] = row["attempted_items"]
    return {"schema_version": RUN_METRICS_SCHEMA, "run": run_id, "by_archetype_runner": rows}


def write_run_metrics(reports_dir, run_id: str, attempts) -> Path:
    """Write ``<reports_dir>/<run_id>/run-metrics.json`` for the routing scorecard."""
    target = Path(reports_dir) / run_id / "run-metrics.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = run_metrics(attempts, run_id=run_id)
    target.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target

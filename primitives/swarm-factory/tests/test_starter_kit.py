"""v1.1 checks: routing scorecard, effort, and Release Check interop. Stdlib + pytest."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from swarm_factory.dashboard import run_metrics, write_run_metrics
from swarm_factory.gate import (
    DEFAULT_RECEIPTS_DIR, RELEASE_CHECK_SCHEMA, classify_exit_code,
    discover_release_receipt, load_release_check_receipt,
)
from swarm_factory.pilot_model_routing import rollup
from swarm_factory.runner import load_registry

KIT = Path(__file__).resolve().parents[1]


def _run(*args):
    return subprocess.run([sys.executable, "-B", *args], cwd=KIT, capture_output=True, text=True)


def _attempts():
    return [
        {"archetype": "implementation", "runner": "claude-code", "model": "model-a", "effort": "High",
         "accepted": True, "review_rounds": 1, "tokens": 1200, "api_cost": 0.5, "currency": "usd"},
        {"archetype": "implementation", "runner": "claude-code", "model": "model-a", "effort": "high",
         "accepted": True, "review_rounds": 2, "important": 1},
        {"archetype": "implementation", "runner": "codex", "model": "model-b",
         "accepted": False, "review_rounds": 1, "important": 2, "nit": 1},
    ]


def test_model_routing_rollup_smoke(tmp_path):
    reports = tmp_path / "reports"
    write_run_metrics(reports, "run-1", _attempts())
    write_run_metrics(reports, "run-2", _attempts()[:1])
    write_run_metrics(reports, "tour-demo", _attempts())
    json_out, md_out = tmp_path / "out" / "routing.json", tmp_path / "out" / "routing.md"
    proc = _run("-m", "swarm_factory.pilot_model_routing", "rollup", "--reports-dir", str(reports),
                "--json-out", str(json_out), "--markdown-out", str(md_out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = json.loads(json_out.read_text(encoding="utf-8"))
    assert doc["schema_version"] == "pilot-model-routing/1"
    assert doc["sources"] == ["run-1", "run-2"]
    rows = {(r["runner"], r["effort"]): r for r in doc["by_archetype_runner"]}
    assert set(rows) == {("claude-code", "high"), ("codex", "default")}
    high = rows[("claude-code", "high")]
    assert high["items_attempted"] == 3 and high["items_accepted"] == 3
    assert high["first_pass_accepts"] == 2 and high["total_tokens"] == 2400
    assert high["total_api_cost_by_currency"] == {"USD": 1.0}
    assert rows[("codex", "default")]["total_tokens"] is None
    markdown = md_out.read_text(encoding="utf-8")
    assert markdown.startswith("# Model routing scorecard")
    assert "| implementation | claude-code | model-a | high | 3 |" in markdown
    assert rollup(reports) == doc


def test_run_metrics_fail_loud():
    with pytest.raises(ValueError, match="cost_without_currency"):
        run_metrics([{"archetype": "a", "runner": "r", "model": "m", "api_cost": 1.0}])
    with pytest.raises(ValueError, match="invalid_attempt_identity"):
        run_metrics([{"archetype": "a", "runner": "", "model": "m"}])


def test_example_batch_runners_document_effort():
    runners = {r["id"]: r for r in load_registry(KIT / "example_batch" / "pilot_runners.json")}
    assert runners["claude-code"]["effort"] == "high"
    assert runners["gemini-cli"]["effort"] == "default"
    assert all(r["family"] for r in runners.values())


@pytest.mark.parametrize("raw, verdict, code", [(0, "GO", 0), (2, "HOLD", 2), (3, "NO_GO", 3),
                                                (1, "ERROR", 1), (7, "NO_GO", 3)])
def test_external_gate_exit_contract(raw, verdict, code):
    assert classify_exit_code(raw)["verdict"] == verdict
    proc = _run("-m", "swarm_factory.gate", "--external-gate",
                sys.executable, "-c", f"raise SystemExit({raw})")
    assert proc.returncode == code, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["verdict"] == verdict


def test_release_check_receipts_interop(tmp_path):
    assert DEFAULT_RECEIPTS_DIR == "runs/receipts" and not Path(DEFAULT_RECEIPTS_DIR).is_absolute()
    receipts = tmp_path / "runs" / "receipts"
    receipts.mkdir(parents=True)
    report = {"schema": RELEASE_CHECK_SCHEMA, "verdict": "HOLD", "release_id": "r1",
              "summary": {"warnings": 2, "flag": True}}
    (receipts / "raw.json").write_text(json.dumps(report), encoding="utf-8")
    envelope = {"payload": dict(report, verdict="GO"), "signature": "sig",
                "public_key": "pub", "payload_hash": "hash"}
    (receipts / "signed.json").write_text(json.dumps(envelope), encoding="utf-8")
    raw = load_release_check_receipt(receipts / "raw.json")
    assert (raw["verdict"], raw["exit_code"], raw["signed"]) == ("HOLD", 2, False)
    assert raw["summary"] == {"warnings": 2}
    signed = load_release_check_receipt(receipts / "signed.json")
    assert signed["signed"] and signed["signature_verified"] is False and signed["exit_code"] == 0
    ledger = receipts / "release-checks.jsonl"
    ledger.write_text("\n".join([
        json.dumps({"batch": "b1", "receipt_path": "raw.json", "offline_verified": True}),
        "not json",
        json.dumps({"batch": "b1", "receipt_path": "signed.json", "offline_verified": False}),
    ]) + "\n", encoding="utf-8")
    assert discover_release_receipt("b1", receipts) == receipts / "raw.json"
    assert discover_release_receipt("missing", receipts) is None
    proc = _run("-m", "swarm_factory.gate", "--batch", "b1", "--receipts-dir", str(receipts))
    assert proc.returncode == 2 and json.loads(proc.stdout)["verdict"] == "HOLD"
    (receipts / "bad.json").write_text(json.dumps({"schema": "other/9", "verdict": "GO"}), encoding="utf-8")
    proc = _run("-m", "swarm_factory.gate", "--receipt", str(receipts / "bad.json"))
    assert proc.returncode == 1 and json.loads(proc.stdout)["verdict"] == "ERROR"

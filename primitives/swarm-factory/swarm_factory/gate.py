"""Pluggable pre-complete gate: scopes, holdouts, an optional command, and
external Release Check interop.

External gates follow one exit-code contract:

  0 -> GO     pass: advance to review or merge
  2 -> HOLD   hold_for_review: surface warnings to the reviewer
  3 -> NO_GO  route_to_builder: block before a reviewer is woken
  1 -> ERROR  fail_loud: invalid receipt, missing executable, or a crash

Any other exit code is treated as NO_GO. Receipts are ``release-check-report/1``
JSON, raw or wrapped in a signed envelope. This module never verifies a
signature; ``signature_verified`` is always False here.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

RELEASE_CHECK_SCHEMA = "release-check-report/1"
# Repo-relative home of receipts and the release-checks.jsonl ledger.
DEFAULT_RECEIPTS_DIR = "runs/receipts"

EXIT_GO, EXIT_ERROR, EXIT_HOLD, EXIT_NO_GO = 0, 1, 2, 3
VERDICT_TO_EXIT = {"GO": EXIT_GO, "HOLD": EXIT_HOLD, "NO_GO": EXIT_NO_GO, "ERROR": EXIT_ERROR}
VERDICT_TO_ACTION = {"GO": "pass", "HOLD": "hold_for_review",
                     "NO_GO": "route_to_builder", "ERROR": "fail_loud"}
_EXIT_TO_VERDICT = {code: verdict for verdict, code in VERDICT_TO_EXIT.items()}


def _in_scope(path: str, scope: str) -> bool:
    prefix = scope.split("*", 1)[0].rstrip("/")
    return path == prefix or path.startswith(prefix + "/")


def check(changed, scopes, holdouts, *, command=None) -> dict:
    reasons = []
    for path in changed:
        if scopes and not any(_in_scope(path, scope) for scope in scopes):
            reasons.append(f"out of scope: {path}")
        if any(_in_scope(path, hold) for hold in holdouts):
            reasons.append(f"holdout mutated: {path}")
    if command:
        proc = subprocess.run(command, capture_output=True, text=True)
        if proc.returncode != 0:
            reasons.append(f"command failed: {proc.returncode}")
    return {"verdict": "GO" if not reasons else "NO_GO", "reasons": reasons}


def classify_exit_code(returncode: int) -> dict:
    """Map an external gate's exit code to verdict, canonical exit code, action."""
    verdict = _EXIT_TO_VERDICT.get(returncode, "NO_GO")
    return {"verdict": verdict, "exit_code": VERDICT_TO_EXIT[verdict],
            "raw_exit_code": returncode, "action": VERDICT_TO_ACTION[verdict]}


def run_external_gate(argv) -> dict:
    """Run any external gate command and classify it by the exit contract."""
    argv = list(argv)
    if not argv:
        raise ValueError("external_gate_command_required")
    try:
        proc = subprocess.run(argv, capture_output=True, text=True)
    except OSError as exc:
        result = classify_exit_code(EXIT_ERROR)
        result.update(command=argv, detail=f"could not start: {exc.__class__.__name__}")
        return result
    result = classify_exit_code(proc.returncode)
    lines = [ln.strip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
    result.update(command=argv, detail=" | ".join(lines[:4])[:400])
    return result


def load_release_check_receipt(path) -> dict:
    """Load a raw ``release-check-report/1`` report or a signed envelope around one.

    Fails loud on a missing file, malformed JSON, a foreign schema, or an
    unknown verdict.
    """
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"release_check_receipt_not_found: {p.name}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"invalid_release_check_receipt_json: {p.name}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"invalid_release_check_receipt_root: {p.name}")
    signed = isinstance(raw.get("payload"), dict) and "signature" in raw
    if signed:
        if not all(str(raw.get(k) or "").strip() for k in ("signature", "public_key", "payload_hash")):
            raise ValueError(f"incomplete_signed_receipt_envelope: {p.name}")
        payload = raw["payload"]
    else:
        payload = raw
    schema = payload.get("schema", RELEASE_CHECK_SCHEMA)
    if schema != RELEASE_CHECK_SCHEMA:
        raise ValueError(f"unsupported_release_check_schema: {schema!r}")
    verdict = str(payload.get("verdict") or "").upper()
    if verdict not in ("GO", "HOLD", "NO_GO"):
        raise ValueError(f"invalid_release_check_verdict: {verdict!r}")
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    return {
        "schema": RELEASE_CHECK_SCHEMA,
        "source_kind": "release_check_receipt" if signed else "release_check_report",
        "receipt_path": str(p),
        "verdict": verdict,
        "exit_code": VERDICT_TO_EXIT[verdict],
        "action": VERDICT_TO_ACTION[verdict],
        "signed": signed,
        "signature_verified": False,
        "release_id": payload.get("release_id"),
        "payload_hash": raw.get("payload_hash") if signed else None,
        "summary": {str(k): v for k, v in summary.items()
                    if isinstance(v, int) and not isinstance(v, bool)},
    }


def discover_release_receipt(batch: str, receipts_dir=DEFAULT_RECEIPTS_DIR):
    """Latest offline-verified receipt for ``batch`` in release-checks.jsonl, or None.

    Rows resolve ``receipt_path`` relative to ``receipts_dir``. Blank, malformed
    or non-object lines are skipped.
    """
    root = Path(receipts_dir)
    ledger = root / "release-checks.jsonl"
    if not batch or not ledger.is_file():
        return None
    latest = None
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line) if line.strip() else None
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("batch") == batch and row.get("offline_verified") is True:
            latest = row
    raw_path = str((latest or {}).get("receipt_path") or "").replace(chr(92), "/")
    if not raw_path:
        return None
    candidate = root / raw_path
    return candidate if candidate.is_file() else None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Swarm Factory gate (0=GO, 2=HOLD, 3=NO_GO, 1=ERROR).")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--receipt", help="release-check-report/1 receipt or report JSON")
    group.add_argument("--batch", help="find the batch's latest receipt in the receipts ledger")
    group.add_argument("--external-gate", nargs=argparse.REMAINDER,
                       help="run this command (everything after the flag) as the gate")
    parser.add_argument("--receipts-dir", default=DEFAULT_RECEIPTS_DIR)
    args = parser.parse_args(argv)
    try:
        if args.external_gate is not None:
            result = run_external_gate(args.external_gate)
        else:
            path = args.receipt or discover_release_receipt(args.batch, args.receipts_dir)
            if path is None:
                raise ValueError("release_check_receipt_not_found")
            result = load_release_check_receipt(path)
    except ValueError as exc:
        result = classify_exit_code(EXIT_ERROR)
        result["detail"] = str(exc)
    print(json.dumps(result, indent=2, sort_keys=True))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

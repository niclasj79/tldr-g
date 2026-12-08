"""Release Check's signed receipts verify with TLDR-G's verifier.

Release Check (Apache-2.0, a separate repository) signs release verdicts in
the same ``attestation_version: 1`` envelope this engine uses, under
``payload_type: "release_verdict"``. The fixture is a conformance vector
signed by Release Check's own signer; this file pins that the engine's
verifier accepts it unchanged and rejects a one-field tamper. The mirror
test lives in Release Check (a TLDR-G ``render_trace`` vector verified there).

The engine's signing allowlist (``PAYLOAD_TYPES``) stays the engine's own
types: the engine never signs a release verdict, so the type is not added
there. Verification does not depend on the payload type.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("cryptography")

from tp_vrg.attestation import PAYLOAD_TYPES, verify_envelope  # noqa: E402

VECTOR = Path(__file__).parent / "fixtures" / "release_check" / "release_verdict.receipt.json"


def _load() -> dict:
    return json.loads(VECTOR.read_text(encoding="utf-8"))


def test_release_check_vector_verifies_with_the_engine_verifier() -> None:
    env = _load()
    assert env["payload_type"] == "release_verdict"
    assert "release_verdict" not in PAYLOAD_TYPES
    res = verify_envelope(env)
    assert res["valid"] is True, res
    assert res["payload_type"] == "release_verdict"
    assert res["key_id"] == env["key_id"]


def test_release_check_vector_tamper_is_rejected() -> None:
    env = copy.deepcopy(_load())
    assert env["payload"]["verdict"] == "NO_GO"
    env["payload"]["verdict"] = "GO"
    res = verify_envelope(env)
    assert res["valid"] is False
    assert "payload hash mismatch" in res["reason"]

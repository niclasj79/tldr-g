"""ProvenanceBackend — user-facing audit trail (F16).

Stores a narrow, read-friendly record of:
  - sources          — what was ingested (source_id, label, content hash, size)
  - source_segments  — the individual text segments from each source
  - answers          — every rendered query response (query text, timestamp,
                       and the model's generated response text when one exists)
  - answer_citations — which segments contributed to each answer
  - answer_claims / answer_claim_evidence
                     — the Response Graph sidecar: each answer decomposed into
                       claims, each claim carrying a grounding verdict and the
                       candidate evidence set that verdict was scoped to

The schema is deliberately disjoint from graph.db's internal schema. A user
or customer running `sqlite3 provenance.db ".schema"` sees only these tables
(plus provenance_meta for versioning). No LOD columns, no backbone, no
embeddings, no stitching edges, no FTS indices.

The Response Graph is a SIDECAR and stays one: claims and verdicts are keyed
by answer_id and never enter the knowledge graph. Merge-back is triple-gated
(maturation mechanism + a model-derived provenance class + GDPR lineage), and
none of those exist — see docs/design/arch-last-mile-provenance-2026-07-05.md
A7. Verdicts do, however, die with the evidence they name: both deletion
cascades drop the verdicts scoped to any segment they remove.

The `segment_id` column in `source_segments` uses the same ID as the
corresponding `passage_id` in graph.db — they are deterministic content
hashes, so the IDs match by construction and no mapping table is needed.

That id addresses the text stored HERE, in `source_segments`, which for the
seq=0 whole-document row is the VERBATIM source (`sources.content_hash`
covers the same bytes). graph.db's `SourcePassage.raw_text` under the same id
is the coref/defined-term-RESOLVED rendering the engine embedded and
extracted from — a derived view of those bytes, not the identity-bearing
content, and disclosed as such per-citation by the attestation layer.
`upsert_segment` enforces the promise: a content-addressed id whose text does
not reproduce it is refused (INV-2 fail-loud). Before that guard existed the
seq=0 id was minted from the resolved rendering while the row stored the
verbatim source, so the two silently addressed different strings
(C-5 finding F-06).

`answer_citations.segment_id` deliberately has NO foreign key constraint
(see plan decision D9). Pre-F16 citations or re-ingestion edge cases may
leave orphaned references; explain queries LEFT JOIN and surface them as
`source_label=None` for graceful degradation.

The `answers` table has a nullable `user_id` column provisioned for a
future multi-user account backend. Current single-user installs leave it
NULL.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import sqlite3
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_DELETION_REASON",
    "DELETION_REASONS",
    "DELETION_REASON_GUIDANCE",
    "ERASURE_SCOPE",
    "ProvenanceBackend",
    "ReadOnlyProvenanceError",
    "actor_write_summary",
    "content_address_id",
    "deletion_origin",
    "ensure_write_actor_schema",
    "record_write_actor",
    "removal_marks_view",
    "validate_deletion_reason",
]

#: How many hex characters of the sha256 digest a content-addressed id carries.
CONTENT_ADDRESS_HEX_LEN = 16

#: An id that CLAIMS to be a content address: a known prefix plus exactly the
#: digest slice. Synthetic handles ("seg-0", "p_a1") do not match and are left
#: alone — only ids making the claim are held to it.
_CONTENT_ADDRESS_RE = re.compile(
    rf"^(p_|ps_)([0-9a-f]{{{CONTENT_ADDRESS_HEX_LEN}}})$"
)


def content_address_id(text: str, prefix: str) -> str:
    """Mint the content-addressed id for `text`.

    The single place ids are minted, so an id and the text it addresses cannot
    be specified independently and then drift apart (C-5 finding F-06, where
    the id was hashed from the resolved rendering and the row stored the
    verbatim source).
    """
    digest = hashlib.sha256(text.encode()).hexdigest()[:CONTENT_ADDRESS_HEX_LEN]
    return f"{prefix}{digest}"


_SCHEMA_VERSION = "1"

# ---------------------------------------------------------------- deletion
#
# [LASTMILE-DELETION-REASON-CODE-AND-CLAIM-MARKING]: every delete states WHY
# the unit left the store. Defined once, here, because this module is the one
# both stores and every door can import (it ships in the public engine-free
# package, so it stays stdlib-only).

#: Why a unit left the store, a closed set. ``lifecycle``: routine maintenance
#: (a cleanup, a relocation, a re-import). ``superseded``: replaced by a newer
#: edition. ``retracted``: withdrawn as wrong. ``erasure``: removed on a
#: rights request (GDPR Art. 17).
DELETION_REASONS: tuple[str, ...] = ("lifecycle", "superseded", "retracted", "erasure")

#: The reason an external door applies when the caller names none. The door
#: says so in its response (``reason_source: "default"``), so a defaulted
#: reason is never read as a stated one. Storage methods have no default.
DEFAULT_DELETION_REASON = "lifecycle"

#: Whether the caller named the reason or a door applied the default.
DELETION_REASON_SOURCES: tuple[str, ...] = ("stated", "default")

#: Where a delete came in, and whether it was a delete or the delete half of a
#: move (a move's delete always states ``lifecycle``).
DELETION_SURFACES: tuple[str, ...] = ("http", "mcp", "library")
DELETION_OPERATIONS: tuple[str, ...] = ("delete", "move")

#: How the actor recorded on a deletion event was established. ``token``: the
#: id of the bearer token the HTTP request presented. ``auth_off``: an HTTP
#: request on a server with auth off, so no principal exists. ``mcp_stdio``:
#: the in-process MCP tool, which carries no credential. ``library_call``: a
#: direct call into the storage layer (a script, a test, the CLI). Every
#: basis but ``token`` records the actor as ``unattributed``, never blank.
DELETION_ACTOR_BASES: tuple[str, ...] = ("token", "auth_off", "mcp_stdio", "library_call")

#: What each reason tells someone reading an answer whose evidence it removed.
#: Said in the mark itself, so the reason is never left to be guessed. None of
#: them says "unverifiable": the answer was given while its evidence existed.
DELETION_REASON_GUIDANCE: dict[str, str] = {
    "lifecycle": (
        "the cited evidence was removed in routine maintenance after this answer "
        "was given; the answer was produced while it was present"
    ),
    "superseded": (
        "the cited evidence was replaced by a newer edition after this answer was "
        "given; ask again to answer from the current edition"
    ),
    "retracted": (
        "the cited evidence was withdrawn as wrong after this answer was given; "
        "treat the claims that rested on it as unreliable"
    ),
    "erasure": (
        "the cited evidence was erased on request after this answer was given; "
        "this version keeps the answer and its text (claim redaction is not "
        "available yet), and neither claim text that rested on the erased "
        "source nor the erased segments' ids are repeated here"
    ),
}

#: What a delete with reason ``erasure`` did and did not do, returned with its
#: report so an erasure never claims more than the cascade performs.
ERASURE_SCOPE: dict[str, list[str]] = {
    "removed": [
        "the unit's passages, the nodes and edges derived only from them, their "
        "embeddings and search-index rows",
        "the provenance store's segments for those passages (and the source row "
        "and resolution overlay once nothing else of the source remains), and "
        "the citations and verification runs that named a removed segment",
        "the deleted document's label, path and asset on a passage it shared "
        "with a document that remains: the passage names its remaining owner "
        "and sits in that owner's asset, or names none and sits in none when "
        "no record of that owner agrees, so the deleted document's asset row "
        "goes with its last passage",
        "the coreference mentions recorded in the removed text",
        "the ingest-progress ledger row that recorded the document's path, "
        "once no passage of its source remains",
    ],
    "kept": [
        "stored answers that cited the unit, with their question and answer "
        "text: this version keeps them, and claim redaction is not available yet",
        "a removal mark on each such answer: its reason, time, claim index, "
        "verdict and how many segments were removed, never the segment ids "
        "(a segment id is a content address of the text) or the claim text",
        "the text of a passage another remaining document also contains",
        "the deletion event, which records the reason and a sha256 of the unit "
        "id, never the id, label, path or text (an HTTP delete's activity "
        "snapshot, and with auth on its write-actor record, name the unit by "
        "the same sha256)",
        "with the opt-in RCG shadow mode on (off by default), the outbox rows "
        "that mirror the delete, which name the unit id",
    ],
    "not_done": [
        "no successor generation and no erasure certificate is produced",
        "a sealed generation, a backup or an export made before this delete is "
        "not touched",
        "log files outside the stores are not touched (a request log may hold "
        "the request line, which names the unit id; the engine's own log names "
        "an erased unit by the event's sha256)",
    ],
}


#: Said once at the head of every rendered set of removal marks.
REMOVAL_MARKS_NOTE = (
    "Evidence this answer cited, or was verified against, was removed from the "
    "store after the answer was given. Each mark counts the removed segments, "
    "names them unless they were erased, and says why they were removed. A "
    "verification run that rested on removed evidence was dropped with it; "
    "verifying again checks the answer against what remains."
)


def removal_marks_view(
    marks: Sequence[Mapping[str, Any]],
    *,
    include_claim_text: bool,
) -> dict[str, Any] | None:
    """Render stored removal marks for a trace or an explain response.

    ``None`` when there are no marks, so a caller adds the key only when a
    delete actually removed something this answer rested on (the trace of an
    untouched answer stays byte-identical). ``include_claim_text`` False gives
    the lean form (the per-answer receipt carries no claim text at all);
    either way a mark written under ``erasure`` has no claim text and no
    segment ids to give, only their count.
    Integers and strings only: no floats reach a signed payload.
    """
    marks = list(marks or ())
    if not marks:
        return None
    out: list[dict[str, Any]] = []
    reasons: list[str] = []
    for mark in marks:
        reason = str(mark["reason"])
        if reason not in reasons:
            reasons.append(reason)
        item: dict[str, Any] = {
            "grain": str(mark["grain"]),
            "reason": reason,
            "removed_at": str(mark["removed_at"]),
            "removed_segment_count": int(mark["segment_count"]),
        }
        # Never under erasure: a real segment id is a content address of the
        # erased text (``content_address_id``), so naming it would let anyone
        # holding a copy of the text confirm it was in the store.
        if mark["segment_ids"]:
            item["removed_segment_ids"] = list(mark["segment_ids"])
        if mark.get("claim_index") is not None:
            item["claim_index"] = int(mark["claim_index"])
        if mark.get("verdict") is not None:
            item["verdict_at_removal"] = str(mark["verdict"])
        if include_claim_text and mark.get("claim_text") is not None:
            item["claim_text"] = str(mark["claim_text"])
        out.append(item)
    return {
        "note": REMOVAL_MARKS_NOTE,
        "reasons": {reason: DELETION_REASON_GUIDANCE[reason] for reason in reasons},
        "marks": out,
    }


def validate_deletion_reason(reason: object) -> str:
    """Return ``reason`` if it is one of :data:`DELETION_REASONS`, else raise.

    Called before anything is deleted, so a bad reason never reaches a store.
    """
    if not isinstance(reason, str) or reason not in DELETION_REASONS:
        raise ValueError(
            f"unknown deletion reason {reason!r}: expected one of "
            f"{', '.join(DELETION_REASONS)}"
        )
    return reason


def deletion_origin(
    *,
    reason: object,
    reason_source: str,
    surface: str,
    operation: str,
    actor: str | None,
    actor_basis: str | None,
) -> dict[str, str]:
    """Validate everything a deletion event records about how the delete came in.

    Raises ``ValueError`` on any value outside its closed set, BEFORE anything
    is deleted. ``actor`` is recorded only with basis ``token``; every other
    basis records ``unattributed`` with the basis named (INV-2b: never blank,
    never a guess). With no basis given, a library or MCP call states its own;
    an HTTP door must say which of ``token`` / ``auth_off`` applies.
    """
    validate_deletion_reason(reason)
    if reason_source not in DELETION_REASON_SOURCES:
        raise ValueError(f"unknown reason_source {reason_source!r}")
    if surface not in DELETION_SURFACES:
        raise ValueError(f"unknown deletion surface {surface!r}")
    if operation not in DELETION_OPERATIONS:
        raise ValueError(f"unknown deletion operation {operation!r}")
    if operation == "move" and reason != "lifecycle":
        raise ValueError("the delete half of a move states reason 'lifecycle'")
    if actor_basis is None:
        actor_basis = {"library": "library_call", "mcp": "mcp_stdio"}.get(surface)
        if actor_basis is None:
            raise ValueError("an HTTP delete must state its actor basis")
    if actor_basis not in DELETION_ACTOR_BASES:
        raise ValueError(f"unknown actor basis {actor_basis!r}")
    if actor_basis == "token":
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor basis 'token' needs the token id as actor")
        recorded_actor = actor.strip()
    else:
        if actor:
            raise ValueError(f"actor basis {actor_basis!r} records no actor")
        recorded_actor = "unattributed"
    return {
        "reason": str(reason),
        "reason_source": reason_source,
        "surface": surface,
        "operation": operation,
        "actor": recorded_actor,
        "actor_basis": actor_basis,
    }

#: How many actor rows the bounded report renders. The audit trail is
#: append-only and unbounded; the REPORT is a render over it, not a dump
#: (render-don't-store). Totals are always exact; only the per-actor list is cut.
WRITE_ACTOR_REPORT_LIMIT = 20

#: Process-local count of actor rows we FAILED to write. Surfaced in the report
#: so "no rows" and "rows we could not record" never read the same (INV-2b):
#: an audit surface that silently loses events is worse than one that says so.
_WRITE_ACTOR_RECORD_FAILURES = 0


def ensure_write_actor_schema(conn: sqlite3.Connection) -> None:
    """Create the append-only actor-event table. Additive and idempotent.

    THE ACTOR-SCOPED WRITE FLOOR, first shipped increment. Every mutating HTTP
    request on an auth-enabled install lands one row here naming the principal
    that made it — the token id, or the configured ``did:web`` identity.

    WHY A REQUEST-GRAIN EVENT TABLE AND NOT A COLUMN ON ``nodes``/``edges``:
    ``storage_sqlite`` deliberately withheld the recipe column from those two
    tables because a single per-row identity on a MERGE TARGET embeds a
    single-owner assumption, which the 2026-09-01 multi-owner ruling forbids. An
    actor column there would draw the identical objection for the identical
    reason. This also keeps the two identity axes separate: ``recipe_sha256``
    answers "which code configuration produced this content", this table answers
    "which principal requested this change". Conflating them would break
    ``recipe_contributors``' honesty proof, which depends on staying purely
    recipe-keyed.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS write_actor_events (
            event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            at_utc      TEXT NOT NULL,
            actor       TEXT NOT NULL,
            actor_kind  TEXT NOT NULL,
            capability  TEXT,
            method      TEXT NOT NULL,
            route       TEXT NOT NULL,
            surface     TEXT NOT NULL,
            status      INTEGER NOT NULL,
            outcome     TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_write_actor_events_actor "
        "ON write_actor_events(actor)"
    )


def record_write_actor(
    db_path: str | Path,
    *,
    actor: str,
    actor_kind: str,
    capability: str | None,
    method: str,
    route: str,
    surface: str,
    status: int,
    allowed: bool = True,
) -> bool:
    """Append one actor event. Returns False (and counts) if it could not be written.

    Opens its own short-lived connection rather than constructing a
    ``ProvenanceBackend``: that constructor runs the full additive migration
    sequence including an ``INSERT ... SELECT`` over ``source_segments``, which is
    not something a per-request audit write may pay for on a multi-gigabyte store.

    THREE OUTCOMES, not two, because collapsing them would make the trail lie in
    one direction or the other:

    * ``refused``  — the security boundary itself turned the request away
      (``allowed=False``). A read token 403'd on ``/ingest`` must never read back
      later as "the read token wrote".
    * ``recorded`` — the boundary allowed it and the handler succeeded. This is
      the only outcome that counts as a write.
    * ``failed``   — the boundary allowed it and the handler did not succeed
      (a 404, a validation error, a 500). Recorded rather than dropped, because
      an attempt that reached the handler may have changed something before it
      failed; counting it as a write would overstate, dropping it would hide.
    """
    global _WRITE_ACTOR_RECORD_FAILURES
    if not allowed:
        outcome = "refused"
    elif 200 <= int(status) < 400:
        outcome = "recorded"
    else:
        outcome = "failed"
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            ensure_write_actor_schema(conn)
            conn.execute(
                """
                INSERT INTO write_actor_events
                    (at_utc, actor, actor_kind, capability, method, route,
                     surface, status, outcome)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    actor,
                    actor_kind,
                    capability,
                    method,
                    route,
                    surface,
                    int(status),
                    outcome,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return True
    except sqlite3.Error:
        _WRITE_ACTOR_RECORD_FAILURES += 1
        return False


def actor_write_summary(
    db_path: str | Path, *, limit: int = WRITE_ACTOR_REPORT_LIMIT
) -> dict[str, Any]:
    """A BOUNDED render of the actor log for the provenance report.

    Reports honest negatives rather than a comforting zero:

    ``attribution_active`` is False when auth is off, because the boundary's
    first branch returns before any of this runs — so "0 writes recorded" on a
    developer install means "attribution was never in force", not "nobody wrote".
    Presenting those two as the same number is the failure this key exists to
    prevent.

    ``unattributed`` counts writes that reached the store with no resolvable
    principal. ``record_failures`` counts events we could not persist at all.
    """
    auth_import_error: ImportError | None = None
    try:
        from tp_vrg import auth as _auth
    except ImportError as exc:
        # INV-8a: this module also ships in the open contracts package, which
        # carries no auth layer. That is its own state -- attribution does not
        # exist on this install -- and is reported as such, never as "auth off".
        auth_import_error = exc

    active = auth_import_error is None and _auth.auth_enabled()
    summary: dict[str, Any] = {
        "attribution_active": active,
        "recorded": 0,
        "refused": 0,
        "failed": 0,
        "unattributed": 0,
        "record_failures": _WRITE_ACTOR_RECORD_FAILURES,
        "actors": [],
        "limit": int(limit),
    }
    if auth_import_error is not None:
        summary["note"] = (
            "this install carries no authentication module (the open contracts "
            "package ships without one), so no write could have been attributed; "
            "these zeroes mean attribution does not exist here, not that nothing "
            f"was written. ({auth_import_error})"
        )
    elif not active:
        summary["note"] = (
            "auth is off on this install, so the boundary records no actor for any "
            "write; these zeroes mean attribution was never in force, not that "
            "nothing was written."
        )
    path = Path(db_path)
    if not path.is_file():
        return summary
    try:
        conn = sqlite3.connect(str(path))
    except sqlite3.Error as exc:  # unreadable != empty (INV-2b)
        summary["error"] = f"actor log unreadable: {exc}"
        return summary
    try:
        ensure_write_actor_schema(conn)
        conn.row_factory = sqlite3.Row
        for row in conn.execute(
            "SELECT outcome, COUNT(*) AS n FROM write_actor_events GROUP BY outcome"
        ):
            if row["outcome"] in summary:
                summary[row["outcome"]] = int(row["n"])
        summary["unattributed"] = int(
            conn.execute(
                "SELECT COUNT(*) FROM write_actor_events "
                "WHERE actor_kind = 'none' AND outcome = 'recorded'"
            ).fetchone()[0]
        )
        summary["actors"] = [
            {
                "actor": r["actor"],
                "actor_kind": r["actor_kind"],
                "writes": int(r["writes"]),
                "refusals": int(r["refusals"]),
                "failures": int(r["failures"]),
                "first_utc": r["first_utc"],
                "last_utc": r["last_utc"],
            }
            for r in conn.execute(
                """
                SELECT actor,
                       actor_kind,
                       SUM(CASE WHEN outcome = 'recorded' THEN 1 ELSE 0 END) AS writes,
                       SUM(CASE WHEN outcome = 'refused'  THEN 1 ELSE 0 END) AS refusals,
                       SUM(CASE WHEN outcome = 'failed'   THEN 1 ELSE 0 END) AS failures,
                       MIN(at_utc) AS first_utc,
                       MAX(at_utc) AS last_utc
                FROM write_actor_events
                GROUP BY actor, actor_kind
                ORDER BY writes DESC, last_utc DESC
                LIMIT ?
                """,
                (int(limit),),
            )
        ]
        summary["distinct_actors"] = int(
            conn.execute("SELECT COUNT(DISTINCT actor) FROM write_actor_events").fetchone()[0]
        )
    except sqlite3.Error as exc:
        summary["error"] = f"actor log unreadable: {exc}"
    finally:
        conn.close()
    return summary


# ----------------------------------------------------- read-only open
# (`[PROVENANCE-STORE-OPEN-WRITES-ON-A-SEALED-GENERATION]`)
#
# A writable open of this store writes: a ``journal_mode=WAL`` flip, the
# ``provenance_meta`` INSERT, the ``segment_sources`` backfill and the additive
# migrations. On a sealed generation (``graph.db`` + ``provenance.db`` +
# ``manifest.json`` in one directory) those writes change the bytes the
# generation's manifest roots. A sealed store therefore opens read-only, the
# provenance twin of the graph store's sealed open (`[STORAGE-OPEN-ALWAYS-WRITES]`).
#
# Stdlib only: this module ships in the public verification package
# (public/allowlist.txt), which carries neither ``graph_seal`` nor
# ``generations`` nor the storage layer, so the seal signals and the URI are
# read here rather than imported.

#: ``generations.MANIFEST_NAME`` and the keys that make a ``manifest.json`` a
#: generation manifest (``graph_seal._GENERATION_MANIFEST_KEYS``). Restated, not
#: imported: neither module ships in the public build.
_GENERATION_MANIFEST_NAME = "manifest.json"
_GENERATION_MANIFEST_KEYS = frozenset({"generation_id", "files", "table_roots"})


class ReadOnlyProvenanceError(PermissionError):
    """A write was attempted on a provenance store opened read-only.

    A ``PermissionError``, never a ``sqlite3.Error``: the store's own
    ``except sqlite3.Error`` handlers must not swallow the refusal.
    """


def _sealed_store_reasons(path: Path) -> list[str]:
    """Every reason the provenance FILE at ``path`` must not be written.

    Two signals, any one sufficient: the file is not writable at the OS level,
    or a generation manifest sits beside it (beside the name it was opened by
    and beside the file a symbolic link resolves to). A manifest that exists but
    cannot be read counts as sealed (INV-2b): a check that cannot establish that
    the store is unsealed has not established it.
    """
    reasons: list[str] = []
    if not os.access(path, os.W_OK):
        reasons.append(f"{path} is read-only at the OS level")
    reasons.extend(_generation_manifest_reasons(path))
    return list(dict.fromkeys(reasons))


def _generation_manifest_reasons(path: Path) -> list[str]:
    """Why ``path`` lies inside a sealed generation, from the manifest alone.

    Needs no file at ``path``: a generation may be sealed without a provenance
    store (``generations`` records ``provenance_omitted``), and creating one
    there would write into the sealed directory. Reads the manifest beside the
    name ``path`` was given by and beside the file it resolves to.
    """
    reasons: list[str] = []
    directories = [path.parent]
    resolved = path.resolve().parent
    if os.path.normcase(resolved) != os.path.normcase(path.parent.absolute()):
        directories.append(resolved)
    for directory in directories:
        manifest = directory / _GENERATION_MANIFEST_NAME
        if not manifest.exists():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            reasons.append(
                f"{manifest} is present beside the store but unreadable ({exc}), "
                "so this may be a sealed generation"
            )
            continue
        if not isinstance(data, dict):
            reasons.append(
                f"{manifest} is present beside the store but is not a JSON object, "
                "so this may be a sealed generation"
            )
        elif _GENERATION_MANIFEST_KEYS <= set(data):
            reasons.append(
                f"the store is a sealed generation's artifact "
                f"({manifest}, generation {data.get('generation_id')!r})"
            )
    return reasons


def _read_only_uri(path: Path, *, immutable: bool) -> str:
    """The ``mode=ro`` URI for ``path`` (``Path.as_uri()``-built, UNC-repaired).

    Mirrors ``storage.connection_isolation.read_only_uri``, which the public
    build does not ship: never a hand-built ``f"file:{path}"`` (a ``#`` or ``%``
    in the path opens a different, empty database), and a UNC authority moves
    into the path. ``immutable=1`` is added when the file has no live WAL: a
    ``mode=ro`` open of a WAL-mode file with no sidecars CREATES ``-wal`` and
    ``-shm`` beside it and leaves them after close (measured 2026-12-09, SQLite
    3.49.1), while ``immutable=1`` reads the file without locks or sidecars.
    """
    uri = path.resolve().as_uri()
    if uri.startswith("file://") and not uri.startswith("file:///"):
        uri = "file:////" + uri[len("file://"):]
    return f"{uri}?mode=ro" + ("&immutable=1" if immutable else "")


def _refused_when_read_only(method: Any) -> Any:
    """Refuse ``method`` by name, before any lock or SQL, on a read-only store."""

    @functools.wraps(method)
    def guarded(self: ProvenanceBackend, *args: Any, **kwargs: Any) -> Any:
        self._refuse_write_if_read_only(method.__name__)
        return method(self, *args, **kwargs)

    return guarded


#: The schema a current writable open leaves behind, per table: [(column, type,
#: default SQL)]. Read from an in-memory store built by the same open path, so
#: there is one schema canon. Built once, on the first read-only open.
_REFERENCE_SCHEMA: dict[str, list[tuple[str, str, str | None]]] | None = None


def _table_columns(
    conn: sqlite3.Connection, schema: str
) -> dict[str, list[tuple[str, str, str | None]]]:
    """{table: [(column, type, default SQL)]} for every table in ``schema``."""
    tables = [
        row[0]
        for row in conn.execute(
            f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    return {
        table: [
            (str(r[1]), str(r[2] or ""), r[4])
            for r in conn.execute(f'PRAGMA {schema}.table_info("{table}")').fetchall()
        ]
        for table in tables
    }


class UnknownCursorError(LookupError):
    """A list cursor that names no row the caller may page from.

    :meth:`ProvenanceBackend.list_answers` takes the previous page's last
    answer id as its cursor. One that names no such row -- the store was
    cleared since, or the row is another caller's -- is refused rather than
    answered with an empty or misplaced page (INV-2). The refusal is the same
    for both, and never echoes the cursor, so a scoped caller cannot use it to
    probe for other callers' rows.
    """


class ProvenanceBackend:
    """SQLite-backed provenance store (F16).

    ``read_only=True`` (or :meth:`open_read_only`) opens an existing store
    without changing a byte of it. A store that is SEALED -- not writable at the
    OS level, or a sealed generation's artifact (a generation manifest beside
    it) -- opens read-only whatever ``read_only`` says: there is no way to open
    a sealed store writable. ``read_only=False`` (the default) is otherwise the
    unchanged writable open.
    """

    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        self._path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self._in_batch = False
        self._write_lock = threading.RLock()
        self._read_only, self._read_only_reasons = self._resolve_read_only(read_only)
        self._open_or_create()

    @classmethod
    def open_read_only(cls, path: str | Path) -> ProvenanceBackend:
        """Open the existing store at ``path`` read-only (see the class doc)."""
        return cls(path, read_only=True)

    # ------------------------------------------------------------------ open

    def _resolve_read_only(self, requested: bool) -> tuple[bool, tuple[str, ...]]:
        """(read-only?, why) for this open, decided before any connection."""
        if not isinstance(requested, bool):
            raise TypeError(f"read_only must be a bool, not {requested!r}")
        reasons = ["opened read-only by the caller"] if requested else []
        if str(self._path) == ":memory:":
            if requested:
                raise ValueError("an in-memory provenance store cannot open read-only")
            return False, ()
        if not self._path.exists():
            if requested:
                raise FileNotFoundError(
                    f"cannot open {self._path} read-only: no such provenance store, "
                    "and a read-only open creates nothing"
                )
            sealed = _generation_manifest_reasons(self._path)
            if sealed:
                # A sealed generation without a provenance store stays without
                # one: the writable open would create the file (and its
                # directory) inside the sealed generation.
                raise ReadOnlyProvenanceError(
                    f"refusing to create {self._path}: no provenance store exists "
                    "there and the directory is sealed (" + "; ".join(sealed) + "). "
                    "A sealed generation is never written in place."
                )
            return False, ()
        reasons.extend(_sealed_store_reasons(self._path))
        return bool(reasons), tuple(reasons)

    @property
    def read_only(self) -> bool:
        """True when this store opened read-only (decided at open)."""
        return self._read_only

    @property
    def read_only_reasons(self) -> tuple[str, ...]:
        """Why this store is read-only; empty when it is not."""
        return self._read_only_reasons

    def _refuse_write_if_read_only(self, action: str) -> None:
        """Raise :class:`ReadOnlyProvenanceError` naming ``action`` when read-only."""
        if self._read_only:
            raise ReadOnlyProvenanceError(
                f"refusing {action}: this provenance store is open read-only ("
                + "; ".join(self._read_only_reasons)
                + "). A sealed store is never written in place; write to an "
                "unsealed copy instead."
            )

    def _read_only_target(self) -> tuple[str, bool]:
        """(URI, live WAL?) for the read-only connection.

        No ``-wal``, or an empty one: ``immutable=1`` (no lock, no sidecar, the
        main file is the whole store). A non-empty ``-wal`` beside a ``-shm``: a
        live writer's store, read with plain ``mode=ro`` so its committed WAL
        frames are seen (``immutable=1`` would read it stale). A non-empty
        ``-wal`` without a ``-shm`` has no safe read: ``mode=ro`` would create
        the ``-shm`` and ``immutable=1`` would skip the WAL's committed rows, so
        it is refused (INV-2), never read stale.
        """
        # The sidecars of the file the URI opens: SQLite keeps them beside the
        # resolved file, never beside a symbolic link's own name.
        real = self._path.resolve()
        wal = real.with_name(real.name + "-wal")
        shm = real.with_name(real.name + "-shm")
        live_wal = wal.exists() and wal.stat().st_size > 0
        if live_wal and not shm.exists():
            raise sqlite3.OperationalError(
                f"cannot open {self._path} read-only: {real} has a non-empty {wal.name} "
                f"but no {shm.name}, so a read-only open would either create the "
                "shared-memory file or read the store without its committed WAL "
                "rows. Open it once writable to checkpoint (if it is not sealed), "
                "or restore its sidecars."
            )
        return _read_only_uri(self._path, immutable=not live_wal), live_wal

    def _open_or_create(self) -> None:
        live_wal = False
        if self._read_only:
            # No mkdir, no journal pragma, no schema or migration statement:
            # a read-only open changes nothing (see ``_read_only_target``).
            target, live_wal = self._read_only_target()
        else:
            if str(self._path) != ":memory:":
                self._path.parent.mkdir(parents=True, exist_ok=True)
            target = str(self._path)
        self._conn = sqlite3.connect(
            target, uri=self._read_only, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        if self._read_only:
            try:
                self._shadow_missing_schema()
                if live_wal:
                    self._conn.execute("PRAGMA query_only=ON")
            except BaseException:
                self._conn.close()
                self._conn = None
                raise
            return
        # WAL mode so concurrent readers don't block writers (see plan G8)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()
        self._migrate_schema()

    @staticmethod
    def _reference_schema() -> dict[str, list[tuple[str, str, str | None]]]:
        """The tables + columns a current writable open creates (built once)."""
        global _REFERENCE_SCHEMA
        if _REFERENCE_SCHEMA is None:
            reference = ProvenanceBackend(":memory:")
            try:
                assert reference._conn is not None
                _REFERENCE_SCHEMA = _table_columns(reference._conn, "main")
            finally:
                reference.close()
        return _REFERENCE_SCHEMA

    def _shadow_missing_schema(self) -> None:
        """Let the reads run on an older store without migrating it.

        A writable open migrates an older store in place (adds tables and
        columns, backfills ``segment_sources``); a read-only open cannot. Each
        table or column the current schema has and the file lacks is supplied
        by a connection-private TEMP object instead -- ``temp_store=MEMORY``, so
        it lives in this process's memory and never touches the file or its
        directory. SQLite resolves an unqualified name in ``temp`` before
        ``main``, so the reads see:

        * a missing table as an empty one (an older store has no such rows),
          except ``segment_sources``, which is a view over ``source_segments``
          -- exactly the rows the migration's backfill would have written;
        * a table missing columns as a view of it with each absent column at
          the default the migration would have given it.

        A file holding none of the store's tables is not a provenance store and
        is refused (INV-2) rather than read as an empty one.
        """
        assert self._conn is not None
        reference = self._reference_schema()
        present = _table_columns(self._conn, "main")
        if not set(reference) & set(present):
            raise sqlite3.DatabaseError(
                f"{self._path} holds none of the provenance store's tables "
                f"({', '.join(sorted(reference))}); it is not a provenance store"
            )
        statements: list[str] = []
        for table, columns in reference.items():
            if table in present:
                have = {name for name, _type, _default in present[table]}
                if all(name in have for name, _type, _default in columns):
                    continue
                selected = ", ".join(
                    f'"{name}"' if name in have else f'{default or "NULL"} AS "{name}"'
                    for name, _type, default in columns
                )
                # A view has no rowid, and the reads page ``answers`` by it
                # (``list_answers``): carry the table's own rowid through.
                without_rowid = self._conn.execute(
                    "SELECT sql LIKE '%WITHOUT ROWID%' FROM main.sqlite_master "
                    "WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone()[0]
                if not without_rowid:
                    selected = f"rowid AS rowid, {selected}"
                statements.append(
                    f'CREATE TEMP VIEW "{table}" AS SELECT {selected} FROM main."{table}"'
                )
            elif table == "segment_sources" and "source_segments" in present:
                statements.append(
                    'CREATE TEMP VIEW "segment_sources" AS '
                    'SELECT segment_id, source_id FROM main."source_segments"'
                )
            else:
                body = ", ".join(
                    f'"{name}" {type_}'.rstrip()
                    + (f" DEFAULT {default}" if default is not None else "")
                    for name, type_, default in columns
                )
                statements.append(f'CREATE TEMP TABLE "{table}" ({body})')
        if statements:
            self._conn.execute("PRAGMA temp_store=MEMORY")
            for statement in statements:
                self._conn.execute(statement)

    def _init_schema(self) -> None:
        assert self._conn is not None
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources (
                source_id    TEXT PRIMARY KEY,
                source_label TEXT NOT NULL,
                source_uri   TEXT DEFAULT '',
                source_type  TEXT DEFAULT '',
                imported_at  TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                byte_size    INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_sources_label ON sources(source_label);

            CREATE TABLE IF NOT EXISTS source_segments (
                segment_id TEXT PRIMARY KEY,
                source_id  TEXT NOT NULL REFERENCES sources(source_id),
                seq        INTEGER NOT NULL,
                text       TEXT NOT NULL,
                char_start INTEGER,
                char_end   INTEGER,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_segments_source ON source_segments(source_id);

            CREATE TABLE IF NOT EXISTS segment_sources (
                segment_id TEXT NOT NULL,
                source_id  TEXT NOT NULL,
                PRIMARY KEY (segment_id, source_id)
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS idx_segment_sources_source
            ON segment_sources(source_id);

            -- Resolution overlay: coref / defined-term resolution recorded as a
            -- REVERSIBLE layer over the verbatim source, one row per source. The
            -- seq=0 segment holds the verbatim document; applying this map to it
            -- reproduces the resolved text the engine extracts/embeds from (see
            -- src/tp_vrg/resolution_overlay.py). Additive + default-safe: absent
            -- for engine-unmutated sources; a citation stays honest by pointing
            -- at the verbatim seq=0 segment + disclosing this overlay.
            CREATE TABLE IF NOT EXISTS source_resolution_overlay (
                source_id      TEXT PRIMARY KEY REFERENCES sources(source_id),
                resolution_map TEXT NOT NULL,
                created_at     TEXT NOT NULL
            );

            -- `response_text` closes the last-mile gap (A9 of
            -- docs/design/arch-last-mile-provenance-2026-07-05.md): before it,
            -- the row stored the QUERY and the model's output evaporated after
            -- display, so nothing downstream could verify what was actually
            -- said. It is written at render time when the answer already
            -- exists, or filled in afterwards via `record_response_text` on
            -- the streaming path where the tokens arrive later.
            -- `response_recorded_at` distinguishes "no answer generated"
            -- (context-only /query) from "answer generated, empty string".
            -- `render_strategy` exists to make grounding telemetry
            -- STRATIFIABLE. Grounding rate compared across render strategies
            -- is a laundered metric (A5): edge-primary rendering
            -- pre-positions claims, the model parrots them, verification
            -- trivially confirms, and the number stops measuring faithfulness
            -- and starts measuring render composition. You cannot stratify by
            -- something you never recorded, so it is recorded here.
            CREATE TABLE IF NOT EXISTS answers (
                answer_id            TEXT PRIMARY KEY,
                query_text           TEXT NOT NULL,
                answered_at          TEXT NOT NULL,
                model_label          TEXT DEFAULT '',
                user_id              TEXT DEFAULT NULL,
                response_text        TEXT DEFAULT NULL,
                response_recorded_at TEXT DEFAULT NULL,
                render_strategy      TEXT DEFAULT NULL,
                render_pointers      TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_answers_user ON answers(user_id);

            -- The Response Graph sidecar (last-mile provenance §3.4): one row
            -- per answer-claim, carrying its verdict and the stage that
            -- produced it. A SIDECAR, keyed by answer_id — these rows are
            -- NEVER written into the knowledge graph. Merge-back stays
            -- triple-gated (A7: maturation mechanism + model-derived
            -- provenance class + GDPR lineage), none of which exists yet.
            -- Lives beside the citations because a verdict is provenance about
            -- one answer, and so inherits the export + cascade machinery that
            -- already governs answers.
            CREATE TABLE IF NOT EXISTS answer_claims (
                answer_id      TEXT NOT NULL,
                claim_index    INTEGER NOT NULL,
                claim_text     TEXT NOT NULL,
                sentence_index INTEGER NOT NULL DEFAULT 0,
                markers        TEXT NOT NULL DEFAULT '',
                verdict        TEXT NOT NULL,
                tier           TEXT NOT NULL DEFAULT '',
                confidence     REAL,
                decomposer_id  TEXT NOT NULL DEFAULT '',
                verifier_id    TEXT NOT NULL DEFAULT '',
                verified_at    TEXT NOT NULL,
                PRIMARY KEY (answer_id, claim_index)
            ) WITHOUT ROWID;

            -- The candidate set each verdict was scoped to (A10): embedding
            -- retrieval is negation-blind, so "no contradiction found" only
            -- ever means "none among THESE candidates". Recording them is what
            -- makes that scoping explicit instead of implied.
            CREATE TABLE IF NOT EXISTS answer_claim_evidence (
                answer_id    TEXT NOT NULL,
                claim_index  INTEGER NOT NULL,
                segment_id   TEXT NOT NULL,
                rank         INTEGER NOT NULL,
                score        REAL,
                role         TEXT NOT NULL DEFAULT 'candidate',
                PRIMARY KEY (answer_id, claim_index, rank)
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS idx_claim_evidence_segment
            ON answer_claim_evidence(segment_id);

            -- One row per verification RUN. The receipt is only re-derivable
            -- against the rule that actually produced it, and every field here
            -- was previously reconstructed from the AMBIENT ENVIRONMENT at
            -- receipt-build time -- so a verdict decided at quote floor 0.75
            -- could be signed as 0.80, and an env-enabled NLI could be named
            -- in a receipt where it never ran. The execution is recorded, not
            -- inferred. ``verified_text`` is the text actually decomposed
            -- (which may be a caller override), so claims can never be signed
            -- beside an answer body they were not produced from.
            CREATE TABLE IF NOT EXISTS answer_verification_runs (
                answer_id     TEXT NOT NULL PRIMARY KEY,
                verified_text TEXT,
                thresholds    TEXT NOT NULL DEFAULT '{}',
                nli_model_id  TEXT,
                nli_available INTEGER NOT NULL DEFAULT 1,
                tiers_offered TEXT NOT NULL DEFAULT '[]',
                verified_at   TEXT NOT NULL
            ) WITHOUT ROWID;

            CREATE TABLE IF NOT EXISTS answer_citations (
                answer_id        TEXT NOT NULL REFERENCES answers(answer_id),
                segment_id       TEXT NOT NULL,  -- intentional: no FK (plan D9)
                cite_order       INTEGER NOT NULL,
                evidence_snippet TEXT DEFAULT '',
                PRIMARY KEY (answer_id, segment_id, cite_order)
            );
            CREATE INDEX IF NOT EXISTS idx_citations_segment ON answer_citations(segment_id);

            CREATE TABLE IF NOT EXISTS provenance_meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS answer_render_state (
                answer_id   TEXT PRIMARY KEY REFERENCES answers(answer_id),
                state_json  TEXT NOT NULL DEFAULT '{}',
                recorded_at TEXT NOT NULL
            );
            """
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO provenance_meta (key, value) VALUES (?, ?)",
            ("schema_version", _SCHEMA_VERSION),
        )
        if not self._in_batch:
            self._conn.commit()

    def _migrate_schema(self) -> None:
        """Install additive ownership for content-derived shared segments."""
        assert self._conn is not None
        # mention_ledger is engine-internal (it depends on tp_vrg.models, which
        # pulls in pydantic and the engine's canonical-defaults stack) and is
        # deliberately NOT part of the public/offline-verification boundary
        # (public/allowlist.txt). The public build only ever reads/writes the
        # core provenance tables below, so the mention_ledger table is skipped
        # there rather than shipping the engine to satisfy an unused table.
        try:
            from tp_vrg.mention_ledger import ensure_schema as ensure_mention_ledger_schema
        except ImportError:
            ensure_mention_ledger_schema = None

        if ensure_mention_ledger_schema is not None:
            ensure_mention_ledger_schema(self._conn)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS segment_sources (
                segment_id TEXT NOT NULL,
                source_id  TEXT NOT NULL,
                PRIMARY KEY (segment_id, source_id)
            ) WITHOUT ROWID
        """)
        self._conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_segment_sources_source
            ON segment_sources(source_id)
        """)
        self._conn.execute("""
            INSERT OR IGNORE INTO segment_sources (segment_id, source_id)
            SELECT segment_id, source_id FROM source_segments
        """)
        # Additive: the answer's own text (last-mile provenance step 1).
        # Pre-existing stores keep every row; the new columns arrive NULL,
        # which reads as "this answer predates response storage" — distinct
        # from an empty generated answer (recorded_at set, text '').
        existing = {
            r[1] for r in self._conn.execute("PRAGMA table_info(answers)").fetchall()
        }
        for column in ("response_text", "response_recorded_at", "render_strategy"):
            if column not in existing:
                self._conn.execute(
                    f"ALTER TABLE answers ADD COLUMN {column} TEXT DEFAULT NULL"
                )
        if "render_pointers" not in existing:
            self._conn.execute(
                "ALTER TABLE answers ADD COLUMN render_pointers "
                "TEXT NOT NULL DEFAULT '[]'"
            )
        # The actor-scoped write floor. Additive + idempotent, so an existing
        # v0.2.0 store gains the table on its next open with no data loss and no
        # version branch -- the same shape every other migration here uses.
        ensure_write_actor_schema(self._conn)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS answer_render_state (
                answer_id   TEXT PRIMARY KEY REFERENCES answers(answer_id),
                state_json  TEXT NOT NULL DEFAULT '{}',
                recorded_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    # ------------------------------------------------------------ ingestion

    @_refused_when_read_only
    def upsert_source(
        self,
        source_id: str,
        source_label: str,
        content_hash: str,
        source_uri: str = "",
        source_type: str = "",
        byte_size: int = 0,
    ) -> None:
        """Insert or update a source row. Idempotent on `source_id`."""
        assert self._conn is not None
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            """
            INSERT INTO sources
                (source_id, source_label, source_uri, source_type, imported_at,
                 content_hash, byte_size)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                source_label = excluded.source_label,
                source_uri   = excluded.source_uri,
                source_type  = excluded.source_type,
                content_hash = excluded.content_hash,
                byte_size    = excluded.byte_size
            """,
            (source_id, source_label, source_uri, source_type, now, content_hash, byte_size),
        )
        if not self._in_batch:
            self._conn.commit()

    @_refused_when_read_only
    def upsert_segment(
        self,
        segment_id: str,
        source_id: str,
        seq: int,
        text: str,
        char_start: int | None = None,
        char_end: int | None = None,
    ) -> None:
        """Insert or update a source segment. Idempotent on `segment_id`.

        Raises `ValueError` if `segment_id` claims to be a content address but
        does not reproduce from `text` — the module docstring's "match by
        construction" promise, enforced instead of asserted.
        """
        assert self._conn is not None
        match = _CONTENT_ADDRESS_RE.match(segment_id)
        if match is not None:
            expected = content_address_id(text, match.group(1))
            if expected != segment_id:
                raise ValueError(
                    f"segment_id {segment_id!r} does not content-address the text "
                    f"stored under it (text hashes to {expected!r}). A "
                    "content-addressed id must be minted from the SAME string the "
                    "row stores — see content_address_id()."
                )
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            """
            INSERT INTO source_segments
                (segment_id, source_id, seq, text, char_start, char_end, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(segment_id) DO UPDATE SET
                source_id  = excluded.source_id,
                seq        = excluded.seq,
                text       = excluded.text,
                char_start = excluded.char_start,
                char_end   = excluded.char_end
            """,
            (segment_id, source_id, seq, text, char_start, char_end, now),
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO segment_sources (segment_id, source_id) "
            "VALUES (?, ?)",
            (segment_id, source_id),
        )
        if not self._in_batch:
            self._conn.commit()

    @_refused_when_read_only
    def write_mentions(self, source_id: str, mentions: list[Any]) -> int:
        """Write one raw-anchored mention batch through the canonical invariant."""

        assert self._conn is not None
        try:
            from tp_vrg.mention_ledger import write_mentions
        except ImportError as exc:
            raise RuntimeError(
                "mention ledger unavailable in this build (tp_vrg.mention_ledger "
                "is engine-internal and is not part of the public/offline-"
                "verification boundary) -- write_mentions cannot proceed"
            ) from exc

        written = write_mentions(self._conn, source_id, mentions)
        if not self._in_batch:
            self._conn.commit()
        return written

    def mentions_for_source(self, source_id: str) -> list[dict[str, object]]:
        """Return raw mention occurrences for one source."""

        try:
            from tp_vrg.mention_ledger import mentions_for_source
        except ImportError as exc:
            raise RuntimeError(
                "mention ledger unavailable in this build (tp_vrg.mention_ledger "
                "is engine-internal and is not part of the public/offline-"
                "verification boundary) -- mentions_for_source cannot proceed"
            ) from exc

        return mentions_for_source(self, source_id)

    def surfaces_for_entity(self, normalized_id: str) -> list[str]:
        """Return distinct raw surfaces recorded for one normalized node ID."""

        try:
            from tp_vrg.mention_ledger import surfaces_for_entity
        except ImportError as exc:
            raise RuntimeError(
                "mention ledger unavailable in this build (tp_vrg.mention_ledger "
                "is engine-internal and is not part of the public/offline-"
                "verification boundary) -- surfaces_for_entity cannot proceed"
            ) from exc

        return surfaces_for_entity(self, normalized_id)

    @_refused_when_read_only
    def upsert_resolution_overlay(self, source_id: str, resolution_map: str) -> None:
        """Store the reversible resolution overlay for a source. Idempotent on
        `source_id`. `resolution_map` is the JSON produced by
        resolution_overlay.edits_to_json (raw-offset substitutions)."""
        assert self._conn is not None
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            """
            INSERT INTO source_resolution_overlay (source_id, resolution_map, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                resolution_map = excluded.resolution_map,
                created_at     = excluded.created_at
            """,
            (source_id, resolution_map, now),
        )
        if not self._in_batch:
            self._conn.commit()

    def get_resolution_overlay(self, source_id: str) -> str | None:
        """Return the stored resolution-map JSON for a source, or None if the
        source's stored text is already verbatim (no resolution applied)."""
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT resolution_map FROM source_resolution_overlay WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        return row["resolution_map"] if row else None

    # ----------------------------------------------------------------- query

    @_refused_when_read_only
    def record_answer(
        self,
        answer_id: str,
        query_text: str,
        model_label: str = "tp-vrg",
        user_id: str | None = None,
        response_text: str | None = None,
        render_strategy: str | None = None,
        render_pointers: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        """Record a single answer event. Call once per query rendered.

        ``response_text`` is the model's generated answer when it already
        exists at record time (the non-streaming answer path). Leave it None
        for a context-only render or when the tokens arrive later — the
        streaming path fills it in with :meth:`record_response_text`.

        ``render_strategy`` is the strategy the selector actually took for
        this render; it is what makes grounding telemetry stratifiable.

        ``render_pointers`` is bounded, response-only receipt metadata for
        ranked passages that were not spent as prompt text.
        """
        assert self._conn is not None
        now = datetime.now(timezone.utc).isoformat()
        pointers_json = json.dumps(
            [dict(pointer) for pointer in (render_pointers or ())],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        self._conn.execute(
            """
            INSERT INTO answers
                (answer_id, query_text, answered_at, model_label, user_id,
                 response_text, response_recorded_at, render_strategy,
                 render_pointers)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                answer_id,
                query_text,
                now,
                model_label,
                user_id,
                response_text,
                now if response_text is not None else None,
                render_strategy,
                pointers_json,
            ),
        )
        if not self._in_batch:
            self._conn.commit()

    @_refused_when_read_only
    def record_response_text(self, answer_id: str, response_text: str) -> bool:
        """Attach the model's generated answer to an already-recorded answer.

        The streaming path records the render receipt when the context is
        assembled and only learns the response when the stream completes, so
        the write is a second step. Returns False when ``answer_id`` is
        unknown (the caller degrades to "no response stored" — never raises,
        matching the best-effort posture of the rest of the receipt path).
        """
        assert self._conn is not None
        cur = self._conn.execute(
            "UPDATE answers SET response_text = ?, response_recorded_at = ? "
            "WHERE answer_id = ?",
            (response_text, datetime.now(timezone.utc).isoformat(), answer_id),
        )
        if not self._in_batch:
            self._conn.commit()
        return cur.rowcount > 0

    @_refused_when_read_only
    def record_citations(
        self,
        answer_id: str,
        citations: list[tuple[str, int, str]],
    ) -> None:
        """Record citations for a previously-recorded answer.

        `citations` is a list of (segment_id, cite_order, evidence_snippet)
        tuples. `evidence_snippet` may be empty in F16.
        """
        assert self._conn is not None
        if not citations:
            return
        self._conn.executemany(
            """
            INSERT INTO answer_citations
                (answer_id, segment_id, cite_order, evidence_snippet)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(answer_id, segment_id, cite_order) DO UPDATE SET
                evidence_snippet = excluded.evidence_snippet
            """,
            [(answer_id, seg_id, order, snippet) for seg_id, order, snippet in citations],
        )
        if not self._in_batch:
            self._conn.commit()

    @_refused_when_read_only
    def record_render_state(
        self,
        answer_id: str,
        state: Mapping[str, Any],
    ) -> None:
        """Persist render-exact snapshot state for Turn-2 Expand and Output Verifier.

        Stores Turn-1 context bytes, shown hashes, render-graph fates, rendered
        spans, rung kinds, and handle_map keyed by ``answer_id``.
        """
        assert self._conn is not None
        now = datetime.now(timezone.utc).isoformat()
        encoded = json.dumps(dict(state), ensure_ascii=False, sort_keys=True)
        with self._write_lock:
            self._conn.execute(
                """
                INSERT INTO answer_render_state (answer_id, state_json, recorded_at)
                VALUES (?, ?, ?)
                ON CONFLICT(answer_id) DO UPDATE SET
                    state_json  = excluded.state_json,
                    recorded_at = excluded.recorded_at
                """,
                (answer_id, encoded, now),
            )
            if not self._in_batch:
                self._conn.commit()

    def get_render_state(self, answer_id: str) -> dict[str, Any] | None:
        """Return persisted render state for ``answer_id``, or None when absent."""
        assert self._conn is not None
        with self._write_lock:
            row = self._conn.execute(
                "SELECT state_json FROM answer_render_state WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
        if row is None:
            return None
        loaded = json.loads(row[0] or "{}")
        if not isinstance(loaded, dict):
            raise ValueError(
                f"corrupt answer_render_state for {answer_id!r}: expected JSON object"
            )
        return loaded

    # ------------------------------------------------- response-graph sidecar

    def _answer_verification_is_stale_locked(
        self,
        answer_id: str,
        required_segment_ids: Sequence[str] | None,
        expected_removal_watermark: int | None,
    ) -> bool:
        """Check whether an answer's cited evidence changed before a sidecar write.

        Caller MUST hold ``self._write_lock``. Returns True if the answer row
        was removed, if any new removal mark landed for the answer after the
        verifier read its snapshot, or if any segment the verification relied
        on was deleted from ``source_segments`` or ``answer_citations``.
        """
        assert self._conn is not None
        if (
            self._conn.execute(
                "SELECT 1 FROM answers WHERE answer_id = ?", (answer_id,)
            ).fetchone()
            is None
        ):
            return True
        if expected_removal_watermark is not None:
            if self.get_removal_mark_watermark(answer_id) > int(expected_removal_watermark):
                return True
        unique_segments = list(dict.fromkeys(str(s) for s in (required_segment_ids or ()) if s))
        if unique_segments:
            present_segments = 0
            cited_segments = 0
            for start in range(0, len(unique_segments), 500):
                chunk = unique_segments[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                present_segments += int(
                    self._conn.execute(
                        f"SELECT COUNT(*) FROM source_segments WHERE segment_id IN ({placeholders})",
                        chunk,
                    ).fetchone()[0]
                )
                cited_segments += int(
                    self._conn.execute(
                        f"SELECT COUNT(DISTINCT segment_id) FROM answer_citations "
                        f"WHERE answer_id = ? AND segment_id IN ({placeholders})",
                        [answer_id, *chunk],
                    ).fetchone()[0]
                )
            if present_segments < len(unique_segments) or cited_segments < len(unique_segments):
                return True
        return False

    @_refused_when_read_only
    def record_verification_sidecar(
        self,
        answer_id: str,
        claims: list[dict[str, Any]],
        *,
        verified_text: str | None,
        thresholds: dict[str, float],
        nli_model_id: str | None,
        nli_available: bool,
        tiers_offered: Sequence[str],
        verified_at: str,
        required_segment_ids: Sequence[str] | None = None,
        expected_removal_watermark: int | None = None,
    ) -> bool:
        """Replace one verification's claims and run as one transaction.

        Claims and their run record are one execution, not two independently
        useful writes. A savepoint gives this operation atomicity both when
        called on its own and inside a caller-owned provenance batch: either
        every row becomes visible together, or the previous coherent sidecar
        remains untouched.

        When ``required_segment_ids`` or ``expected_removal_watermark`` is
        supplied, staleness is checked atomically under ``self._write_lock``
        before writing: if a delete or erasure removed any relied-on segment,
        added a removal mark for the answer, or removed the answer itself
        between read and write, NOTHING is written and ``False`` is returned so
        a stale verification can never undo a deletion/erasure purge.

        The public component writers are deliberately reused under the
        savepoint. Besides keeping one implementation of each row shape, this
        means an injected storage failure at either boundary exercises the same
        rollback path as a real SQLite failure.
        """
        assert self._conn is not None
        with self._write_lock:
            if (
                required_segment_ids is not None
                or expected_removal_watermark is not None
            ) and self._answer_verification_is_stale_locked(
                answer_id, required_segment_ids, expected_removal_watermark
            ):
                return False
            savepoint = "answer_verification_sidecar"
            was_in_batch = self._in_batch
            self._conn.execute(f"SAVEPOINT {savepoint}")
            self._in_batch = True
            try:
                self.record_claim_verdicts(answer_id, claims)
                self.record_verification_run(
                    answer_id,
                    verified_text=verified_text,
                    thresholds=thresholds,
                    nli_model_id=nli_model_id,
                    nli_available=nli_available,
                    tiers_offered=tiers_offered,
                    verified_at=verified_at,
                )
            except BaseException:
                try:
                    try:
                        self._conn.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    finally:
                        self._conn.execute(f"RELEASE SAVEPOINT {savepoint}")
                finally:
                    self._in_batch = was_in_batch
                raise
            else:
                try:
                    self._conn.execute(f"RELEASE SAVEPOINT {savepoint}")
                finally:
                    self._in_batch = was_in_batch
                return True

    @_refused_when_read_only
    def record_verification_run(
        self,
        answer_id: str,
        *,
        verified_text: str | None,
        thresholds: dict[str, float],
        nli_model_id: str | None,
        nli_available: bool,
        tiers_offered: Sequence[str],
        verified_at: str,
    ) -> None:
        """Record WHAT ACTUALLY RAN for one verification.

        The receipt reads this instead of re-deriving the decision rule from
        the ambient environment at build time. Replace-not-append, for the same
        reason the verdicts are: one (answer, verifier) pair has one execution.
        """
        assert self._conn is not None
        with self._write_lock:
            self._conn.execute(
                """
                INSERT INTO answer_verification_runs
                    (answer_id, verified_text, thresholds, nli_model_id,
                     nli_available, tiers_offered, verified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(answer_id) DO UPDATE SET
                    verified_text = excluded.verified_text,
                    thresholds    = excluded.thresholds,
                    nli_model_id  = excluded.nli_model_id,
                    nli_available = excluded.nli_available,
                    tiers_offered = excluded.tiers_offered,
                    verified_at   = excluded.verified_at
                """,
                (
                    answer_id,
                    verified_text,
                    json.dumps(thresholds, sort_keys=True),
                    nli_model_id,
                    1 if nli_available else 0,
                    json.dumps(list(tiers_offered)),
                    verified_at,
                ),
            )
            if not self._in_batch:
                self._conn.commit()

    def get_verification_run(self, answer_id: str) -> dict[str, Any] | None:
        """The recorded execution for one answer, or None if never verified."""
        assert self._conn is not None
        with self._write_lock:
            row = self._conn.execute(
                "SELECT answer_id, verified_text, thresholds, nli_model_id, "
                "nli_available, tiers_offered, verified_at "
                "FROM answer_verification_runs WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "answer_id": row[0],
            "verified_text": row[1],
            "thresholds": json.loads(row[2] or "{}"),
            "nli_model_id": row[3],
            "nli_available": bool(row[4]),
            "tiers_offered": json.loads(row[5] or "[]"),
            "verified_at": row[6],
        }

    @_refused_when_read_only
    def record_claim_verdicts(
        self,
        answer_id: str,
        claims: list[dict[str, Any]],
    ) -> None:
        """Replace the Response Graph sidecar for one answer.

        Each entry: ``claim_index``, ``claim_text``, ``sentence_index``,
        ``markers`` (list), ``verdict``, ``tier``, ``confidence``,
        ``decomposer_id``, ``verifier_id``, and ``evidence`` — a list of
        ``(segment_id, rank, score, role)`` recording the candidate set the
        verdict was scoped to (A10).

        Replace-not-append: re-verifying an answer supersedes its verdicts
        rather than accumulating contradictory ones. The claim list is the
        deterministic function of one (answer, verifier) pair; two versions of
        it in the store would make "the verdict" ambiguous.
        """
        assert self._conn is not None
        with self._write_lock:
            now = datetime.now(timezone.utc).isoformat()
            self._conn.execute("DELETE FROM answer_claims WHERE answer_id = ?", (answer_id,))
            self._conn.execute(
                "DELETE FROM answer_claim_evidence WHERE answer_id = ?", (answer_id,)
            )
            self._conn.executemany(
                """
                INSERT INTO answer_claims
                    (answer_id, claim_index, claim_text, sentence_index, markers,
                     verdict, tier, confidence, decomposer_id, verifier_id, verified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        answer_id,
                        int(c["claim_index"]),
                        str(c["claim_text"]),
                        int(c.get("sentence_index", 0)),
                        ",".join(c.get("markers") or []),
                        str(c["verdict"]),
                        str(c.get("tier", "")),
                        c.get("confidence"),
                        str(c.get("decomposer_id", "")),
                        str(c.get("verifier_id", "")),
                        now,
                    )
                    for c in claims
                ],
            )
            evidence_rows = [
                (answer_id, int(c["claim_index"]), str(seg), int(rank), score, str(role))
                for c in claims
                for seg, rank, score, role in (c.get("evidence") or [])
            ]
            if evidence_rows:
                self._conn.executemany(
                    """
                    INSERT INTO answer_claim_evidence
                        (answer_id, claim_index, segment_id, rank, score, role)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    evidence_rows,
                )
            if not self._in_batch:
                self._conn.commit()

    def get_claim_verdicts(self, answer_id: str) -> list[dict[str, Any]]:
        """Return the Response Graph sidecar for one answer, with its evidence.

        Empty list when the answer has not been verified — deliberately not an
        error: an unverified answer is the normal state while verification is
        still running (verdicts arrive asynchronously, A8).
        """
        assert self._conn is not None
        with self._write_lock:
            claims = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT answer_id, claim_index, claim_text, sentence_index, markers, "
                    "verdict, tier, confidence, decomposer_id, verifier_id, verified_at "
                    "FROM answer_claims WHERE answer_id = ? ORDER BY claim_index",
                    (answer_id,),
                ).fetchall()
            ]
            if not claims:
                return []
            by_index: dict[int, list[dict[str, Any]]] = {}
            for r in self._conn.execute(
                "SELECT claim_index, segment_id, rank, score, role "
                "FROM answer_claim_evidence WHERE answer_id = ? ORDER BY claim_index, rank",
                (answer_id,),
            ).fetchall():
                by_index.setdefault(int(r["claim_index"]), []).append(dict(r))
            for c in claims:
                c["markers"] = [m for m in (c["markers"] or "").split(",") if m]
                c["evidence"] = by_index.get(int(c["claim_index"]), [])
            return claims

    def claim_verdict_counts_by_strategy(self) -> dict[str, dict[str, int]]:
        """Verdict counts grouped by the render strategy that produced them.

        Returns ``{strategy: {verdict: count}}``. The grouping is done in SQL
        rather than by the caller on purpose: the only aggregate this store
        will produce is a stratified one, so a pooled cross-strategy rate is
        not merely discouraged, it is not available here (A5 — see
        :func:`tp_vrg.output_verifier.grounding_telemetry`).

        Answers recorded before the strategy column, or by a path that does
        not know its strategy, group under ``"unattributed"`` — visible as a
        stratum rather than silently folded into another one.
        """
        assert self._conn is not None
        out: dict[str, dict[str, int]] = {}
        for row in self._conn.execute(
            """
            SELECT COALESCE(NULLIF(a.render_strategy, ''), 'unattributed') AS strategy,
                   c.verdict AS verdict,
                   COUNT(*)  AS n
            FROM answer_claims c
            JOIN answers a ON a.answer_id = c.answer_id
            GROUP BY strategy, verdict
            ORDER BY strategy, verdict
            """
        ).fetchall():
            out.setdefault(row["strategy"], {})[row["verdict"]] = int(row["n"])
        return out

    @_refused_when_read_only
    def delete_claim_verdicts(self, answer_id: str) -> int:
        """Drop one answer's sidecar. Returns the number of claim rows removed."""
        assert self._conn is not None
        with self._write_lock:
            cur = self._conn.execute(
                "DELETE FROM answer_claims WHERE answer_id = ?", (answer_id,)
            )
            removed = cur.rowcount
            self._conn.execute(
                "DELETE FROM answer_claim_evidence WHERE answer_id = ?", (answer_id,)
            )
            # The run record describes the execution that produced those verdicts;
            # leaving it behind would let a later receipt cite a decision rule for
            # claims that no longer exist.
            self._conn.execute(
                "DELETE FROM answer_verification_runs WHERE answer_id = ?", (answer_id,)
            )
            if not self._in_batch:
                self._conn.commit()
            return max(0, removed)

    def _ensure_removal_marks_schema(self) -> None:
        """The removal-mark table, created by the first delete that marks an
        answer (never at open: the open path must not grow a write)."""
        assert self._conn is not None
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS answer_removal_marks (
                mark_id     INTEGER PRIMARY KEY,
                answer_id   TEXT NOT NULL,
                grain       TEXT NOT NULL,
                claim_index INTEGER,
                verdict     TEXT,
                claim_text  TEXT,
                segment_ids TEXT NOT NULL,
                segment_count INTEGER NOT NULL,
                reason      TEXT NOT NULL,
                removed_at  TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_removal_marks_answer "
            "ON answer_removal_marks(answer_id)"
        )

    def _rows_naming_segments(self, sql: str, segment_ids: list[str]) -> list[Any]:
        """``sql`` with ``{placeholders}`` run over ``segment_ids`` in chunks
        (SQLite caps bound parameters)."""
        assert self._conn is not None
        rows: list[Any] = []
        for start in range(0, len(segment_ids), 500):
            chunk = segment_ids[start:start + 500]
            rows.extend(
                self._conn.execute(
                    sql.format(placeholders=",".join("?" for _ in chunk)), chunk
                ).fetchall()
            )
        return rows

    def _mark_answers_for_removed_segments(
        self,
        segment_ids: list[str],
        reason: str,
    ) -> int:
        """Record, per affected answer, what a delete is about to remove from
        under it. Returns the number of marks written.

        Runs BEFORE the purge that follows it (the citations and the whole
        verification run of every answer with a claim on a removed segment;
        ``_invalidate_verdicts_for_segments``), because that purge is what
        erases the evidence of what was there. The purge itself stays: the
        marks are an ADDITIVE record in their own table, keyed by answer, so a
        later re-verify (which rewrites the sidecar) leaves them in place.

        Two grains. ``claim``: each verified claim whose recorded candidate set
        included a removed segment, with its verdict at removal and, except
        under ``erasure``, its text (under erasure the text is derived from the
        erased source, so only the claim's index is kept). ``answer``: each
        answer whose citations included a removed segment, verified or not
        (claim grain exists only where a verification ran).

        Under ``erasure`` a mark keeps the COUNT of removed segments, never
        their ids: a segment id is a content address of the erased text. And
        an earlier mark on an affected answer loses its claim text too: an
        earlier delete purged the run that recorded which other segments a
        claim rested on, so its text may rest on what is erased now.
        """
        assert self._conn is not None
        if not segment_ids:
            return 0
        removed = sorted(set(segment_ids))
        claim_segments: dict[tuple[str, int], set[str]] = {}
        for row in self._rows_naming_segments(
            "SELECT answer_id, claim_index, segment_id FROM answer_claim_evidence "
            "WHERE segment_id IN ({placeholders})",
            removed,
        ):
            key = (str(row["answer_id"]), int(row["claim_index"]))
            claim_segments.setdefault(key, set()).add(str(row["segment_id"]))
        answer_segments: dict[str, set[str]] = {}
        for row in self._rows_naming_segments(
            "SELECT answer_id, segment_id FROM answer_citations "
            "WHERE segment_id IN ({placeholders})",
            removed,
        ):
            answer_segments.setdefault(str(row["answer_id"]), set()).add(
                str(row["segment_id"])
            )
        if not claim_segments and not answer_segments:
            return 0
        self._ensure_removal_marks_schema()
        erasure = reason == "erasure"
        if erasure:
            affected = sorted(set(answer_segments) | {a for a, _ in claim_segments})
            for start in range(0, len(affected), 500):
                chunk = affected[start:start + 500]
                placeholders = ",".join("?" for _ in chunk)
                self._conn.execute(
                    f"UPDATE answer_removal_marks SET claim_text = NULL "
                    f"WHERE answer_id IN ({placeholders})",
                    chunk,
                )
                self._conn.execute(
                    f"DELETE FROM answer_render_state WHERE answer_id IN ({placeholders})",
                    chunk,
                )

        def _segments(ids: set[str]) -> tuple[str, int]:
            return ("[]" if erasure else json.dumps(sorted(ids))), len(ids)

        removed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rows: list[tuple[Any, ...]] = []
        for answer_id in sorted(answer_segments):
            rows.append((
                answer_id, "answer", None, None, None,
                *_segments(answer_segments[answer_id]), reason, removed_at,
            ))
        for (answer_id, claim_index) in sorted(claim_segments):
            claim = self._conn.execute(
                "SELECT verdict, claim_text FROM answer_claims "
                "WHERE answer_id = ? AND claim_index = ?",
                (answer_id, claim_index),
            ).fetchone()
            verdict = None if claim is None else str(claim["verdict"])
            claim_text = (
                None if claim is None or reason == "erasure" else str(claim["claim_text"])
            )
            rows.append((
                answer_id, "claim", claim_index, verdict, claim_text,
                *_segments(claim_segments[(answer_id, claim_index)]),
                reason, removed_at,
            ))
        self._conn.executemany(
            "INSERT INTO answer_removal_marks (answer_id, grain, claim_index, "
            "verdict, claim_text, segment_ids, segment_count, reason, removed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        return len(rows)

    def get_removal_marks(self, answer_id: str) -> list[dict[str, Any]]:
        """The removal marks recorded for one answer, oldest first.

        No table means no delete has ever marked an answer in this store: that
        is an empty list by construction, not a swallowed error. The read
        never creates the table.
        """
        assert self._conn is not None
        with self._write_lock:
            present = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'answer_removal_marks'"
            ).fetchone()
            if present is None:
                return []
            return [
                {
                    "grain": row["grain"],
                    "claim_index": row["claim_index"],
                    "verdict": row["verdict"],
                    "claim_text": row["claim_text"],
                    "segment_ids": json.loads(row["segment_ids"]),
                    "segment_count": int(row["segment_count"]),
                    "reason": row["reason"],
                    "removed_at": row["removed_at"],
                }
                for row in self._conn.execute(
                    "SELECT grain, claim_index, verdict, claim_text, segment_ids, "
                    "segment_count, reason, removed_at FROM answer_removal_marks "
                    "WHERE answer_id = ? ORDER BY mark_id",
                    (answer_id,),
                ).fetchall()
            ]

    def get_removal_mark_watermark(self, answer_id: str) -> int:
        """Highest ``mark_id`` recorded for ``answer_id``, or 0 if none exist.

        Read-only: never creates ``answer_removal_marks``. Used by verification
        staleness checks to detect any delete/erasure mark written between
        reading citations and persisting the verdict sidecar.
        """
        assert self._conn is not None
        with self._write_lock:
            present = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'answer_removal_marks'"
            ).fetchone()
            if present is None:
                return 0
            row = self._conn.execute(
                "SELECT MAX(mark_id) FROM answer_removal_marks WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
            return int(row[0]) if row is not None and row[0] is not None else 0

    def get_verification_snapshot(self, answer_id: str) -> dict[str, Any] | None:
        """Atomically read an answer, its citations, and its removal watermark.

        Executed under ``self._write_lock`` so verification never sees a torn
        combination of pre-delete citations and post-delete answer state (or
        uncommitted cascade state from a concurrent worker thread).
        """
        assert self._conn is not None
        with self._write_lock:
            answer = self.get_answer(answer_id)
            if answer is None:
                return None
            return {
                "answer": answer,
                "citations": self.get_citations_for_answer(answer_id),
                "removal_watermark": self.get_removal_mark_watermark(answer_id),
            }

    def _forget_mentions_without_a_segment(self, source_id: str) -> int | None:
        """Delete ``source_id``'s mention-ledger rows whose segment it no longer
        owns. Returns the count, or None when this build has no mention ledger.

        A mention row anchors verbatim surface text in one ``(source_id, seq)``
        segment and references ``sources(source_id)``, so it must leave before
        the source row does (with foreign keys on, a cascade that deleted the
        source first raised and rolled the whole delete back) and with the
        segment whose text it quotes. Run after the cascade has removed or
        re-pointed the segments; a source losing all of them loses every row.
        """
        assert self._conn is not None
        present = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'mention_ledger'"
        ).fetchone()
        if present is None:
            return None
        before = self._conn.total_changes
        self._conn.execute(
            "DELETE FROM mention_ledger WHERE source_id = ? AND NOT EXISTS ("
            "SELECT 1 FROM source_segments AS ss "
            "WHERE ss.source_id = mention_ledger.source_id AND ss.seq = mention_ledger.seq)",
            (source_id,),
        )
        return self._conn.total_changes - before

    def _invalidate_verdicts_for_segments(self, segment_ids: list[str]) -> int:
        """Drop every verification run that depended on any deleted segment.

        A run is the receipt unit: it binds one decomposed response, one complete
        claim list, and one rule provenance record. Deleting only the affected
        claim used to leave a signable run that presented a two-claim response
        as if only the surviving positive claim had ever existed. Once any
        candidate evidence disappears, purge the whole execution and let a
        later verification rebuild it from the remaining citations.
        """
        assert self._conn is not None
        if not segment_ids:
            return 0
        placeholders = ",".join("?" for _ in segment_ids)
        affected_answers = [
            str(row["answer_id"])
            for row in self._conn.execute(
                f"SELECT DISTINCT answer_id FROM answer_claim_evidence "
                f"WHERE segment_id IN ({placeholders})",
                segment_ids,
            ).fetchall()
        ]
        removed = 0
        for answer_id in affected_answers:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM answer_claims WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
            removed += int(row["n"] if row is not None else 0)
            self._conn.execute(
                "DELETE FROM answer_claims WHERE answer_id = ?",
                (answer_id,),
            )
            self._conn.execute(
                "DELETE FROM answer_claim_evidence WHERE answer_id = ?",
                (answer_id,),
            )
            self._conn.execute(
                "DELETE FROM answer_verification_runs WHERE answer_id = ?",
                (answer_id,),
            )
        return removed

    # ----------------------------------------------------------------- read

    def get_answer(self, answer_id: str) -> dict[str, Any] | None:
        """Return the raw answer row, or None if missing."""
        assert self._conn is not None
        with self._write_lock:
            row = self._conn.execute(
                "SELECT answer_id, query_text, answered_at, model_label, user_id, "
                "response_text, response_recorded_at, render_strategy, "
                "render_pointers "
                "FROM answers WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
        if row is None:
            return None
        answer = dict(row)
        try:
            pointers = json.loads(answer["render_pointers"] or "[]")
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"answer {answer_id!r} has invalid render_pointers JSON"
            ) from exc
        if not isinstance(pointers, list) or any(
            not isinstance(pointer, dict) for pointer in pointers
        ):
            raise ValueError(
                f"answer {answer_id!r} has structurally invalid render_pointers"
            )
        answer["render_pointers"] = pointers
        return answer

    def get_citations_for_answer(self, answer_id: str) -> list[dict[str, Any]]:
        """Return the citation rows joined with segment + source data.

        LEFT JOIN on source_segments so that orphaned citations (segment_id
        that was never written to source_segments) still appear, with
        `source_label=None` and `text=None`. This handles pre-F16 content
        gracefully.
        """
        assert self._conn is not None
        with self._write_lock:
            rows = self._conn.execute(
                """
                SELECT
                    ac.cite_order         AS cite_order,
                    ac.segment_id         AS segment_id,
                    ac.evidence_snippet   AS evidence_snippet,
                    s.text                AS text,
                    s.seq                 AS seq,
                    s.source_id           AS source_id,
                    src.source_label      AS source_label,
                    src.source_uri        AS source_uri,
                    src.content_hash      AS content_hash,
                    (ovl.source_id IS NOT NULL) AS has_overlay
                FROM answer_citations ac
                LEFT JOIN source_segments s ON s.segment_id = ac.segment_id
                LEFT JOIN sources src       ON src.source_id = s.source_id
                LEFT JOIN source_resolution_overlay ovl ON ovl.source_id = s.source_id
                WHERE ac.answer_id = ?
                ORDER BY ac.cite_order
                """,
                (answer_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_answers(
        self,
        *,
        limit: int,
        before: str | None = None,
        only_user_id: str | None = None,
    ) -> dict[str, Any]:
        """One page of the stored answers, newest first (the Trust room's render list).

        Newest first is the store's insertion order: a keyset on the answers
        rowid. The cursor is never that rowid, which is a position across every
        caller's rows (a scoped caller could count the rows others recorded
        between its own) and restarts at ``clear_all`` (a stale one would page
        the new rows as older ones). ``next_before`` is the answer id of the
        page's last row; passed back as ``before``, it is resolved here to its
        position, within ``only_user_id``'s rows when that is given, and the
        page holds the rows older than it. A cursor that names no such row
        raises :class:`UnknownCursorError`, never an empty or misplaced page.
        With ``only_user_id`` the page holds only the rows recorded for that
        caller, and ``total`` counts only theirs.

        Every column is named, so a column added to ``answers`` later is never
        read here. The page carries flags and counts; the answer's own text and
        render plan stay with the per-answer routes.

        ``verification`` says what the signed claim check says: a run record,
        or claims stored before run records were kept (dated by the first
        claim, naming the tiers their verdicts name), as
        ``output_verifier.build_verification_trace`` reads them.

        Read-only: ``answer_removal_marks`` is read only when a delete has
        created it, and never created here. It raises on ``sqlite3.Error`` and
        on an unreadable verification record (``ValueError``), and never returns
        an empty page for a failure (INV-2b). An unreadable pointer list reads
        as ``pointer_count: None``, decided in the SQL rather than in an except.
        The statements are separate reads: a caller sharing the connection with
        a writer serialises against it (the HTTP route holds the app lock).
        """
        assert self._conn is not None
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError(f"limit must be a positive int, got {limit!r}")
        if before is not None and (not isinstance(before, str) or not before):
            raise ValueError(
                "before must be a next_before cursor (a non-empty answer id), "
                f"got {type(before).__name__}"
            )
        where: list[str] = []
        params: list[Any] = []
        if before is not None:
            if only_user_id is None:
                anchor = self._conn.execute(
                    "SELECT rowid FROM answers WHERE answer_id = ?", (before,)
                ).fetchone()
            else:
                anchor = self._conn.execute(
                    "SELECT rowid FROM answers WHERE answer_id = ? AND user_id = ?",
                    (before, only_user_id),
                ).fetchone()
            if anchor is None:
                # One message for "gone" and "not yours", and no echo of the
                # cursor: the refusal is not an oracle for other callers' rows.
                raise UnknownCursorError(
                    "the cursor names no answer this list can page from: the "
                    "store was cleared since, or the answer is not in this scope"
                )
            where.append("a.rowid < ?")
            params.append(int(anchor[0]))
        if only_user_id is not None:
            where.append("a.user_id = ?")
            params.append(only_user_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        # LIMIT limit + 1: the extra row only says whether an older page exists.
        fetched = self._conn.execute(
            "SELECT a.answer_id, a.query_text, a.answered_at, "
            "a.model_label, a.user_id, "
            "a.response_recorded_at IS NOT NULL AS has_response, "
            "CASE WHEN json_valid(a.render_pointers) THEN "
            "CASE WHEN json_type(a.render_pointers) = 'array' "
            "THEN json_array_length(a.render_pointers) END END AS pointer_count, "
            "(SELECT COUNT(*) FROM answer_citations c "
            "WHERE c.answer_id = a.answer_id) AS citation_count, "
            "v.verified_at AS verified_at, v.tiers_offered AS tiers_offered "
            "FROM answers a LEFT JOIN answer_verification_runs v "
            "ON v.answer_id = a.answer_id"
            + clause
            + " ORDER BY a.rowid DESC LIMIT ?",
            (*params, limit + 1),
        ).fetchall()
        more = len(fetched) > limit
        page = fetched[:limit]
        ids = [str(row["answer_id"]) for row in page]
        verdict_counts: dict[str, dict[str, int]] = {}
        first_claims: dict[str, tuple[Any, bool]] = {}
        removal_counts: dict[str, dict[str, int]] = {}
        if ids:
            # The chunked IN helper; the ids it binds here are answer ids.
            for row in self._rows_naming_segments(
                "SELECT answer_id, verdict, COUNT(*) AS n FROM answer_claims "
                "WHERE answer_id IN ({placeholders}) GROUP BY answer_id, verdict",
                ids,
            ):
                verdict_counts.setdefault(str(row["answer_id"]), {})[
                    str(row["verdict"])
                ] = int(row["n"])
            # Claims with no run record were written before run records were
            # kept, and nothing backfills one. The signed claim check counts
            # them as a verification that ran, dated by the first claim; read
            # them the same way, never as "not checked".
            claims_only = [
                str(row["answer_id"])
                for row in page
                if str(row["answer_id"]) in verdict_counts
            ]
            if claims_only:
                for row in self._rows_naming_segments(
                    "SELECT c.answer_id, c.verified_at, EXISTS (SELECT 1 FROM "
                    "answer_claims n WHERE n.answer_id = c.answer_id "
                    "AND n.tier = 'nli') AS nli_judged FROM answer_claims c "
                    "WHERE c.answer_id IN ({placeholders}) AND c.claim_index = "
                    "(SELECT MIN(m.claim_index) FROM answer_claims m "
                    "WHERE m.answer_id = c.answer_id)",
                    claims_only,
                ):
                    first_claims[str(row["answer_id"])] = (
                        row["verified_at"], bool(row["nli_judged"])
                    )
            marks_table = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'answer_removal_marks'"
            ).fetchone()
            if marks_table is not None:
                for row in self._rows_naming_segments(
                    "SELECT answer_id, reason, COUNT(*) AS n FROM answer_removal_marks "
                    "WHERE answer_id IN ({placeholders}) GROUP BY answer_id, reason",
                    ids,
                ):
                    removal_counts.setdefault(str(row["answer_id"]), {})[
                        str(row["reason"])
                    ] = int(row["n"])
        if only_user_id is None:
            total_row = self._conn.execute("SELECT COUNT(*) FROM answers").fetchone()
        else:
            total_row = self._conn.execute(
                "SELECT COUNT(*) FROM answers WHERE user_id = ?", (only_user_id,)
            ).fetchone()

        rows: list[dict[str, Any]] = []
        for row in page:
            answer_id = str(row["answer_id"])
            verification: dict[str, Any] | None = None
            if row["verified_at"] is not None:
                # No try: an unreadable run record raises, as get_verification_run does.
                tiers = json.loads(row["tiers_offered"] or "[]")
                if not isinstance(tiers, list):
                    raise ValueError(
                        f"answer {answer_id!r} has a structurally invalid "
                        "verification record (tiers_offered is not a list)"
                    )
                verification = {
                    "verified_at": row["verified_at"],
                    "tiers": verification_tiers_run(
                        ran=True, nli_judged=first_claims.get(answer_id, (None, False))[1],
                    ),
                    "tiers_offered": tiers,
                    "counts": verdict_counts.get(answer_id, {}),
                }
            elif answer_id in verdict_counts:
                # The trace's rule for claims with no run record: the quote
                # floor ran; embedding and entailment only if a stored claim
                # names the entailment tier. Pinned to agree with
                # build_verification_trace by tests/test_provenance_list_answers.py.
                first_verified_at, nli_judged = first_claims[answer_id]
                verification = {
                    "verified_at": first_verified_at,
                    "tiers": verification_tiers_run(ran=True, nli_judged=nli_judged),
                    "counts": verdict_counts[answer_id],
                }
            marks = removal_counts.get(answer_id)
            rows.append({
                "answer_id": answer_id,
                "query_text": row["query_text"],
                "answered_at": row["answered_at"],
                "model_label": row["model_label"],
                "user_id": row["user_id"],
                "has_response": bool(row["has_response"]),
                "citation_count": int(row["citation_count"]),
                "pointer_count": (
                    None if row["pointer_count"] is None else int(row["pointer_count"])
                ),
                "verification": verification,
                "evidence_removed": (
                    None
                    if not marks
                    else {"marks": sum(marks.values()), "reasons": sorted(marks)}
                ),
            })
        return {
            "rows": rows,
            "total": int(total_row[0]),
            "next_before": str(page[-1]["answer_id"]) if more else None,
        }

    # ----------------------------------------- reading-order fiber (F16+)

    def get_segment_context(
        self,
        passage_id: str,
        window: int = 1,
    ) -> list[dict[str, Any]]:
        """Return the passage's segment and its seq-neighbors from the same source.

        Uses passage_id == segment_id convention (F16 plan D9).
        One query finds the source_id + seq, a second fetches the window.
        Returns list of dicts with keys: segment_id, source_id, seq, text.
        Ordered by seq ascending. Empty list if passage_id has no segment.
        """
        assert self._conn is not None
        # Step 1: find this segment's source_id and seq
        anchor = self._conn.execute(
            "SELECT source_id, seq FROM source_segments WHERE segment_id = ?",
            (passage_id,),
        ).fetchone()
        if anchor is None:
            return []
        source_id, seq = anchor["source_id"], anchor["seq"]

        # Step 2: fetch the window
        rows = self._conn.execute(
            """
            SELECT segment_id, source_id, seq, text
            FROM source_segments
            WHERE source_id = ? AND seq BETWEEN ? AND ?
            ORDER BY seq
            """,
            (source_id, seq - window, seq + window),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_segment_context_batch(
        self,
        passage_ids: list[str],
        window: int = 1,
    ) -> dict[str, list[dict[str, Any]]]:
        """Batched get_segment_context (perf audit A4).

        One anchor-resolve query for all *passage_ids*, then one window query
        per DISTINCT source document (a seq range spanning that source's
        anchors, sliced per anchor in Python) — instead of 2 queries per
        passage. Per-anchor output is identical to get_segment_context: same
        rows, seq-ascending; ids without a segment map to [].
        """
        assert self._conn is not None
        ids = [str(pid) for pid in passage_ids if pid]
        out: dict[str, list[dict[str, Any]]] = {pid: [] for pid in ids}
        if not ids:
            return out

        anchors: dict[str, tuple[str, int]] = {}
        uniq = list(dict.fromkeys(ids))
        chunk_size = 500
        for i in range(0, len(uniq), chunk_size):
            chunk = uniq[i : i + chunk_size]
            rows = self._conn.execute(
                "SELECT segment_id, source_id, seq FROM source_segments "
                f"WHERE segment_id IN ({','.join('?' * len(chunk))})",
                chunk,
            ).fetchall()
            for r in rows:
                anchors[r["segment_id"]] = (r["source_id"], int(r["seq"]))

        by_source: dict[str, list[int]] = {}
        for sid, seq in anchors.values():
            by_source.setdefault(sid, []).append(seq)

        source_rows: dict[str, list[dict[str, Any]]] = {}
        for sid, seqs in by_source.items():
            rows = self._conn.execute(
                """
                SELECT segment_id, source_id, seq, text
                FROM source_segments
                WHERE source_id = ? AND seq BETWEEN ? AND ?
                ORDER BY seq
                """,
                (sid, min(seqs) - window, max(seqs) + window),
            ).fetchall()
            source_rows[sid] = [dict(r) for r in rows]

        for pid in ids:
            anchor = anchors.get(pid)
            if anchor is None:
                continue
            sid, seq = anchor
            lo, hi = seq - window, seq + window
            out[pid] = [r for r in source_rows.get(sid, []) if lo <= r["seq"] <= hi]
        return out

    def get_segments_for_source(
        self,
        source_id: str,
    ) -> list[dict[str, Any]]:
        """Return all segments for a source, ordered by seq.

        Used for document-scope queries ("summarize this entire document").
        """
        assert self._conn is not None
        rows = self._conn.execute(
            """
            SELECT s.segment_id, o.source_id, s.seq, s.text
            FROM source_segments s
            JOIN segment_sources o ON o.segment_id = s.segment_id
            WHERE o.source_id = ?
            ORDER BY s.seq
            """,
            (source_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def find_segment_by_heading(
        self,
        source_id: str,
        heading_text: str,
    ) -> dict[str, Any] | None:
        """Find the segment that contains a section heading matching heading_text.

        Used for section-reference resolution: when the rendered context
        mentions "Schedule A" or "Exhibit B", find the segment that IS
        that section heading within the same source document.

        Prioritizes bold headings (**Schedule A**) and standalone headings
        (# Schedule A) over inline mentions. Falls back to the LAST match
        by seq (section headings tend to appear after inline references).
        """
        assert self._conn is not None
        # Skip session-level passages (seq=0) — they contain the full document
        # text and will match any heading. We want the CHUNK that contains
        # the heading, not the full-text passage.
        seq_filter = "AND seq > 0"

        # First try: bold heading (**heading_text**)
        rows = self._conn.execute(
            f"""
            SELECT s.segment_id, o.source_id, s.seq, s.text
            FROM source_segments s
            JOIN segment_sources o ON o.segment_id = s.segment_id
            WHERE o.source_id = ? AND s.text LIKE ? {seq_filter}
            ORDER BY s.seq DESC
            LIMIT 1
            """,
            (source_id, f"%**{heading_text}**%"),
        ).fetchall()
        if rows:
            return dict(rows[0])

        # Second try: markdown heading (# heading_text)
        rows = self._conn.execute(
            f"""
            SELECT s.segment_id, o.source_id, s.seq, s.text
            FROM source_segments s
            JOIN segment_sources o ON o.segment_id = s.segment_id
            WHERE o.source_id = ? AND s.text LIKE ? {seq_filter}
            ORDER BY s.seq DESC
            LIMIT 1
            """,
            (source_id, f"%# {heading_text}%"),
        ).fetchall()
        if rows:
            return dict(rows[0])

        # Fallback: last mention by seq (section headings come after references)
        rows = self._conn.execute(
            f"""
            SELECT s.segment_id, o.source_id, s.seq, s.text
            FROM source_segments s
            JOIN segment_sources o ON o.segment_id = s.segment_id
            WHERE o.source_id = ? AND s.text LIKE ? {seq_filter}
            ORDER BY s.seq DESC
            LIMIT 1
            """,
            (source_id, f"%{heading_text}%"),
        ).fetchall()
        if not rows:
            return None
        return dict(rows[0])

    def get_source_id_for_segment(
        self,
        segment_id: str,
    ) -> str | None:
        """Return the source_id for a given segment_id, or None."""
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT source_id FROM source_segments WHERE segment_id = ?",
            (segment_id,),
        ).fetchone()
        return row["source_id"] if row else None

    def source_label(self, source_id: str) -> str | None:
        """The label a source was recorded under, or None if there is no row."""
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT source_label FROM sources WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        return None if row is None else str(row["source_label"])

    def source_exists(self, source_id: str) -> bool:
        """Return True if the provenance store has a source row."""
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT 1 FROM sources WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        return row is not None

    @_refused_when_read_only
    def delete_source_cascade(self, source_id: str, *, reason: str) -> dict[str, Any]:
        """Delete a source and only the final-owner segments it owns.

        ``reason`` is one of :data:`DELETION_REASONS` and is required: every
        internal caller states why. It is validated before anything is touched.

        If the caller already opened a provenance batch, this method leaves
        commit/rollback to that caller. Otherwise it wraps itself in a batch.
        """
        validate_deletion_reason(reason)
        assert self._conn is not None
        with self._write_lock:
            owns_batch = not self._in_batch
            if owns_batch:
                self.begin_batch()
            try:
                segment_rows = self._conn.execute(
                    "SELECT segment_id FROM segment_sources WHERE source_id = ? "
                    "UNION SELECT segment_id FROM source_segments WHERE source_id = ?",
                    (source_id, source_id),
                ).fetchall()
                segment_ids = [row["segment_id"] for row in segment_rows]
                owner_counts = {
                    segment_id: int(count)
                    for segment_id, count in self._conn.execute(
                        "SELECT segment_id, COUNT(*) FROM segment_sources "
                        f"WHERE segment_id IN ({','.join('?' for _ in segment_ids)}) "
                        "GROUP BY segment_id",
                        segment_ids,
                    ).fetchall()
                } if segment_ids else {}
                exclusive_segment_ids = [
                    segment_id
                    for segment_id in segment_ids
                    if owner_counts.get(segment_id, 0) <= 1
                ]
                shared_segment_ids = [
                    segment_id
                    for segment_id in segment_ids
                    if owner_counts.get(segment_id, 0) > 1
                ]

                self._conn.execute(
                    "DELETE FROM segment_sources WHERE source_id = ?",
                    (source_id,),
                )
                for segment_id in shared_segment_ids:
                    remaining = self._conn.execute(
                        "SELECT source_id FROM segment_sources "
                        "WHERE segment_id = ? ORDER BY source_id LIMIT 1",
                        (segment_id,),
                    ).fetchone()
                    if remaining is None:
                        raise RuntimeError(
                            "segment ownership inconsistency: shared segment has no remaining owner"
                        )
                    self._conn.execute(
                        "UPDATE source_segments SET source_id = ? WHERE segment_id = ?",
                        (remaining["source_id"], segment_id),
                    )

                citations_removed = 0
                verdicts_removed = 0
                marks_written = 0
                if exclusive_segment_ids:
                    # Marks before anything is purged: what the purge erases is the
                    # evidence of what the answers rested on.
                    marks_written = self._mark_answers_for_removed_segments(
                        exclusive_segment_ids, reason
                    )
                    # Verdicts first: they name the segments as their candidate
                    # set, so they must die with the evidence, not after it.
                    verdicts_removed = self._invalidate_verdicts_for_segments(
                        exclusive_segment_ids
                    )
                    for segment_id in exclusive_segment_ids:
                        before = self._conn.total_changes
                        self._conn.execute(
                            "DELETE FROM answer_citations WHERE segment_id = ?",
                            (segment_id,),
                        )
                        citations_removed += self._conn.total_changes - before

                before = self._conn.total_changes
                for segment_id in exclusive_segment_ids:
                    self._conn.execute(
                        "DELETE FROM source_segments WHERE segment_id = ?",
                        (segment_id,),
                    )
                segments_removed = self._conn.total_changes - before

                mentions_removed = self._forget_mentions_without_a_segment(source_id)

                before = self._conn.total_changes
                self._conn.execute(
                    "DELETE FROM source_resolution_overlay WHERE source_id = ?",
                    (source_id,),
                )
                overlays_removed = self._conn.total_changes - before

                before = self._conn.total_changes
                self._conn.execute(
                    "DELETE FROM sources WHERE source_id = ?",
                    (source_id,),
                )
                sources_removed = self._conn.total_changes - before

                if owns_batch:
                    self.commit_batch()
                return {
                    "sources_removed": int(sources_removed),
                    "segments_removed": int(segments_removed),
                    "citations_removed": int(citations_removed),
                    "overlays_removed": int(overlays_removed),
                    "claim_verdicts_removed": int(verdicts_removed),
                    "mentions_removed": mentions_removed,
                    "answer_removal_marks_written": int(marks_written),
                    "deletion_reason": reason,
                }
            except Exception:
                if owns_batch:
                    self.rollback_batch()
                raise

    @_refused_when_read_only
    def delete_asset_cascade(
        self,
        source_id: str,
        segment_ids: list[str],
        *,
        reason: str,
    ) -> dict[str, Any]:
        """Delete one asset's provenance footprint without erasing siblings.

        Asset identity lives in graph.db; provenance.db is source/segment
        keyed. The graph owner therefore supplies the exact member segment
        IDs plus the asset row's ``provenance_source_id``. Citations and those
        segments are always removed. The source-level resolution overlay and
        source row are removed only when no segments remain for that source,
        preserving another asset that shares it.

        If the caller already opened a provenance batch, commit/rollback stays
        with that caller so the graph and provenance deletes can be staged
        together.

        ``reason`` is one of :data:`DELETION_REASONS` and is required; it is
        validated before anything is touched.
        """
        validate_deletion_reason(reason)
        assert self._conn is not None
        source_id = (source_id or "").strip()
        if not source_id:
            raise ValueError("source_id is required for asset provenance deletion")
        unique_segment_ids = list(dict.fromkeys(segment_ids))
        with self._write_lock:
            owns_batch = not self._in_batch
            if owns_batch:
                self.begin_batch()
            try:
                citations_removed = 0
                segments_removed = 0
                verdicts_removed = 0
                # The segments this cascade will remove: owned by this source and
                # by no other (the loop below removes exactly these). Marked once,
                # before any of them is purged.
                removable = [
                    segment_id
                    for segment_id in unique_segment_ids
                    if self._conn.execute(
                        "SELECT 1 FROM segment_sources "
                        "WHERE source_id = ? AND segment_id = ?",
                        (source_id, segment_id),
                    ).fetchone() is not None
                    and int(self._conn.execute(
                        "SELECT COUNT(*) FROM segment_sources WHERE segment_id = ?",
                        (segment_id,),
                    ).fetchone()[0]) == 1
                ]
                marks_written = self._mark_answers_for_removed_segments(removable, reason)
                for segment_id in unique_segment_ids:
                    owned = self._conn.execute(
                        "SELECT 1 FROM segment_sources "
                        "WHERE source_id = ? AND segment_id = ?",
                        (source_id, segment_id),
                    ).fetchone()
                    if owned is None:
                        continue
                    self._conn.execute(
                        "DELETE FROM segment_sources WHERE source_id = ? AND segment_id = ?",
                        (source_id, segment_id),
                    )
                    remaining_owner = self._conn.execute(
                        "SELECT source_id FROM segment_sources "
                        "WHERE segment_id = ? ORDER BY source_id LIMIT 1",
                        (segment_id,),
                    ).fetchone()
                    if remaining_owner is not None:
                        self._conn.execute(
                            "UPDATE source_segments SET source_id = ? WHERE segment_id = ?",
                            (remaining_owner["source_id"], segment_id),
                        )
                        continue
                    # Verdicts scoped to this segment go with it (see
                    # _invalidate_verdicts_for_segments — a verdict about deleted
                    # evidence asserts a grounding nobody can re-derive).
                    verdicts_removed += self._invalidate_verdicts_for_segments([segment_id])
                    before = self._conn.total_changes
                    self._conn.execute(
                        "DELETE FROM answer_citations WHERE segment_id = ?",
                        (segment_id,),
                    )
                    citations_removed += self._conn.total_changes - before

                    before = self._conn.total_changes
                    self._conn.execute(
                        "DELETE FROM source_segments WHERE segment_id = ?",
                        (segment_id,),
                    )
                    segments_removed += self._conn.total_changes - before

                mentions_removed = self._forget_mentions_without_a_segment(source_id)

                remaining = int(
                    self._conn.execute(
                        "SELECT COUNT(*) FROM segment_sources WHERE source_id = ?",
                        (source_id,),
                    ).fetchone()[0]
                )
                overlays_removed = 0
                sources_removed = 0
                if remaining == 0:
                    before = self._conn.total_changes
                    self._conn.execute(
                        "DELETE FROM source_resolution_overlay WHERE source_id = ?",
                        (source_id,),
                    )
                    overlays_removed = self._conn.total_changes - before

                    before = self._conn.total_changes
                    self._conn.execute(
                        "DELETE FROM sources WHERE source_id = ?",
                        (source_id,),
                    )
                    sources_removed = self._conn.total_changes - before

                if owns_batch:
                    self.commit_batch()
                return {
                    "sources_removed": int(sources_removed),
                    "segments_removed": int(segments_removed),
                    "citations_removed": int(citations_removed),
                    "overlays_removed": int(overlays_removed),
                    "claim_verdicts_removed": int(verdicts_removed),
                    "segments_remaining": remaining,
                    "mentions_removed": mentions_removed,
                    "answer_removal_marks_written": int(marks_written),
                    "deletion_reason": reason,
                }
            except Exception:
                if owns_batch:
                    self.rollback_batch()
                raise

    # ------------------------------------------------------- transactions

    @_refused_when_read_only
    def begin_batch(self) -> None:
        """Enter batch mode. All subsequent writes are deferred until commit_batch."""
        assert self._conn is not None
        self._write_lock.acquire()
        was_in_batch = self._in_batch
        try:
            self._conn.execute("BEGIN")
            self._in_batch = True
        except BaseException:
            self._in_batch = was_in_batch
            self._write_lock.release()
            raise

    def commit_batch(self) -> None:
        """Commit the current batch. Safe to call outside batch mode (no-op)."""
        assert self._conn is not None
        with self._write_lock:
            if self._in_batch:
                try:
                    self._conn.commit()
                finally:
                    self._in_batch = False
                    self._write_lock.release()

    def rollback_batch(self) -> None:
        """Roll back the current batch. Safe to call outside batch mode (no-op)."""
        assert self._conn is not None
        with self._write_lock:
            if self._in_batch:
                try:
                    self._conn.rollback()
                finally:
                    self._in_batch = False
                    self._write_lock.release()

    # ---------------------------------------------------------- management

    @_refused_when_read_only
    def clear_all(self) -> None:
        """Delete all rows from all tables. Used by tp_vrg_clear.

        Preserves schema and metadata. All deletions commit or roll back
        together, with foreign keys enforced. An existing batch is committed
        first, retaining the management operation's batch-ending behavior.
        """
        assert self._conn is not None
        with self._write_lock:
            was_in_batch = self._in_batch
            if was_in_batch:
                self.commit_batch()
            self._conn.execute("PRAGMA foreign_keys=ON")
            if self._conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise sqlite3.IntegrityError("clear_all requires foreign_keys=ON")
            with self._conn:
                # executescript would commit before running the deletes. Use
                # individual statements in one explicit transaction instead.
                self._conn.execute("BEGIN")
                present = {
                    row[0] for row in self._conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                # Children precede parents, including logical relationships
                # without SQL FKs (evidence/citations -> segments, claims ->
                # answers). Mentions also bind segment text through triggers.
                for table in (
                    "answer_claim_evidence", "answer_claims",
                    "answer_verification_runs", "answer_citations",
                    "answer_render_state", "answer_removal_marks", "answers",
                    "mention_ledger", "source_resolution_overlay",
                    "segment_sources", "write_actor_events",
                    "source_segments", "sources",
                ):
                    # Removal marks are lazy; the public SDK omits mentions.
                    if table in {"answer_removal_marks", "mention_ledger"} and table not in present:
                        continue
                    self._conn.execute(f"DELETE FROM {table}")

    def close(self) -> None:
        """Close the underlying SQLite connection. Idempotent."""
        with self._write_lock:
            if self._conn is not None:
                was_in_batch = self._in_batch
                try:
                    if was_in_batch:
                        self._conn.rollback()
                except sqlite3.Error:
                    pass
                self._conn.close()
                self._conn = None
                self._in_batch = False
                if was_in_batch:
                    try:
                        self._write_lock.release()
                    except RuntimeError:
                        pass

    def health_check(self) -> dict[str, Any]:
        """Return a small diagnostic summary for tp_vrg_health."""
        assert self._conn is not None
        counts: dict[str, int] = {}
        for table in ("sources", "source_segments", "answers", "answer_citations"):
            row = self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            counts[table] = row[0] if row else 0
        version_row = self._conn.execute(
            "SELECT value FROM provenance_meta WHERE key = 'schema_version'"
        ).fetchone()
        integrity_row = self._conn.execute("PRAGMA integrity_check").fetchone()
        return {
            "sources": counts["sources"],
            "segments": counts["source_segments"],
            "answers": counts["answers"],
            "citations": counts["answer_citations"],
            "schema_version": version_row[0] if version_row else None,
            "integrity": integrity_row[0] if integrity_row else "unknown",
            "path": str(self._path),
        }


# Moved from output_verifier (INV-8: the public SDK ships this module, not that one).
def verification_tiers_run(*, ran: bool, nli_judged: bool, is_abstention: bool = False) -> list[str]:
    """Derive executed tiers from persisted verdicts, never offered capabilities."""
    if is_abstention or not ran:
        return []
    return ["quote_floor", "embedding", "nli"] if nli_judged else ["quote_floor"]

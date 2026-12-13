"""Offline cross-run routing scorecard. No model calls or inferred prices.

Each non-demo report directory is one run. Input is the dashboard's
by_archetype_runner ledger: outcomes belong to builders, spend to its runner.
First-pass rates and average rounds use reviewed items, as in the dashboard;
acceptance rates and finding densities use attempted items (including releases).
Unknown tokens remain None unless at least one observation is available; sums
are explicitly partial, and currencies are never converted or combined.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from swarm_factory.pilot_adapters import normalize_effort


def _number(row, key, default=None):
    val = row.get(key, default)
    if val is not None and (isinstance(val, bool) or not isinstance(val, (int, float))
                            or not math.isfinite(val) or val < 0):
        raise ValueError(f"invalid_routing_metric: {key}")
    return val


def _count(row, key, default=0):
    val = _number(row, key, default)
    if val is None or int(val) != val:
        raise ValueError(f"invalid_routing_count: {key}")
    return int(val)


def rollup(reports_dir="runs/reports"):
    """Aggregate dashboard rollups, failing loudly on malformed reports.

    Older reports without effort use default. Older rounded review averages
    are weighted by reviewed count; new reports supply exact total rounds.
    Disclosure-safe reports are excluded even if saved outside a *-demo dir.
    """
    root = Path(reports_dir)
    if not root.is_dir():
        raise ValueError(f"reports_directory_not_found: {root}")
    groups = {}
    sources = []
    for path in sorted(root.glob("*/run-metrics.json")):
        if path.parent.name.endswith("-demo"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError(f"invalid_run_metrics: {path}")
        if doc.get("disclosure_safe"):
            continue
        rows = doc.get("by_archetype_runner")
        if not isinstance(rows, list):
            raise ValueError(f"missing_routing_rollups: {path}")
        sources.append(path.parent.name)
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"invalid_routing_row: {path}")
            labels = tuple(row.get(k) for k in ("archetype", "runner", "model"))
            if any(not isinstance(v, str) or not v.strip() for v in labels):
                raise ValueError(f"invalid_routing_identity: {path}")
            key = (*labels, normalize_effort(row.get("effort")))
            if key in seen:
                raise ValueError(f"duplicate_routing_tuple: {path}: {key}")
            seen.add(key)
            attempted = _count(row, "attempted_items", row.get("items", 0))
            accepted = _count(row, "accepted")
            reviewed = _count(row, "reviewed")
            first = _count(row, "first_pass_accepts")
            if accepted > attempted or reviewed > attempted or first > reviewed:
                raise ValueError(f"inconsistent_routing_counts: {path}")
            avg = _number(row, "avg_review_rounds")
            rounds = _number(row, "total_review_rounds")
            if rounds is None and reviewed:
                if avg is None:
                    raise ValueError(f"missing_review_rounds: {path}")
                rounds = avg * reviewed
            bucket = groups.setdefault(key, {
                "archetype": key[0], "runner": key[1], "model": key[2], "effort": key[3],
                "runs_seen": 0, "items_attempted": 0, "items_accepted": 0,
                "items_reviewed": 0, "first_pass_accepts": 0, "total_review_rounds": 0,
                "important_findings": 0, "nit_findings": 0,
                "total_tokens": None, "total_api_cost_by_currency": {},
                "tokens_reporting_runs": 0, "api_cost_reporting_runs": 0,
            })
            bucket["runs_seen"] += 1
            for name, val in (("items_attempted", attempted), ("items_accepted", accepted),
                              ("items_reviewed", reviewed), ("first_pass_accepts", first),
                              ("total_review_rounds", rounds or 0)):
                bucket[name] += val
            for name in ("important_findings", "nit_findings"):
                bucket[name] += _count(row, name)
            tokens = _number(row, "tokens")
            if tokens is not None:
                bucket["total_tokens"] = (bucket["total_tokens"] or 0) + tokens
                bucket["tokens_reporting_runs"] += 1
            cost = _number(row, "api_cost")
            if cost is not None:
                currency = row.get("currency")
                if not isinstance(currency, str) or not currency.strip():
                    raise ValueError(f"cost_without_currency: {path}")
                currency = currency.strip().upper()
                costs = bucket["total_api_cost_by_currency"]
                costs[currency] = costs.get(currency, 0) + cost
                bucket["api_cost_reporting_runs"] += 1
    rows = []
    for key in sorted(groups):
        row = groups[key]
        n, reviewed = row["items_attempted"], row["items_reviewed"]
        row.update(
            acceptance_rate=row["items_accepted"] / n if n else None,
            first_pass_rate=row["first_pass_accepts"] / reviewed if reviewed else None,
            avg_review_rounds=row["total_review_rounds"] / reviewed if reviewed else None,
            important_per_item=row["important_findings"] / n if n else None,
            confidence="insufficient_data" if n < 3 else "directional" if n < 8 else "established",
            totals_are_partial=True,
        )
        rows.append(row)
    return {"schema_version": "pilot-model-routing/1", "runs_seen": len(sources),
            "sources": sources, "by_archetype_runner": rows}


def recommend(reports_dir, archetype):
    """Rank observed tuples lexicographically; never suppress small samples."""
    rows = [r for r in rollup(reports_dir)["by_archetype_runner"]
            if r["archetype"] == archetype and r["items_attempted"] > 0]
    return sorted(rows, key=lambda r: (
        -r["acceptance_rate"], r["important_per_item"],
        -(r["first_pass_rate"] if r["first_pass_rate"] is not None else -1),
        -r["items_attempted"], r["runner"], r["model"], r["effort"],
    ))


def _cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def markdown(rows):
    """Concise scorecard with sample sizes alongside every recommendation."""
    lines = ["# Model routing scorecard", "",
             "Observed outcomes only. n = attempted items; n < 3 is insufficient data.",
             "First-pass and average rounds use reviewed items. Token/cost totals are partial known sums.", "",
             "| Archetype | Runner | Model | Effort | n | Accepted | First-pass | Important/item | Confidence |",
             "|---|---|---|---|---:|---:|---:|---:|---|"]
    def rate(val):
        return f"{val:.1%}" if val is not None else "unrecorded"
    for r in rows:
        density = f"{r['important_per_item']:.3f}" if r["important_per_item"] is not None else "unrecorded"
        cells = [r["archetype"], r["runner"], r["model"], r["effort"],
                 r["items_attempted"], rate(r["acceptance_rate"]), rate(r["first_pass_rate"]),
                 density, r["confidence"]]
        lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    if not rows:
        lines.extend(["", "No observed attempts for this selection."])
    return "\n".join(lines) + "\n"


def _write(path, content):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scorecard = commands.add_parser("rollup")
    scorecard.add_argument("--reports-dir", default="runs/reports")
    scorecard.add_argument("--json-out")
    scorecard.add_argument("--markdown-out")
    ranking = commands.add_parser("recommend")
    ranking.add_argument("--reports-dir", default="runs/reports")
    ranking.add_argument("--archetype", required=True)
    args = parser.parse_args(argv)
    if args.command == "recommend":
        print(markdown(recommend(args.reports_dir, args.archetype)), end="")
    else:
        result = rollup(args.reports_dir)
        encoded = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.json_out:
            _write(args.json_out, encoded)
        if args.markdown_out:
            _write(args.markdown_out, markdown(result["by_archetype_runner"]))
        if not args.json_out and not args.markdown_out:
            print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Tests for the context-budget, durability-staleness, link, and SSOT-metric linter.

Each test names the failure mode it prevents: always-on instruction bloat,
stale docs hiding behind timeless references, broken relative/wikilinks,
copied-metric drift, and malformed configs silently passing.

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
CHECKER_PATH = PRIMITIVES / "agent-harness" / "tools" / "doc_budget_check.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("primitive_doc_budget_check", CHECKER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["primitive_doc_budget_check"] = mod
    spec.loader.exec_module(mod)
    return mod


dbc = _load_checker()


def _write_tree(root: Path, files: dict[str, str]) -> Path:
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    return root


# ── always-on context budget ────────────────────────────────────────────────


def test_always_on_budget_passes_under_cap_and_fails_over_cap(tmp_path: Path):
    _write_tree(tmp_path, {"FOCUS.md": "a" * 60, "rules/core.md": "b" * 50})
    cfg_ok = {"always_on_budget": {"max_bytes": 120, "files": ["FOCUS.md", "rules/*.md"]}}
    assert dbc.run_checks(tmp_path, cfg_ok) == []

    cfg_over = {"always_on_budget": {"max_bytes": 100, "files": ["FOCUS.md", "rules/*.md"]}}
    findings = dbc.run_checks(tmp_path, cfg_over)
    assert len(findings) == 1
    assert findings[0].check == "always_on_budget"
    assert findings[0].severity == "error"
    assert "over by 10 B" in findings[0].message


def test_always_on_budget_warns_above_warn_bytes(tmp_path: Path):
    _write_tree(tmp_path, {"FOCUS.md": "x" * 90})
    cfg = {"always_on_budget": {"max_bytes": 100, "warn_bytes": 80, "files": ["FOCUS.md"]}}
    findings = dbc.run_checks(tmp_path, cfg)
    assert len(findings) == 1
    assert findings[0].severity == "warning"


def test_always_on_budget_measures_crlf_and_lf_identically(tmp_path: Path):
    lf_dir = tmp_path / "lf"
    crlf_dir = tmp_path / "crlf"
    lf_dir.mkdir()
    crlf_dir.mkdir()
    (lf_dir / "FOCUS.md").write_bytes(b"line 1\nline 2\nline 3\n")
    (crlf_dir / "FOCUS.md").write_bytes(b"line 1\r\nline 2\r\nline 3\r\n")
    cfg = {"always_on_budget": {"max_bytes": 21, "files": ["FOCUS.md"]}}
    assert dbc.run_checks(lf_dir, cfg) == []
    assert dbc.run_checks(crlf_dir, cfg) == []


def test_missing_declared_always_on_file_fails_loudly(tmp_path: Path):
    cfg = {"always_on_budget": {"max_bytes": 1000, "files": ["MISSING.md"]}}
    findings = dbc.run_checks(tmp_path, cfg)
    assert len(findings) == 1
    assert findings[0].severity == "error"
    assert "matched nothing" in findings[0].message


# ── per-folder durability staleness clocks ──────────────────────────────────


def test_staleness_flags_overdue_files_and_exempts_stable_and_archived(tmp_path: Path):
    _write_tree(
        tmp_path,
        {
            "docs/plans/stale.md": "---\nlast_reviewed: 2026-11-01\n---\n# Old plan\n",
            "docs/plans/fresh.md": "---\nlast_reviewed: 2026-11-25\n---\n# Fresh plan\n",
            "docs/plans/stable.md": "---\ndurability: stable\nlast_reviewed: 2020-01-01\n---\n# Reference\n",
            "docs/plans/archived.md": "---\nstatus: archived\nlast_reviewed: 2020-01-01\n---\n# Retired\n",
        },
    )
    cfg = {"staleness_rules": [{"glob": "docs/plans/*.md", "max_age_days": 14}]}
    findings = dbc.run_checks(tmp_path, cfg, today=dt.date(2026, 11, 30))
    assert [f.path for f in findings] == ["docs/plans/stale.md"]
    assert "29d ago" in findings[0].message


def test_staleness_prefers_frontmatter_last_reviewed_over_mtime(tmp_path: Path):
    p = tmp_path / "docs" / "design" / "note.md"
    p.parent.mkdir(parents=True)
    p.write_text("---\nlast_reviewed: 2026-01-01\n---\nBody\n", encoding="utf-8")
    # File was just written (mtime = today), yet frontmatter declares it overdue.
    cfg = {"staleness_rules": [{"glob": "docs/design/*.md", "max_age_days": 90}]}
    findings = dbc.run_checks(tmp_path, cfg, today=dt.date(2026, 11, 30))
    assert len(findings) == 1
    assert "via frontmatter" in findings[0].message


def test_staleness_rejects_unparseable_frontmatter_date(tmp_path: Path):
    _write_tree(tmp_path, {"docs/plans/bad.md": "---\nlast_reviewed: sometime-in-july\n---\nBody\n"})
    cfg = {"staleness_rules": [{"glob": "docs/plans/*.md", "max_age_days": 14}]}
    findings = dbc.run_checks(tmp_path, cfg, today=dt.date(2026, 11, 30))
    assert len(findings) == 1
    assert "unparseable frontmatter date" in findings[0].message


# ── broken internal links ───────────────────────────────────────────────────


def test_links_pass_on_valid_relative_and_wikilinks_and_ignore_code_fences(tmp_path: Path):
    _write_tree(
        tmp_path,
        {
            "README.md": (
                "See [guide](docs/guide.md#intro) and [[guide|the guide]].\n"
                "External: [site](https://example.com) and inline `[dead](nope.md)`.\n"
                "```markdown\n"
                "Broken inside fence: [ignored](missing.md) and [[also-missing]]\n"
                "```\n"
            ),
            "docs/guide.md": "# Guide\nBack to [root](../README.md).\n",
        },
    )
    cfg = {"check_links": {"globs": ["*.md", "docs/**/*.md"]}}
    assert dbc.run_checks(tmp_path, cfg) == []


def test_links_catch_broken_relative_markdown_and_wikilinks(tmp_path: Path):
    _write_tree(
        tmp_path,
        {
            "README.md": "Line 1\nBroken [doc](docs/ghost.md#sec)\nBroken [[no-such-page|alias]]\n",
        },
    )
    cfg = {"check_links": {"globs": ["*.md"]}}
    findings = dbc.run_checks(tmp_path, cfg)
    assert len(findings) == 2
    assert findings[0].lineno == 2 and "docs/ghost.md" in findings[0].message
    assert findings[1].lineno == 3 and "[[no-such-page]]" in findings[1].message


def test_links_ignore_template_placeholders(tmp_path: Path):
    _write_tree(tmp_path, {"template.md": "See [next](docs/{{slug}}.md) and [[{{target}}]].\n"})
    cfg = {"check_links": {"globs": ["*.md"]}}
    assert dbc.run_checks(tmp_path, cfg) == []


# ── declared SSOT metric drift ──────────────────────────────────────────────


def test_ssot_metric_passes_when_docs_match_canon_and_catches_drift(tmp_path: Path):
    _write_tree(
        tmp_path,
        {
            "memory.md": "Canonical test count: 42 passing\n",
            "README.md": "Suite status: 42 passing tests.\n",
            "docs/status.md": "Currently at 19 passing tests.\n",
        },
    )
    cfg = {
        "ssot_metrics": [
            {
                "name": "test_count",
                "canon_file": "memory.md",
                "canon_pattern": r"Canonical test count:\s*(\d+)\s+passing",
                "check_files": ["README.md", "docs/**/*.md"],
                "check_pattern": r"(\d+)\s+passing tests",
            }
        ]
    }
    findings = dbc.run_checks(tmp_path, cfg)
    assert len(findings) == 1
    assert findings[0].path == "docs/status.md"
    assert "found '19', canon (memory.md) is '42'" in findings[0].message


def test_ssot_metric_fails_loudly_when_canon_anchor_is_missing(tmp_path: Path):
    _write_tree(tmp_path, {"memory.md": "No metric line here.\n", "README.md": "42 passing tests\n"})
    cfg = {
        "ssot_metrics": [
            {
                "name": "test_count",
                "canon_file": "memory.md",
                "canon_pattern": r"Canonical test count:\s*(\d+)",
                "check_files": ["README.md"],
                "check_pattern": r"(\d+)\s+passing tests",
            }
        ]
    }
    findings = dbc.run_checks(tmp_path, cfg)
    assert len(findings) == 1
    assert "canon_pattern matched nothing" in findings[0].message


# ── config validation & CLI exit codes ──────────────────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"unknown_section": {}},
        {"always_on_budget": {"max_bytes": 0, "files": ["a.md"]}},
        {
            "ssot_metrics": [
                {
                    "name": "x",
                    "canon_file": "a.md",
                    "canon_pattern": "no_capture_group",
                    "check_files": ["b.md"],
                    "check_pattern": "(ok)",
                }
            ]
        },
    ],
)
def test_invalid_or_empty_config_raises_config_error(tmp_path: Path, payload: dict):
    cfg_path = tmp_path / "bad.json"
    cfg_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(dbc.ConfigError):
        dbc.load_config(cfg_path)


def test_cli_json_output_and_exit_codes(tmp_path: Path):
    _write_tree(tmp_path, {"FOCUS.md": "short\n"})
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(
        json.dumps({"always_on_budget": {"max_bytes": 50, "warn_bytes": 4, "files": ["FOCUS.md"]}}),
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    # Under max_bytes (warning only): exit 0 normally, exit 1 under --strict.
    ok = subprocess.run(
        [sys.executable, str(CHECKER_PATH), "--root", str(tmp_path), "--config", str(cfg_path), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert ok.returncode == 0
    data = json.loads(ok.stdout)
    assert data["ok"] is True and data["warnings"] == 1

    strict = subprocess.run(
        [
            sys.executable,
            str(CHECKER_PATH),
            "--root",
            str(tmp_path),
            "--config",
            str(cfg_path),
            "--strict",
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert strict.returncode == 1

    missing_cfg = subprocess.run(
        [sys.executable, str(CHECKER_PATH), "--root", str(tmp_path), "--config", str(tmp_path / "nope.json")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert missing_cfg.returncode == 2


def test_example_config_is_valid_and_parses_cleanly():
    """The shipped example config must always satisfy the validator."""
    example = PRIMITIVES / "agent-harness" / "tools" / "doc-budget.example.json"
    cfg = dbc.load_config(example)
    assert set(cfg) == {"always_on_budget", "staleness_rules", "check_links", "ssot_metrics"}


def test_harness_kit_own_links_are_all_valid():
    """Dogfood the link checker on the shipped agent-harness starter kit itself."""
    harness_root = PRIMITIVES / "agent-harness"
    cfg = {"check_links": {"globs": ["**/*.md"]}}
    assert dbc.run_checks(harness_root, cfg) == []

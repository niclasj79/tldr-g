#!/usr/bin/env python3
"""Context-budget, durability-staleness, link, and SSOT-metric linter for doc-driven repos.

Agent harnesses rot in four predictable ways:

1. **Always-on instruction bloat.** Every rule is justified on its own, until the
   always-loaded context grows past the budget meant for the actual task.
2. **Silent document decay.** Plans and status docs go stale while timeless
   reference docs trigger false alarms — until people stop reading the linter.
3. **Broken internal links.** Files move or get retired, leaving dead relative
   markdown links and ``[[wikilinks]]`` that steer fresh sessions into nowhere.
4. **Copied-metric drift.** A canonical number changes in one file while three
   copied restatements silently keep the old value.

This stdlib-only checker enforces all four from one small JSON config file.
It fails loudly on malformed configs, missing canonical anchors, and unparseable
frontmatter dates — a broken check must never masquerade as a clean pass.

Usage
-----
    python doc_budget_check.py --root . --config doc-budget.json
    python doc_budget_check.py --root . --config doc-budget.json --today 2026-11-30 --json

Exit codes
----------
- ``0`` — zero error findings (warnings do not fail unless ``--strict`` is set).
- ``1`` — one or more error findings (or warnings under ``--strict``).
- ``2`` — invalid CLI arguments or malformed config file.

Part of the TLDR-G primitives drop — https://tldr-g.ai (Apache-2.0)
"""

from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote

ALLOWED_CONFIG_KEYS = frozenset(
    {"always_on_budget", "staleness_rules", "check_links", "ssot_metrics"}
)
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"})

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
_GLOB_CHARS = frozenset("*?[")
_EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "tel:", "data:", "#")


class ConfigError(Exception):
    """Raised when the JSON config is missing, unreadable, or malformed."""


@dataclass(frozen=True)
class Finding:
    check: str
    severity: str  # "error" | "warning"
    path: str
    message: str
    lineno: int | None = None

    def format_line(self) -> str:
        loc = f"{self.path}:{self.lineno}" if self.lineno is not None else self.path
        tag = "ERR" if self.severity == "error" else "WARN"
        return f"[{tag}] [{self.check}] {loc}: {self.message}"


# --------------------------------------------------------------------------
# Config loading and validation (fail loud)
# --------------------------------------------------------------------------


def load_config(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"{path}: invalid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: config root must be a JSON object")
    unknown = sorted(set(data) - ALLOWED_CONFIG_KEYS)
    if unknown:
        raise ConfigError(
            f"{path}: unknown config key(s): {', '.join(unknown)} "
            f"(allowed: {', '.join(sorted(ALLOWED_CONFIG_KEYS))})"
        )
    if not data:
        raise ConfigError(f"{path}: config enables zero checks (an empty config is never a pass)")
    _validate_config(data, path)
    return data


def _validate_config(cfg: dict, path: Path) -> None:
    if "always_on_budget" in cfg:
        b = cfg["always_on_budget"]
        if not isinstance(b, dict):
            raise ConfigError(f"{path}: always_on_budget must be an object")
        max_b = b.get("max_bytes")
        if not isinstance(max_b, int) or isinstance(max_b, bool) or max_b <= 0:
            raise ConfigError(f"{path}: always_on_budget.max_bytes must be a positive integer")
        warn_b = b.get("warn_bytes")
        if warn_b is not None:
            if not isinstance(warn_b, int) or isinstance(warn_b, bool) or warn_b <= 0:
                raise ConfigError(f"{path}: always_on_budget.warn_bytes must be a positive integer")
            if warn_b >= max_b:
                raise ConfigError(f"{path}: always_on_budget.warn_bytes must be < max_bytes")
        files = b.get("files")
        if not isinstance(files, list) or not files or not all(isinstance(x, str) for x in files):
            raise ConfigError(f"{path}: always_on_budget.files must be a non-empty list of strings")

    if "staleness_rules" in cfg:
        rules = cfg["staleness_rules"]
        if not isinstance(rules, list):
            raise ConfigError(f"{path}: staleness_rules must be a list")
        for idx, rule in enumerate(rules):
            if not isinstance(rule, dict) or not isinstance(rule.get("glob"), str):
                raise ConfigError(f"{path}: staleness_rules[{idx}] needs string 'glob'")
            days = rule.get("max_age_days")
            if not isinstance(days, int) or isinstance(days, bool) or days <= 0:
                raise ConfigError(f"{path}: staleness_rules[{idx}].max_age_days must be a positive integer")

    if "check_links" in cfg:
        cl = cfg["check_links"]
        if not isinstance(cl, dict):
            raise ConfigError(f"{path}: check_links must be an object")
        globs = cl.get("globs")
        if not isinstance(globs, list) or not globs or not all(isinstance(x, str) for x in globs):
            raise ConfigError(f"{path}: check_links.globs must be a non-empty list of strings")
        ignores = cl.get("ignore_globs", [])
        if not isinstance(ignores, list) or not all(isinstance(x, str) for x in ignores):
            raise ConfigError(f"{path}: check_links.ignore_globs must be a list of strings")

    if "ssot_metrics" in cfg:
        metrics = cfg["ssot_metrics"]
        if not isinstance(metrics, list):
            raise ConfigError(f"{path}: ssot_metrics must be a list")
        for idx, m in enumerate(metrics):
            if not isinstance(m, dict):
                raise ConfigError(f"{path}: ssot_metrics[{idx}] must be an object")
            for key in ("name", "canon_file", "canon_pattern", "check_pattern"):
                if not isinstance(m.get(key), str) or not m[key]:
                    raise ConfigError(f"{path}: ssot_metrics[{idx}] requires non-empty string {key!r}")
            cf = m.get("check_files")
            if not isinstance(cf, list) or not cf or not all(isinstance(x, str) for x in cf):
                raise ConfigError(f"{path}: ssot_metrics[{idx}].check_files must be a non-empty list of strings")
            for pat_key in ("canon_pattern", "check_pattern"):
                try:
                    compiled = re.compile(m[pat_key])
                except re.error as exc:
                    raise ConfigError(f"{path}: ssot_metrics[{idx}].{pat_key} invalid regex: {exc}") from None
                if compiled.groups < 1:
                    raise ConfigError(
                        f"{path}: ssot_metrics[{idx}].{pat_key} must include a capture group '(...)'"
                    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _is_skipped(rel: Path) -> bool:
    return any(part in SKIP_DIRS or part.startswith(".venv") for part in rel.parts)


def _rel(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _has_glob(pattern: str) -> bool:
    return any(ch in _GLOB_CHARS for ch in pattern)


def _expand_patterns(root: Path, patterns: list[str]) -> tuple[list[Path], list[str]]:
    """Expand literal paths and globs relative to root; report unmatched patterns."""
    seen: set[Path] = set()
    matched: list[Path] = []
    missing: list[str] = []
    for pat in patterns:
        if _has_glob(pat):
            hits = sorted(
                p for p in root.glob(pat) if p.is_file() and not _is_skipped(p.relative_to(root))
            )
            if not hits:
                missing.append(pat)
            for p in hits:
                resolved = p.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    matched.append(p)
        else:
            p = root / pat
            if not p.is_file():
                missing.append(pat)
            else:
                resolved = p.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    matched.append(p)
    return matched, missing


def _parse_frontmatter(text: str) -> dict[str, str]:
    """Minimal key: value frontmatter parser (first block only)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return {}
    meta: dict[str, str] = {}
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in line:
            continue
        key, _, val = line.partition(":")
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        meta[key.strip().lower()] = val
    return meta


def _iter_unquoted_lines(text: str):
    """Yield (lineno, line_without_inline_code) skipping fenced code blocks."""
    fence: str | None = None
    for lineno, line in enumerate(text.split("\n"), start=1):
        m = _FENCE_RE.match(line)
        if m:
            marker = m.group(1)
            if fence is None:
                fence = marker[0] * len(marker)
                continue
            if line.strip().startswith(fence):
                fence = None
                continue
        if fence is not None:
            continue
        yield lineno, _INLINE_CODE_RE.sub("", line)


# --------------------------------------------------------------------------
# The four checks
# --------------------------------------------------------------------------


def check_always_on_budget(root: Path, cfg: dict) -> list[Finding]:
    findings: list[Finding] = []
    files, missing = _expand_patterns(root, cfg["files"])
    for pat in missing:
        findings.append(
            Finding("always_on_budget", "error", pat, "declared always-on file/glob matched nothing")
        )
    sizes: list[tuple[int, str]] = []
    for path in files:
        # LF-normalized UTF-8 bytes so Windows CRLF and Unix LF measure identically.
        byte_len = len(path.read_text(encoding="utf-8").encode("utf-8"))
        sizes.append((byte_len, _rel(root, path)))
    total = sum(n for n, _ in sizes)
    max_bytes = cfg["max_bytes"]
    warn_bytes = cfg.get("warn_bytes")
    if total > max_bytes:
        top = ", ".join(f"{name} ({n:,} B)" for n, name in sorted(sizes, reverse=True)[:5])
        findings.append(
            Finding(
                "always_on_budget",
                "error",
                ".",
                f"always-on tier is {total:,} B (cap {max_bytes:,} B, over by {total - max_bytes:,} B); "
                f"largest: {top}",
            )
        )
    elif warn_bytes is not None and total > warn_bytes:
        findings.append(
            Finding(
                "always_on_budget",
                "warning",
                ".",
                f"always-on tier is {total:,} B (warn {warn_bytes:,} B, cap {max_bytes:,} B)",
            )
        )
    return findings


def check_staleness(root: Path, rules: list[dict], today: _dt.date) -> list[Finding]:
    """Check per-folder staleness clocks. First matching rule wins per file."""
    findings: list[Finding] = []
    checked: set[Path] = set()
    for rule in rules:
        max_days = rule["max_age_days"]
        for path in sorted(root.glob(rule["glob"])):
            if not path.is_file() or _is_skipped(path.relative_to(root)):
                continue
            resolved = path.resolve()
            if resolved in checked:
                continue
            checked.add(resolved)
            rel = _rel(root, path)
            text = path.read_text(encoding="utf-8")
            meta = _parse_frontmatter(text)
            if meta.get("durability", "").lower() == "stable" or meta.get("status", "").lower() == "archived":
                continue
            raw_date = meta.get("last_reviewed") or meta.get("updated")
            if raw_date:
                try:
                    ref_date = _dt.date.fromisoformat(raw_date[:10])
                except ValueError:
                    findings.append(
                        Finding(
                            "staleness",
                            "error",
                            rel,
                            f"unparseable frontmatter date {raw_date!r} (expected YYYY-MM-DD)",
                        )
                    )
                    continue
                source = "frontmatter"
            else:
                ref_date = _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc).date()
                source = "mtime"
            age = (today - ref_date).days
            if age > max_days:
                findings.append(
                    Finding(
                        "staleness",
                        "error",
                        rel,
                        f"last updated {age}d ago ({ref_date.isoformat()}, via {source}); "
                        f"threshold {max_days}d (set `durability: stable` in frontmatter if timeless)",
                    )
                )
    return findings


def check_links(root: Path, cfg: dict) -> list[Finding]:
    findings: list[Finding] = []
    ignores = cfg.get("ignore_globs", [])
    files, missing = _expand_patterns(root, cfg["globs"])
    for pat in missing:
        findings.append(Finding("links", "error", pat, "check_links glob matched zero files"))

    # Index markdown files once for Obsidian-style short [[wikilinks]].
    all_md = [
        p
        for p in root.rglob("*.md")
        if p.is_file() and not _is_skipped(p.relative_to(root))
    ]
    by_stem: dict[str, list[Path]] = {}
    by_name: dict[str, list[Path]] = {}
    for p in all_md:
        by_stem.setdefault(p.stem.lower(), []).append(p)
        by_name.setdefault(p.name.lower(), []).append(p)

    for path in files:
        rel = _rel(root, path)
        if any(fnmatch.fnmatch(rel, pat) for pat in ignores):
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, clean in _iter_unquoted_lines(text):
            for match in _MD_LINK_RE.finditer(clean):
                raw_target = match.group(1).strip()
                if not raw_target or "{{" in raw_target or raw_target.startswith(_EXTERNAL_PREFIXES):
                    continue
                if raw_target.startswith("<") and raw_target.endswith(">"):
                    raw_target = raw_target[1:-1].strip()
                target_part = raw_target.split()[0].split("#", 1)[0].split("?", 1)[0]
                if not target_part:
                    continue
                resolved = (path.parent / unquote(target_part)).resolve()
                if not resolved.exists():
                    findings.append(
                        Finding("links", "error", rel, f"broken markdown link -> {target_part!r}", lineno)
                    )

            for match in _WIKILINK_RE.finditer(clean):
                raw_target = match.group(1).strip()
                if not raw_target or "{{" in raw_target:
                    continue
                target_part = raw_target.split("|", 1)[0].split("#", 1)[0].strip()
                if not target_part:
                    continue
                if not _resolve_wikilink(root, path, target_part, by_stem, by_name):
                    findings.append(
                        Finding("links", "error", rel, f"broken wikilink -> [[{target_part}]]", lineno)
                    )
    return findings


def _resolve_wikilink(
    root: Path,
    source: Path,
    target: str,
    by_stem: dict[str, list[Path]],
    by_name: dict[str, list[Path]],
) -> bool:
    candidates = [
        source.parent / target,
        source.parent / f"{target}.md",
        root / target,
        root / f"{target}.md",
    ]
    if any(c.exists() for c in candidates):
        return True
    if "/" not in target and "\\" not in target:
        lower = target.lower()
        if lower in by_stem or lower in by_name:
            return True
    return False


def check_ssot_metrics(root: Path, metrics: list[dict]) -> list[Finding]:
    findings: list[Finding] = []
    for metric in metrics:
        name = metric["name"]
        canon_rel = metric["canon_file"]
        canon_path = root / canon_rel
        if not canon_path.is_file():
            findings.append(
                Finding("ssot_metrics", "error", canon_rel, f"metric {name!r}: canon_file does not exist")
            )
            continue
        canon_re = re.compile(metric["canon_pattern"])
        canon_text = canon_path.read_text(encoding="utf-8")
        canon_match = canon_re.search(canon_text)
        if not canon_match:
            findings.append(
                Finding(
                    "ssot_metrics",
                    "error",
                    canon_rel,
                    f"metric {name!r}: canon_pattern matched nothing in {canon_rel}",
                )
            )
            continue
        expected = canon_match.group(1).strip()

        check_re = re.compile(metric["check_pattern"])
        files, missing = _expand_patterns(root, metric["check_files"])
        for pat in missing:
            findings.append(
                Finding("ssot_metrics", "error", pat, f"metric {name!r}: check_files pattern matched nothing")
            )
        for path in files:
            rel = _rel(root, path)
            text = path.read_text(encoding="utf-8")
            for lineno, clean in _iter_unquoted_lines(text):
                for m in check_re.finditer(clean):
                    found = m.group(1).strip()
                    if found != expected:
                        findings.append(
                            Finding(
                                "ssot_metrics",
                                "error",
                                rel,
                                f"metric {name!r} drifted: found {found!r}, canon ({canon_rel}) is {expected!r}",
                                lineno,
                            )
                        )
    return findings


# --------------------------------------------------------------------------
# Orchestration + CLI
# --------------------------------------------------------------------------


def run_checks(root: Path | str, config: dict, today: _dt.date | None = None) -> list[Finding]:
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ConfigError(f"root directory does not exist: {root_path}")
    today_date = today or _dt.datetime.now(_dt.timezone.utc).date()
    findings: list[Finding] = []
    if "always_on_budget" in config:
        findings.extend(check_always_on_budget(root_path, config["always_on_budget"]))
    if "staleness_rules" in config:
        findings.extend(check_staleness(root_path, config["staleness_rules"], today_date))
    if "check_links" in config:
        findings.extend(check_links(root_path, config["check_links"]))
    if "ssot_metrics" in config:
        findings.extend(check_ssot_metrics(root_path, config["ssot_metrics"]))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check always-on context budget, doc staleness, links, and SSOT metrics.")
    ap.add_argument("--root", default=".", help="repository root directory (default: current directory)")
    ap.add_argument("--config", required=True, help="path to doc-budget JSON config")
    ap.add_argument("--today", default=None, help="override today's date as YYYY-MM-DD (for deterministic runs)")
    ap.add_argument("--strict", action="store_true", help="treat warnings as failures (exit 1)")
    ap.add_argument("--json", action="store_true", help="emit findings as JSON")
    args = ap.parse_args(argv)

    try:
        today = _dt.date.fromisoformat(args.today) if args.today else None
    except ValueError:
        print(f"doc_budget_check: invalid --today date {args.today!r} (expected YYYY-MM-DD)", file=sys.stderr)
        return 2

    try:
        config = load_config(Path(args.config))
        findings = run_checks(Path(args.root), config, today=today)
    except ConfigError as exc:
        print(f"doc_budget_check: {exc}", file=sys.stderr)
        return 2

    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warning"]
    failed = bool(errors) or (args.strict and bool(warnings))

    if args.json:
        print(
            json.dumps(
                {
                    "ok": not failed,
                    "errors": len(errors),
                    "warnings": len(warnings),
                    "findings": [asdict(f) for f in findings],
                },
                indent=2,
            )
        )
    else:
        if not findings:
            print("doc_budget_check: clean (0 findings)")
        else:
            for item in findings:
                print(item.format_line())
            print(f"\nSummary: {len(errors)} error(s), {len(warnings)} warning(s)")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

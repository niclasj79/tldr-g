# Agent-harness tools

Two standalone, zero-dependency Python scripts (standard library only, Python 3.10+). Drop either file into your repository and run it directly — nothing to install, no daemon, no database.

| Tool | What failure it prevents | Size |
|---|---|---|
| [`work_items.py`](work_items.py) | Prose dependencies no tool can parse, forgotten blockers, and 20-minute hand-written session handoffs | ~750 lines, stdlib only |
| [`doc_budget_check.py`](doc_budget_check.py) | Always-on prompt bloat, silent doc decay, broken internal links, and copied-metric drift | ~540 lines, stdlib only |

---

## `work_items.py` — markdown-native work graph

One markdown file per task (`items/<ID>.md`) with a closed YAML frontmatter schema, typed blocking edges (`blocked_by`), non-blocking discovery links (`discovered_from`), an append-only `events.jsonl` log, and a character-bounded `prime` render for fresh sessions.

### Quickstart

Create a batch folder with one item file (`my-batch/items/W-01.md`):

```markdown
---
id: W-01
title: Verify fixture parser on UTF-8 input
status: open
priority: 1
blocked_by: []
---

## Goal

Confirm the parser preserves non-ASCII characters round-trip.
```

Then run:

```bash
# Structural check (exits 1 on unknown keys, cycles, missing targets, or silent closes)
python work_items.py check --batch my-batch

# See what can start right now (sorted by priority, then id)
python work_items.py ready --batch my-batch

# Bounded render a fresh agent reads instead of a hand-written handoff
python work_items.py prime --batch my-batch --max-chars 3000

# Claim, annotate, file discovered work, and close
python work_items.py claim W-01 --batch my-batch --by agent-1
python work_items.py file --batch my-batch --title "Add regression fixture" --goal "Pin edge case" --discovered-from W-01
python work_items.py close W-01 --batch my-batch --note "Verified round-trip; 3 tests passing" --sha abc1234
```

**Why `discovered_from` stays out of `ready` by default:** capable agents file follow-up issues faster than humans close them. Separating discovered work from the committed queue prevents a batch from silently ballooning mid-run. Pass `ready --all` when triaging.

---

## `doc_budget_check.py` — context budget & doc consistency linter

Checks four things from one JSON config (start from [`doc-budget.example.json`](doc-budget.example.json)):

1. **`always_on_budget`** — measures LF-normalized UTF-8 bytes across your always-loaded files (`FOCUS.md`, `memory.md`, core rules) and fails if the total exceeds `max_bytes`.
2. **`staleness_rules`** — enforces per-folder freshness thresholds (`14d` for active plans, `90d` for design docs). Files with `durability: stable` or `status: archived` in frontmatter are exempt; `last_reviewed: YYYY-MM-DD` overrides file mtime. First matching rule wins.
3. **`check_links`** — catches broken relative markdown links and `[[wikilinks]]` while ignoring fenced code blocks, inline code, external URLs, and `{{template}}` placeholders.
4. **`ssot_metrics`** — reads a canonical value from one named file and flags any restated value in other docs that drifted from it.

### Quickstart

```bash
cp doc-budget.example.json doc-budget.json
# Edit paths and thresholds to match your repo, then run:
python doc_budget_check.py --root . --config doc-budget.json

# Machine-readable output for CI or pre-commit hooks:
python doc_budget_check.py --root . --config doc-budget.json --json
```

**Exit codes:** `0` clean · `1` one or more findings (use `--strict` to also fail on warnings) · `2` invalid config or arguments.

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

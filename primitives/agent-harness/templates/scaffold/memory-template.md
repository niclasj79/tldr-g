<!--
MEMORY TEMPLATE (Render, not a journal)
=======================================
Copy to `memory.md` at your repo root. Delete this header comment.

`memory.md` is a RENDER, not a chronological log. Its reader is the next
session's agent (or a cold human), who needs three things:
  1. Where things are and how to build/test them.
  2. What is true RIGHT NOW that the code alone does not say.
  3. Where to look next.

Never append dated journal entries or correction chains ("updated: ...",
"actually: ..."). When a standing fact changes, REWRITE the affected line in
place. Git holds the history; session narratives live in `docs/handoffs/`.

Enforce a hard byte cap with `tools/doc_budget_check.py` (target <= 12 KB).
When the file approaches the cap, a section has started journaling — compress
it back to current truth + pointers.
-->

# Project Memory

## Build & Run

- **Language / runtime:** {{e.g. Python 3.12, virtualenv at `.venv/`}}
- **Run tests:** `{{exact copy-pasteable command}}`
- **Lint / checks:** `{{exact copy-pasteable command}}`
- **Canonical test count:** {{N}} passing (last verified {{YYYY-MM-DD}} — update only from a real test run)

## Architecture (compressed)

- **Core modules:** {{3-6 bullets naming the real directories/entry points, one line each}}
- **Key invariants:** {{the 3-5 rules that must never silently break, with pointer to where they are enforced}}

## Current State (render — rewritten in place; last rewrite {{YYYY-MM-DD}})

- **Product / build:** {{current release or branch status + pointer}}
- **Active experiments / verdicts:** {{latest verdict IDs that shape current work -> `docs/verdict-ledger.md`}}
- **Open risks / blockers:** {{live blockers only; remove the moment they close}}

## Key Gotchas

- Standing environmental traps and silent failure modes live in `GOTCHAS.md` (not pruned). Read before debugging strange failures.

## Last session

- `docs/handoffs/{{YYYY-MM-DD}}-{{slug}}.md` — {{one-line summary}}

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

<!--
VERDICT LEDGER TEMPLATE
=======================
Copy this file to `docs/verdict-ledger.md` (or your project's preferred location),
replace the placeholders, and delete this header comment.

In a software factory, the unit of output is a merged change.
In a research factory, the unit of output is a VERDICT THAT CHANGES A PLAN.

Every entry is PROVISIONAL by default and carries three load-bearing fields:
  1. Belief delta  — what we believed before vs what the evidence shows now.
  2. Plan delta    — what concrete decision, default, or next step changed.
                     (If most entries have "none", you are producing reports,
                     not verdicts.)
  3. Reopen if     — the exact condition under which this verdict expires and
                     should be re-tested.

After recording a verdict, run the invalidation sweep: update every active plan,
status line, and backlog item that still calls this question "in flight" or
assumes the old answer.
-->

# Verdict Ledger

_One canonical record of measured verdicts. Every entry is provisional until its `Reopen if` condition fires. Cite this file by ID; do not copy verdicts into other docs._

## Summary index

| ID | Date | Question | Verdict | Coverage | Plan delta | Reopen if |
|---|---|---|---|---|---|---|
| `V-001` | {{YYYY-MM-DD}} | {{one-line question}} | `{{ADOPT / HOLD / REDIRECT / REJECT}}` | `{{X / Y ran}}` | {{one-line change to plan/default}} | {{specific trigger}} |

---

## Entries

### `V-001` — {{Short title of the question}}

- **Date:** {{YYYY-MM-DD}}
- **Pre-registration:** {{link to experiment pre-registration card, or "none (exploratory)"}}
- **Verdict:** `{{ADOPT / HOLD / REDIRECT / REJECT / INCONCLUSIVE}}`
- **Decisive number (re-run verified):** {{metric, sample size n, comparison baseline, and whether the decisive number was re-run once independently}}
- **Coverage & errors:** {{how many cases produced output vs errored/timed out — never report accuracy without coverage}}
- **Most damning issue (named first):** {{the single strongest objection, failure mode, or threat to validity}}
- **Belief delta:**
  - *Before:* {{what the team assumed prior to running}}
  - *After:* {{what the evidence actually supports — distinguish "read" from "supports"}}
- **Plan delta:** {{exact change made to the roadmap, default setting, or backlog. Write "None — exploratory" if nothing moved.}}
- **Reopen if:** {{concrete, observable condition that would justify re-running this question}}
- **Invalidation sweep completed:**
  - [ ] Active plan/status docs updated (no lingering `"in flight"` or `"pending"` lines)
  - [ ] Dependent backlog items and rationales reconciled
  - [ ] If rejected/held, cross-linked to the dead-ends register
- **Evidence pointer:** {{commit SHA, run log path, or reproducible command}}

---

<!--
WORKED EXAMPLE (illustrative — delete before using)

### `V-000` — Adaptive context pruning on default query path (example)

- **Date:** 2026-09-24
- **Pre-registration:** `docs/prereg/H-012-adaptive-pruning.md`
- **Verdict:** `HOLD` (keep default OFF)
- **Decisive number (re-run verified):** 104 / 165 benchmark cells produced output (61 raised errors); on the 104 cells that ran, accuracy roughly tied the fixed baseline (+0.4 pp, within noise). Re-run confirmed the same failure count.
- **Coverage & errors:** 104 / 165 completed (63.0%); 61 / 165 errored out, including 2 visible failures on manual spot checks.
- **Most damning issue (named first):** 37% unhandled failure rate makes the mechanism unsafe as a default regardless of accuracy on the surviving subset.
- **Belief delta:**
  - *Before:* Assumed adaptive pruning would beat fixed truncation on quality and was close to default-ready.
  - *After:* Coverage collapse dominates any quality signal; the mechanism cannot be evaluated as a default until error handling holds at 100% coverage.
- **Plan delta:** Default stays OFF for the current release; filed a coverage-repair task before any follow-up quality comparison.
- **Reopen if:** Error rate drops to 0 / 165 on the full suite without changing the test fixtures.
- **Invalidation sweep completed:**
  - [x] Release plan updated from "in flight" to "held off for current release"
  - [x] Dependent demo beat removed from release checklist
  - [x] Logged in dead-ends register under `DE-000`
-->

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

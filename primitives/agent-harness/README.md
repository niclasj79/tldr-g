# An agent-harness starter kit (Research Factory edition)

The scaffolding a small team uses to delegate real engineering and research work to coding agents and get back **verdicts that hold up** and **code that can be merged**. Extracted from a working setup, generalized, and stripped of anything project-specific.

Nothing here is a framework. There is no runtime, no daemon, nothing to install, and no dependency on a particular agent product. It is a set of markdown templates, five reactive disciplines, and two standard-library Python scripts — drop any piece into your repository and run it directly.

---

## What is in this kit

### 1. Contracts & research templates

| File | What it is |
|---|---|
| [`task-contract-template.md`](task-contract-template.md) | The contract you hand a coding agent instead of a prompt |
| [`templates/verdict-ledger-template.md`](templates/verdict-ledger-template.md) | Provisional verdicts carrying belief delta, plan delta, coverage, and `reopen if` |
| [`templates/dead-ends-register-template.md`](templates/dead-ends-register-template.md) | Failed approaches and refuted diagnoses with measured causes and `reopen if` |
| [`templates/experiment-prereg-template.md`](templates/experiment-prereg-template.md) | Pre-registration & kill-bar card separating directional probes from decision gates |

### 2. Render-not-journal starter scaffold

Blank, commented templates for the four root state files of an agentic repository:

| Template | Copy to | Role |
|---|---|---|
| [`templates/scaffold/focus-template.md`](templates/scaffold/focus-template.md) | `FOCUS.md` | Current priority + max-3 carryover; rewritten in place |
| [`templates/scaffold/memory-template.md`](templates/scaffold/memory-template.md) | `memory.md` | Byte-budgeted render of standing truth, never a dated journal |
| [`templates/scaffold/gotchas-template.md`](templates/scaffold/gotchas-template.md) | `GOTCHAS.md` | Expensive operational traps (not pruned on age) |
| [`templates/scaffold/parking-lot-template.md`](templates/scaffold/parking-lot-template.md) | `PARKING_LOT.md` | Write-only idea inbox drained on a fixed review cadence |

### 3. Five reactive disciplines

| File | Fires on |
|---|---|
| [`disciplines/search-before-invent.md`](disciplines/search-before-invent.md) | Before any quick fix — search your own notes and dead-ends register first |
| [`disciplines/cost-gate.md`](disciplines/cost-gate.md) | Before any priced batch call — read the loop and count with arithmetic |
| [`disciplines/known-technique-check.md`](disciplines/known-technique-check.md) | Before hand-rolling a deterministic algorithm someone already solved |
| [`disciplines/method-extraction.md`](disciplines/method-extraction.md) | After a notable run — diff against existing rules before adding anything |
| [`disciplines/detector-actuator.md`](disciplines/detector-actuator.md) | When adding checks or seeing repeat warnings — route every flag to an owner, make reviews numbered gating steps, encode human catches the same day |

### 4. Two zero-dependency tools ([`tools/README.md`](tools/README.md))

| Script | What it enforces |
|---|---|
| [`tools/work_items.py`](tools/work_items.py) | Markdown-native task graph: one file per item, typed `blocked_by` edges, non-blocking `discovered_from` triage, append-only `events.jsonl`, and character-bounded `prime` context renders |
| [`tools/doc_budget_check.py`](tools/doc_budget_check.py) | Context-budget byte cap, per-folder durability staleness clocks (`durability: stable` exempt), broken relative & `[[wikilink]]` checks, and declared SSOT metric drift — driven by [`tools/doc-budget.example.json`](tools/doc-budget.example.json) |

---

## From software factory to research factory: the four moves

A software factory ships merged changes; its quality signal is a green test suite. Once agents write most of the code, **validation — not generation — becomes the bottleneck**, and the unit of output that actually moves a project is a **verdict that changes a plan**.

The artifacts above map directly onto four recurring moves upstream of the build loop:

1. **Challenge the premise.** Before patching a suspected bug or reviving an old idea, reproduce against verbatim inputs and search what you already learned (`disciplines/search-before-invent.md`, `templates/dead-ends-register-template.md`).
2. **Design a test that can change your mind.** Freeze the metric, coverage guardrail, sample size, and decision bar *before* running — and declare whether a run is a small directional **probe** (redirects only, never kills) or a powered **kill-bar evaluation** (`templates/experiment-prereg-template.md`, `disciplines/cost-gate.md`).
3. **Make the critical check happen.** Optional review steps left to agent judgment get skipped; warnings with no consumer get ignored. Make checkpoints numbered gating steps, re-run decisive numbers, name the most damning issue first, and enforce budgets mechanically (`disciplines/detector-actuator.md`, `task-contract-template.md`, `tools/doc_budget_check.py`).
4. **Carry the verdict forward.** Record provisional verdicts with belief delta, plan delta, and `reopen if`; sweep stale `"in flight"` plans immediately; keep active state as compact renders and machine-readable work items (`templates/verdict-ledger-template.md`, `templates/scaffold/`, `tools/work_items.py`).

---

## The architecture: two tiers, and a hard budget

The problem every agent harness eventually has is that its own instructions stop fitting. Guidance accretes, every line is individually justified, and the context you meant to spend on the *task* goes to the rules about doing tasks. Ours grew to roughly 16 KB of always-loaded text before anyone measured it.

The fix is a level-of-detail split, and a budget that forces the split to happen:

- **Kernel** — always loaded. The invariant and its check command, nothing else. Some of ours are five lines.
- **Depth** — loaded on match. Worked examples, procedures, incident logs. Each depth document declares when it applies, and the kernel points at it.
- **Archive** — not loaded. History and sweep logs, recoverable from version control when someone actually needs them.

The rule that makes it stick: **new always-on text must displace equivalent existing text, or ship as depth.** "This is individually worth including" is not the bar — if it were, everything would qualify and nothing would ever be removed. The budget is the bar, and [`tools/doc_budget_check.py`](tools/doc_budget_check.py) enforces it in CI or pre-commit.

The second half is that a depth document's **trigger description is as carefully written as its content**, including the negative cases. A discipline that fires on everything gets ignored on everything. Each file in `disciplines/` opens with when it applies and, explicitly, when it does not.

## The contract, and the one idea in it

The template's load-bearing section is the acceptance condition, and the rule governing it is this:

> **Every acceptance clause must be demonstrable from the agent's own output.**

Not "true." *Demonstrable.* "The API is faster" is unverifiable from a transcript. "`GET /health` returns a `security_posture` field, shown by a request in the test output" is checkable by reading what the agent produced. If a clause cannot be checked that way, either it becomes one that can, or it moves to the human-review section — where it is honestly labelled as needing a person.

This one constraint does most of the work. It makes underspecified tasks obvious *before* you fire them, because a clause you cannot phrase demonstrably is a clause you have not thought through.

The rest of [`task-contract-template.md`](task-contract-template.md) exists to answer questions the agent will otherwise answer for itself, wrongly:

- **What it composes with** — the already-shipped things it must not reinvent.
- **Who evaluates it, and for what** — a named reviewer with a named focus beats "review the PR."
- **A budget with an explicit ceiling** — including a money ceiling when the task makes priced calls.
- **A mechanical done test** — ours is that the branch is not closed until `git cherry main <branch>` returns nothing. Whether the work is merged is a fact about the repository, not an opinion.
- **An operator surface section** — if the task ships a capability, how does a human trigger it, and how do they confirm it fired? We added this after shipping a feature that was fully tested and completely unreachable: no endpoint, no command, no way to run it on real data for six days. Asked at contract-writing time, the answer costs one line.
- **A finalize runbook** — written *before* firing, usable cold. Agents hit rate limits and context ceilings mid-task. Someone has to finish, possibly days later, without the conversation. If that runbook only makes sense to whoever was in the session, it is not a runbook.

## What we would tell you before adopting any of it

**Start with two files, not the whole folder.** Copy [`task-contract-template.md`](task-contract-template.md) for your next non-trivial coding task, and [`templates/verdict-ledger-template.md`](templates/verdict-ledger-template.md) the next time an experiment changes a plan. Add the disciplines and tools once you recognise the failure modes they name — adopted cold, they are just more text.

**Write your own incidents into them.** Every rule here carries the specific failure that produced it, and that is not decoration: a rule with a story attached gets followed, and a rule that reads as generic best practice gets skimmed. Ours will not resonate with your team. Yours will.

**Delete aggressively.** A harness that only grows is a harness on its way to being ignored. The budget is what forces the deletions, and forcing them is the entire mechanism.

---

Part of the [TLDR-G](https://tldr-g.ai) primitives drop. Apache-2.0 — take it, fork it, strip it for parts.

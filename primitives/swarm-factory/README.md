# Swarm Factory starter kit

A zero-dependency Apache-2.0 kit for a multi-model work queue. Agents claim disjoint
tasks, a different model family reviews the result, and a small gate refuses
edits outside the declared files.

## Modular composable stack

Swarm Factory is designed to stand alone, or compose cleanly with two sibling open-source layers:

```
Research Factory          -->  Swarm Factory (this kit)  -->  Release Check
(contracts, kill-bars,         (Markdown work graph,          (deterministic Cypher rules
 verdict ledger)                worktrees, cross-family        over Git, ADRs, SARIF, JUnit
                                review, scope/holdout gate)    + offline-verifiable receipts)
```

- **Upstream (optional):** A plan change from a research verdict opens one or more scoped Markdown work items in `items/`.
- **Here (standalone Apache-2.0):** Agents claim disjoint scopes atomically, build in isolated worktrees, pass mechanical scope/holdout/test checks, and get reviewed by a different model family.
- **Downstream (optional):** Feed the integrated candidate into any external release gate following the `0=GO, 2=HOLD, 3=NO_GO, 1=ERROR` contract (such as `release-check`). Any `HOLD` or `NO_GO` finding can loop back as a new Markdown work item.

## Populating the queue (no giant backlog required)

The queue is just a directory of scoped Markdown files (`items/*.md`), decoupled from how tasks are created:

1. **Small or greenfield repo (Day 1):** Write 3–5 work items by hand, or have one planning session split a feature spec or issue into disjoint scopes (`examples/hello-swarm/` starts with 3 tiny files).
2. **Signal-driven feeders (active repos):** Generate work items from everyday engineering signals — labeled GitHub issues, failing CI checks, or `release-check` findings — so runners refill cleanly without a monolithic backlog.

## Five-minute quickstart

1. `python -m pip install pytest` if you want the bundled tests.
2. From this directory, `PYTHONPATH=. python -B -m pytest -p no:cacheprovider tests`.
3. Read `examples/hello-swarm/contract.md`.
4. Open `examples/hello-swarm/replay-demo.html` in a browser. Press Play, Pause, or Step, move the scrubber, and change speed. The board is the tutorial trace: a first-cycle catch, a second-cycle fix, then accept.
5. Point `runners.example.json` (or `example_batch/pilot_runners.json`) at the CLIs you actually run. Each runner needs a `family`. A reviewer from the author's family is rejected. The optional `effort` field (`"low"`, `"medium"`, `"high"`, or your provider's own level) records the reasoning effort the runner was launched at; it is normalized to lower case and omitted means `"default"`.
6. Score your routing across runs (see below), and plug in any external release gate (see below).

## Model and effort routing scorecard

After each run, write one `run-metrics.json` per run directory with
`swarm_factory.dashboard.write_run_metrics(reports_dir, run_id, attempts)`.
Every row is keyed by archetype, runner, model, and effort. Then roll all runs up:

```
python -B -m swarm_factory.pilot_model_routing rollup --reports-dir runs/reports --json-out routing.json --markdown-out routing.md
python -B -m swarm_factory.pilot_model_routing recommend --reports-dir runs/reports --archetype implementation
```

The JSON carries `"schema_version": "pilot-model-routing/1"`. Only observed outcomes count:
fewer than 3 attempts is reported as `insufficient_data`, token and cost totals are partial
known sums, and currencies are never converted or combined. Directories ending in `-demo`
and reports marked `disclosure_safe` are skipped.

## External release gate (Release Check interop)

Any command can be the gate if it follows one exit-code contract:
`0=GO, 2=HOLD, 3=NO_GO, 1=ERROR` (any other code counts as NO_GO).

```
python -B -m swarm_factory.gate --external-gate release-check check .
python -B -m swarm_factory.gate --receipt runs/receipts/receipt.json
python -B -m swarm_factory.gate --batch my-batch --receipts-dir runs/receipts
```

The gate prints a JSON verdict and exits with the canonical code. `--receipt` reads a
`release-check-report/1` report, raw or inside a signed envelope; `--batch` finds the
latest `offline_verified` row for that batch in `<receipts-dir>/release-checks.jsonl`.
The default receipts directory is the repo-relative `runs/receipts`. The kit never
verifies signatures itself (`signature_verified` is always false); verify them with the
tool that signed them.

## Architecture

```
items/*.md --> work_items --> authority --> gate --> runner
                                 |            |
                                 |            +--> external gate / receipts
                                 +--> dashboard replay + run metrics --> pilot_model_routing
```

`work_items` checks the dependency graph, disjoint scopes, and holdouts that do not overlap those scopes. `authority` stores claims and reviews in one JSON file. `gate` checks the changed paths and runs external gates. `runner` plans one branch per item. `dashboard` writes a single offline HTML file and per-run metrics. `pilot_model_routing` scores runner, model, and effort choices across runs.

## Cross-family review

The author records a family on the claim. `finish_review` rejects that same family. A different family may accept, or send the work back with an Important finding. A Nit alone does not open another cycle. An Important finding marks the claim for rework; the next review is cycle 2.

## Replay

The pre-rendered walkthrough is `examples/hello-swarm/replay-demo.html`.

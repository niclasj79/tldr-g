# Verification Baseline v0.1

A local, read-only diagnostic for engineering repositories. The scanner is one Apache-2.0 Python file. It uses Python 3.10+ and a local Git executable. No installation, account, package manager or hosted service is required. Git is optional if you can accept unknown history measurements.

[Open the sample Engineering Verification Gap Report](examples/sample-gap-report.html) · [Inspect the receipt](examples/sample-receipt.json) · [Read the detection rules](rules_spec.md)

## Run it

Keep the tool in a trusted directory outside the repository. Run these commands from the tool directory. Substitute a local checkout for `../project`. The output directory must exist. Named outputs replace existing files.

```sh
python verification_baseline.py ../project
python verification_baseline.py ../project --html report.html --checklist checklist.md --export receipt.json
python verification_baseline.py ../project --json
python verification_baseline.py --verify-receipt receipt.json
```

For an untrusted checkout use a trusted Python and Git installation with a clean environment. Python's isolated mode also ignores user site packages and Python environment overrides.

```sh
python -I verification_baseline.py ../project --html before.html --export before.json
python -I verification_baseline.py ../project --html after.html --export after.json
```

Run the second command after the change. Use the same ruleset and checkout scope. Uncommitted files affect static observations immediately. The three history measures change only when the history changes. Save outputs outside the target to avoid introducing evidence or churn of your own.

## Read the result

**Axis A** gives six observations and no aggregate score. The first three use up to 100 non-merge commits reachable from HEAD, with the sample count and each fraction printed.

| Observation | Interpretation |
| --- | --- |
| Change concentration | Touches of the ten busiest source paths divided by all source-path touches. A small project can naturally show 100%. |
| Repeated changes | Distinct eligible source paths touched again within five commits divided by distinct paths with a full forward window. |
| Test co-change | Source-changing commits that also touch a recognized test path divided by source-changing commits. Test execution and quality are unobserved. |
| Python AST | Files parsed and skipped, largest function body, count over 60 lines, deepest control flow and silent handlers. |
| AI instruction hygiene | Instruction file count, total bytes, broken inline relative links and recognizable verification commands. |
| CI presence | Recognized GitHub Actions, GitLab CI and pre-commit configurations and command categories. |

**Axis B** counts controls with configuration or structured evidence, out of twelve. Each layer has four controls. Unknowns appear separately and stay in the denominator. The [ruleset](rules_spec.md) defines the file set, exact fractions, recognized commands, twelve control rules, artifact formats and limitations.

- **Research Factory** covers task contracts, reopening decisions, instruction budgets and work items.
- **Swarm Factory** covers file scope, path guards, execution isolation and independent review.
- **Release Check** covers release policy, required evidence, blocking verdicts and offline receipts.

Each control is `configured`, `demonstrated`, `missing` or `unknown`. A static match can be stale or misleading. A missing match is a question for the team. A recorded artifact can be fabricated. Confirm effective settings and recent runs separately. Homegrown controls receive exactly the same credit. The reference test moves from 0/12 to 12/12 without any Verification Stack tools.

The sample parcel service has 6/12 controls and zero unknowns. Across nine commits, the ten busiest paths account for 16/18 touches, 3/12 eligible paths recur and 3/7 source changes touch tests. These measures do not establish productivity, business impact or the cause of a change.

## Keep the outputs separate

| Output | Intended use |
| --- | --- |
| Terminal or `--json` | Private observations and control breakdown. JSON replaces the terminal summary on stdout. |
| `--html report.html` | Private, self-contained, printable report. No external fonts, scripts, images or automatic requests. The booking link opens only on user action. |
| `--checklist checklist.md` | Private Day-1 exercises and scope-call questions for every missing or unknown control in stable layer order. |
| `--export receipt.json` | Shareable only after review. Includes the twelve statuses, so it discloses posture. Also writes `receipt.json.sha256`. |
| `--export-topics-only topics.json` | For teams that cannot disclose posture. Writes only the chosen identifiers, without a scan or digest. |

Select topics explicitly with repeatable `--topic` arguments. Use any of the twelve [control identifiers](rules_spec.md#axis-b). Omitting all selections writes `{"topics":[]}`. Duplicates collapse and the order follows the ruleset.

```sh
python verification_baseline.py --export-topics-only topics.json --topic file_scope --topic independent_review
```

This produces `{"topics":["file_scope","independent_review"]}`. Verification and topics-only mode each work without a repository. If given a repository argument, both ignore it. Neither mode accepts additional scan outputs.

## Privacy and integrity

The scanner makes **zero network requests**, sends no telemetry and never uploads source. It reads local files and uses an isolated Git log operation. It never imports target modules, runs tests, invokes hooks, follows remote refs, starts external diffs or asks Git to retrieve missing objects. The [isolation notes](rules_spec.md#local-inputs) describe the tradeoffs. Use local disks, trusted executables and a stable snapshot. A network-mounted filesystem, a compromised runtime or concurrent changes to the checkout are outside this guarantee.

The receipt is built from an allowlist. Its only top-level fields are `schema` (`verification-baseline/1`), `ruleset` (`0.1.0`) and `controls` (exactly twelve fixed names with one of four fixed states). There is no place for paths, project names, filenames, email addresses, source, timestamps, hashes of commits, messages, metrics or free text. The tool transmits nothing. Even an anonymous combination of statuses can be distinctive. Use topics-only if this matters.

**Cryptographic limit.** SHA-256 verifies content integrity only; self-reported local output. The verifier checks the closed schema, exact canonical bytes and digest. A party able to change both files can generate a matching pair. The digest does not authenticate the author, prove a scan occurred, prove enforcement or validate signatures in the repository. Compare with a separately trusted digest when authenticity matters.

Canonical bytes are the ASCII encoding of `json.dumps(obj, sort_keys=True, separators=(",", ":"))` with no trailing newline. The sidecar contains the lowercase hex digest and a newline. The verifier accepts a sibling `.sha256` in place of `.json.sha256` when the latter is absent, as in the published sample.

```sh
python verification_baseline.py --verify-receipt examples/sample-receipt.json
```

Exit status is 0 for successful operation including scans with gaps, 1 for an invalid or unreadable receipt/digest, and 2 for usage or scan/output errors.

## Reproduce the checks

Only development tests require pytest. With Git and pytest available, run the following in a disposable test directory or a clean copy of this package. Pytest clears its specified base directory.

```sh
python -m pytest tests -v --basetemp ./_tmp_pytest
```

The tests use temporary local Git repositories. They regenerate the three examples and compare their exact bytes with the checked-in files. To intentionally refresh the published examples from the same synthetic history, run this from the package root.

```sh
python -c "import runpy, pathlib; runpy.run_path('tests/test_verification_baseline.py')['generate_examples'](pathlib.Path('examples'))"
```

Licensed under [Apache-2.0](LICENSE).

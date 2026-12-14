# Verification Baseline ruleset 0.1.0

This document describes the local diagnostic shipped in [verification_baseline.py](verification_baseline.py). All detection is static. A team using a homegrown equivalent gets **identical credit**. There are no vendor weights, license checks or extra points for installing a product. The executable definitions are the constants and functions named below. The [test suite](tests/test_verification_baseline.py) includes an independent example for each control and a combined 12/12 fixture.

## Local inputs

Start at the supplied directory. The working-tree scan includes untracked and ignored regular files. It skips symbolic links, Windows reparse points, special files, Git metadata and these directory names, case-insensitively.

```text
.git .hg .svn .venv venv node_modules __pycache__ .tox .pytest_cache
vendor build dist target .mypy_cache
```

The same directory exclusions apply to history paths. Working-tree content reads are limited to 2 MiB per file. Policy and instruction text uses UTF-8 with optional BOM. Python uses the interpreter's source encoding detection. The scan does not consult hosted rules or infer settings from a remote.

History requires the checkout root, a real local `.git` directory and a readable detached HEAD or ordinary loose/packed ref. A temporary Git directory contains only the validated object ID, empty refs and, when needed, the SHA-256 object format setting. Git gets a clean environment and the local object directory. The scanner rejects linked object stores, alternates, shallow histories, gitfiles (including linked worktrees), unsupported ref layouts and unusable histories. Missing Git, missing necessary objects, an unborn branch, a failed log or a 30-second Git timeout produce unknown history. Packed refs have a 32 MiB read cap.

The only Git command is a local `log` with no shell or pager. It runs outside the checkout with no target config, no remote, no replacements, no hooks, no global or system config, no system attributes and no optional locks. The scanner uses `GIT_NO_LAZY_FETCH=1`, an empty `GIT_ALLOW_PROTOCOL`, `core.fsmonitor=false`, an empty `diff.external`, `--no-ext-diff` and `--no-textconv`. It reads NUL-delimited paths, never patches, author names or commit messages. No build, import of target code, execution of test commands, package installation or network service is involved. Use a stable local checkout and trusted tools. Resource use depends on repository size, including the number of objects and paths changed.

## Axis A

These six observations are independent. There is no composite exposure score. Nonempty ratios are percentages rounded to one decimal with Python `round`. A zero denominator retains both counts and reports an unknown percentage. Unavailable history gives `"unknown"` for all three history observations.

### History and denominators

Use the first 100 or fewer non-merge commits in Git's default log order reachable from HEAD, including root commits. Reverse this sample for forward windows. Side-branch commits can be included. Empty, documentation-only and test-only commits occupy positions. Count each changed path once per commit. Include additions and deletions. Disable rename detection, so an old and a new path can each count. Path identity retains case.

Classify tests first. A test path has a directory component `tests`, `__tests__` or `spec`, a basename starting with `test_` or a basename containing `_test.`. Match case-insensitively regardless of extension. Remaining files with one of these final extensions, case-insensitively, are source.

```text
py pyi js jsx ts tsx mjs cjs java kt kts go rs rb php swift c cc cpp cxx h hpp
cs fs scala sh bash ps1 sql vue svelte dart ex exs lua r m mm clj hs zig
```

| Key | Numerator | Denominator and context |
| --- | --- | --- |
| `change_concentration` | Sum of the ten largest source-path touch counts, or all counts if fewer than ten | All source-path touches. `commits` gives the exact number of sampled non-merge commits. |
| `repeated_changes` | Distinct eligible source paths with at least one touch followed by another touch in positions +1 through +5 | Distinct source paths touched in the first max(0, N − 5) commits. `eligible_commits` gives this window count. The last five commits can supply repeats but cannot start windows. |
| `test_co_change` | Commits containing at least one source path and at least one test path | Commits containing at least one source path |

### Python AST exposure

`python_ast_exposure` uses `ast.parse` and tokenization of all readable `.py` files, including tests. A syntax error, undecodable or oversized file is skipped. Report parsed and skipped file counts when at least one file parses. Otherwise report unknown, including for non-Python projects.

- For each synchronous or asynchronous function, body length is the inclusive span from its first statement through its final statement. This includes docstrings and interior blank lines and excludes decorators and leading signature lines. Count nested functions independently. Report the maximum (zero without functions) and the number strictly above 60.
- Depth starts at zero and resets inside each function. Add one for each enclosing AST node of type `If`, `For`, `AsyncFor`, `While`, `Try`, `TryStar` where available, `With`, `AsyncWith` or `Match`. An `elif` is a nested `If`. The maximum includes module-level blocks.
- Count a handler only when its sole statement is `pass`, `continue`, a bare return or a return of a false-valued constant or empty list, tuple, set literal or dictionary. Calls such as `return fallback()` are excluded. Suppress the count when a comment token beginning with `# intentional-fallback` occurs between the handler header and its final statement, inclusive. Whitespace after the hash is optional. String content is ignored.

### AI instructions and CI

`ai_instruction_hygiene` covers root-relative `AGENTS.md`, `CLAUDE.md`, `.cursorrules`, `.github/copilot-instructions.md` and direct `.claude/rules/*.md` files, case-insensitively. Sum raw bytes including BOM and line endings. Count each broken Markdown inline link or image destination separately. Parse the first destination token, discard queries and fragments, decode percent escapes and resolve relative to the containing file against the local name index. Escapes above the root count as broken. Ignore absolute paths, schemes, empty targets and fragment-only links. No URL is fetched. Reference-style or complex nested Markdown is outside this parser. With no files, counts are zero and the command flag is false. An unreadable selected file makes this observation unknown.

`ci_presence` recognizes direct `.github/workflows/*.yml` or `*.yaml` files, root `.gitlab-ci.yml` or `.gitlab-ci.yaml`, and root `.pre-commit-config.yaml` or `.pre-commit-config.yml`. It reports sorted systems and command categories. Without readable supported configuration, or if any selected CI file cannot be read, it reports unknown. Unsupported systems alone give no assurance about CI.

Both observations use the case-insensitive command tokens below. A token is bounded by the start or end of text or a character other than a word character or hyphen. Recognizable tokens in instructions set a single Boolean. CI ignores full-line hash comments. These are textual hints that can appear in examples, hook IDs or action names. The scanner does not interpret YAML or resolve aliases, wrappers or shell logic.

| Category | Recognized tokens |
| --- | --- |
| Test | `pytest`, `unittest`, `jest`, `vitest`, `rspec`, `tox`, `test` after npm, pnpm, yarn or bun with optional `run`, or after go, cargo, dotnet, mvn, make or gradle |
| Lint | `ruff`, `ruff check`, `flake8`, `eslint`, `pylint`, `golangci-lint`, `pre-commit run`, `cargo clippy`, or `lint` after npm run, make, yarn or pnpm |
| Typecheck | `mypy`, `pyright`, `tsc`, `cargo check`, or `typecheck` after npm run, make, yarn or pnpm |
| Release | `semantic-release`, `gh release`, `cargo publish`, `npm publish`, `dotnet publish`, `twine upload`, `make release`, `goreleaser`, `release-please`, `action-gh-release` |

## Axis B

Coverage is the count of `configured` and `demonstrated` controls. Each counts once, with a fixed denominator of four per layer and twelve overall. Always show the unknown count separately. The priority for a single control, highest first, is as follows.

1. **demonstrated** requires one of the structured artifacts below.
2. **configured** requires a convention in the tables below.
3. **unknown** applies to unresolved controls when traversal fails or a candidate policy file is unreadable, oversized or undecodable. An unsupported CI marker also makes unresolved scope enforcement, execution isolation, independent review and all four release controls unknown.
4. **missing** means no recognized evidence in the inspected inputs.

Unsupported markers are `Jenkinsfile`, `.travis.yml`, `.circleci/config.yml`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `.drone.yml` and `.buildkite/pipeline.yml` at the root. The absence of a CI file alone does not turn every control into an unknown.

### Candidate files and matching

Inspect instruction files, CI files, unsupported markers, any `CODEOWNERS`, and files ending in `.md`, `.mdx`, `.rst`, `.yml`, `.yaml`, `.toml`, `.json`, `.sh`, `.bash`, `.ps1` or `.txt`. Skip paths ending in `package-lock.json`, `pnpm-lock.yaml` or `yarn.lock` and the generated Day-1 checklist header. JSON is eligible for artifact inspection. Only JSON paths containing `protection`, `ruleset`, `review`, `policy`, `settings` or `config` are also eligible for policy phrase matches.

JSON must parse as an object. Ignore the scanner's receipt schema, objects with both `axis_a` and `axis_b`, and objects whose only key is `topics`. This prevents prior exports from improving a later scan.

Use nonempty text. Strip full-line hash comments from supported CI, shell, YAML and TOML inputs. Lowercase and replace runs of hyphens or underscores with a space for phrase detection. File conventions use lowercase paths. Phrases use word boundaries. Match within one file unless an owner map is paired with a review rule. The exact regular expressions live together in `signals()`. These patterns do not parse negation or establish whether a setting is active.

### Research Factory

| Control | Configured evidence |
| --- | --- |
| `task_contract` | Acceptance criteria, definition of done, success criteria or task contract. A pull request template, RFC or ADR qualifies equally. |
| `decision_reopen` | An ADR, RFC or decision path (including plurals and numbered records), or the text decision record, reopen decision or decision reopen. Also require reopen, revisit, reconsider, a supersed- word, review trigger or acceptance criteria in that record. |
| `instruction_budget` | Instruction(s), AGENTS.md, CLAUDE.md, context or prompt(s) followed within 55 same-line characters by budget, a max- word, limit or a number with bytes, tokens, KB or lines. Also accept a max- word, limit or budget followed within 30 characters by instruction(s). |
| `work_items` | A GitHub or GitLab issue template, a file named TASKS.md, BACKLOG.md, work_items.md or work-items.md, or the phrases work item(s), issue tracker, ticket ID, linked issue or issue number. |

### Swarm Factory

| Control | Configured evidence |
| --- | --- |
| `file_scope` | Allowed files, allowed paths, file scope, path allowlist, in scope files, files in scope or permitted paths. |
| `scope_enforcement` | In supported CI or shell scripts, a Git diff naming paths (name only or name status), changed files, path(s) filter or diff name only together with a nonzero exit, fail, reject, deny, forbidden, disallowed, allowed paths, allowlist or out of scope. Also accept a check, enforce or guard command naming scope or paths with optional file, or scope guard or path guard. |
| `execution_isolation` | Git worktree add, docker run, podman run, execution isolation, an isolated worktree, container, sandbox, runner or workspace, a worktree or container per task, worker, job or agent, or a supported CI container or image declaration. |
| `independent_review` | A CODEOWNERS pattern with an @ owner plus required review or approval language or a positive reviewer requirement, including required approving review count or require code owner reviews. Alternatively accept independent review required, independent approval required, mandatory peer review, two person review or requires independent review. An owner map alone is insufficient. |

### Release Check

| Control | Configured evidence |
| --- | --- |
| `release_policy` | A file stem release, releasing, release_policy or release-policy, or release policy, gate, criteria, checklist, requirements or approval, promotion policy or deployment gate. |
| `required_evidence` | Required evidence, artifacts, checks, reports or status checks with optional release qualifier, evidence required, mandatory evidence, artifacts, reports or checks written with mandatory last, or must attach, provide or include followed within 30 characters by evidence, report, artifact or log. CI also recognizes upload artifact, artifacts keys, junitxml or junit keys. |
| `blocking_verdict` | Blocking verdict, fail closed, block(s) or blocked followed by optional the and release, merge, deployment or promotion, must pass, required status checks, deny on failure or stop (the) release. Supported CI also accepts nonzero exit, allow_failure false or continue-on-error false. |
| `offline_receipt` | SBOM, SPDX, CycloneDX, SLSA, Sigstore, cosign, Ed25519, signed receipt, signed manifest, signed attestation, offline receipt, attest build provenance or provenance attestation. |

### Structured artifacts

`proof()` reads JSON objects. It never uses a name alone to infer execution. A passing logged check for any control must contain the exact control identifier, the literal result `passed` and a 64-character lowercase hexadecimal SHA-256 pin. A minimal illustrative record follows.

```json
{"control":"file_scope","result":"passed","sha256":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
```

For `offline_receipt`, also accept a CycloneDX object with `bomFormat` equal to `CycloneDX` and a named component in `components`, an SPDX object with `spdxVersion` starting with `SPDX-` and a named package in `packages`, or an envelope with a nonempty string `payload` and a `signatures` list containing a nonempty string `sig` in an object. Names must be nonempty strings.

These checks establish only that inspectable records have the expected shape. They do not authenticate the producer, recompute artifact pins, validate cryptographic signatures or establish freshness. The scanner's own closed receipt has none of these proof shapes. See [receipt verification and privacy](README.md#privacy-and-integrity) for what its detached checksum covers.

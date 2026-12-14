# SPDX-License-Identifier: Apache-2.0
"""Clean-room black-box fixtures. No network or pre-existing repository required."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import verification_baseline as vb
KEYS = set("""task_contract decision_reopen instruction_budget work_items
file_scope scope_enforcement execution_isolation independent_review
release_policy required_evidence blocking_verdict offline_receipt""".split())
STATES = {"missing", "unknown", "configured", "demonstrated"}


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def git(root, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", HOME=str(root),
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", "-c", "core.hooksPath=" + str(root / ".git/disabled"),
                           "-c", "user.name=Sample", "-c", "user.email=author@example.invalid",
                           "-c", "core.autocrlf=false", *args], input=data, cwd=root,
                          capture_output=True, check=True, env=env).stdout


def init(root):
    root.mkdir(exist_ok=True)
    git(root, "init", "--quiet", "--initial-branch=main", "--template=")


def commit(root, message="Synthetic change"):
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, "--allow-empty")


def cli(*args):
    return subprocess.run([sys.executable, "-I", str(ROOT / "verification_baseline.py"), *args],
                          capture_output=True, text=True, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "secret-warehouse"
    root.mkdir()
    return root


def controls(root):
    return vb.scan(root)["axis_b"]["controls"]


def test_unversioned_non_python_is_unknown(repo):
    put(repo, "index.js", "throw Error('must never run')")
    scan = vb.scan(repo)
    a = scan["axis_a"]
    for key in ("python_ast_exposure", "change_concentration", "test_co_change", "repeated_changes",
                "ci_presence"):
        assert a[key] == "unknown"
    assert scan["axis_b"]["controls"] == dict.fromkeys(KEYS, "missing")
    assert scan["axis_b"]["unknown"] == 0


def test_history_denominators_and_tail(repo):
    init(repo)
    for i in range(11):
        put(repo, f"lib/{i}.py", "pass")
    put(repo, "tests/test_first.py", "pass")
    commit(repo)
    put(repo, "lib/11.py", "pass")
    commit(repo)
    put(repo, "notes.md", "doc")
    commit(repo)
    put(repo, "lib/11.py", "x=2")
    commit(repo)
    put(repo, "lib/12.py", "pass")
    commit(repo)
    put(repo, "lib/0.py", "x=2")
    put(repo, "spec/example.rb", "pass")
    commit(repo)
    put(repo, "lib/1.py", "x=2")
    commit(repo)
    a = vb.scan(repo)["axis_a"]
    assert a["change_concentration"] == dict(percent=81.2, numerator=13, denominator=16, commits=7)
    assert a["repeated_changes"] == dict(percent=16.7, numerator=2, denominator=12, eligible_commits=2)
    assert a["test_co_change"] == dict(percent=33.3, numerator=2, denominator=6)


def test_git_history_limit_and_merges(repo):
    init(repo)
    # Create an actual graph with two parents, 101 main commits and a side commit.
    stream = []
    for i in range(1, 102):
        stream.append(f"commit refs/heads/main\nmark :{i}\ncommitter A <a@example.invalid> {1000000000+i} +0000\ndata 1\nx\n"
                      f"M 100644 inline x{i}.py\ndata 1\nx\n\n")
    stream += ["commit refs/heads/side\nmark :102\ncommitter A <a@example.invalid> 1000000102 +0000\ndata 1\ny\nfrom :100\nM 100644 inline side.py\ndata 1\ny\n\n",
               "commit refs/heads/main\ncommitter A <a@example.invalid> 1000000103 +0000\ndata 1\nz\nfrom :101\nmerge :102\nM 100644 inline merge.py\ndata 1\nz\n\n"]
    git(repo, "fast-import", "--quiet", data="".join(stream).encode())
    commits = vb.history(repo)
    assert len(commits) == 100
    assert {"side.py"} in commits and {"x101.py"} in commits
    assert all("merge.py" not in c and "x1.py" not in c for c in commits)


def test_shallow_and_unborn(repo):
    init(repo)
    assert vb.history(repo) is None
    put(repo, "code.py", "pass")
    commit(repo)
    put(repo, ".git/shallow", git(repo, "rev-parse", "HEAD").decode())
    assert vb.scan(repo)["axis_a"]["change_concentration"] == "unknown"


def test_empty_commits_and_packed_refs(repo):
    init(repo)
    put(repo, "space name.py", "pass")
    commit(repo)
    commit(repo)
    git(repo, "pack-refs", "--all")
    assert vb.history(repo) == [{"space name.py"}, set()]
    assert vb.changes(vb.history(repo))["repeated_changes"]["percent"] == "unknown"


@pytest.mark.parametrize("name", ["lib/test_unit.py", "lib/add_test.go", "tests/a.js",
                                  "src/__tests__/a.ts", "spec/thing.rb"])
def test_test_paths_are_not_source(name):
    a = vb.changes([{"app.py", name}, {name}])
    assert a["test_co_change"] == dict(numerator=1, denominator=1, percent=100)
    assert a["change_concentration"]["denominator"] == 1


def test_unique_path_repeat_once():
    a = vb.changes([{"hot.rs"}] * 8 + [{"tail.rs"}] * 2)
    assert a["repeated_changes"] == dict(percent=100, numerator=1, denominator=1, eligible_commits=5)


def test_ast_boundaries_and_errors(repo):
    put(repo, "bad.py", "if ???")
    assert vb.python_exposure({"bad.py": repo / "bad.py"}) == "unknown"
    put(repo, "app.py", "def at_limit():\n" + "    x = 1\n" * 60 +
        "async def over_limit():\n" + "    y = 2\n" * 61)
    put(repo, "nested.py", "def f():\n    if True:\n        for x in []:\n            with x:\n                pass")
    put(repo, "vendor/ignored.py", "def huge():\n" + "    pass\n" * 100)
    assert vb.scan(repo)["axis_a"]["python_ast_exposure"] == dict(
        parsed_files=2, skipped_files=1, max_function_body_lines=61, functions_over_60=1,
        max_nesting_depth=3, silent_exception_swallows=0)


def test_silent_exceptions_and_real_annotations(repo):
    put(repo, "handlers.py", """
def read(values):
    for value in values:
        try: parse(value)
        except ValueError: continue
        except TypeError: pass
        except RuntimeError: return
        except IndexError: return None
        except KeyError: return []
        except LookupError: return False
        except AssertionError: return "# intentional-fallback"
        except NameError: return result
        except ImportError:  # intentional-fallback
            pass
        except OSError: return 0  # intentional-fallback
        except Exception:
            log()
            return
""")
    assert vb.scan(repo)["axis_a"]["python_ast_exposure"]["silent_exception_swallows"] == 6


def test_instruction_bytes_links_and_commands(repo):
    texts = {
        "AGENTS.md": "Run pytest -q. [Guide](docs/a%20b.md#here) · [broken](gone.md)",
        "CLAUDE.md": "[URL](https://example.invalid) [anchor](#top)",
        ".cursorrules": "[escape](../missing)",
        ".github/copilot-instructions.md": "[local](../AGENTS.md)",
        ".claude/rules/build.md": "[dead](bad.md) [good](../../AGENTS.md)",
    }
    for name, body in texts.items():
        put(repo, name, body)
    put(repo, "docs/a b.md", "# Here")
    put(repo, ".claude/rules/sub/ignored.md", "do not count")
    assert vb.scan(repo)["axis_a"]["ai_instruction_hygiene"] == dict(
        files=5, total_bytes=sum(len(t.encode()) for t in texts.values()),
        broken_relative_links=3, verification_commands=True)


def test_supported_ci(repo):
    put(repo, ".github/workflows/check.yml", "steps:\n  - run: python -m pytest\n  - run: mypy .")
    put(repo, ".gitlab-ci.yml", "publish:\n  script: npm publish")
    put(repo, ".pre-commit-config.yaml", "repos:\n  - repo: local\n    hooks:\n    - id: ruff")
    assert vb.scan(repo)["axis_a"]["ci_presence"] == dict(
        systems=["GitHub Actions", "GitLab CI", "pre-commit"],
        invocations=["lint", "release", "test", "typecheck"])


def test_unsupported_ci_and_incomplete_scan(repo):
    put(repo, "Jenkinsfile", "stage('legacy') {}")
    result = vb.scan(repo)
    assert result["axis_a"]["ci_presence"] == "unknown"
    assert result["axis_b"]["unknown"] == 7
    assert result["axis_b"]["covered"] == 0
    put(repo, "AGENTS.md", "x" * (vb.MAX_BYTES + 1))
    result = vb.scan(repo)
    assert result["axis_a"]["ai_instruction_hygiene"] == "unknown"
    assert result["axis_b"]["unknown"] == 12


# Each convention is independently testable. There are no product-specific manifests.
HOMEGROWN = {
    "task_contract": {".github/pull_request_template.md": "## Acceptance criteria\n- [ ] Reproduce the fix"},
    "decision_reopen": {"docs/adr/001-storage.md": "Revisit when writes exceed capacity."},
    "instruction_budget": {"CONTRIBUTING.md": "Keep instructions below 8192 bytes."},
    "work_items": {".github/ISSUE_TEMPLATE/change.yml": "name: Change\ndescription: Track a change"},
    "file_scope": {"docs/boundaries.md": "Allowed paths: api/**"},
    "scope_enforcement": {".github/workflows/paths.yml":
                          "steps:\n  - run: git diff --name-only HEAD~ | grep -v '^api/' && exit 1"},
    "execution_isolation": {"scripts/setup.sh": "git worktree add ../worker"},
    "independent_review": {".github/CODEOWNERS": "/api/ @team/reviewers",
                           "branch-protection.json": '{"required_approving_review_count":1}'},
    "release_policy": {"RELEASING.md": "A maintainer approves each candidate."},
    "required_evidence": {"docs/build.md": "Required evidence: test report and build log."},
    "blocking_verdict": {"docs/checks.md": "Checks must pass before promotion."},
    "offline_receipt": {"docs/supply-chain.md": "Sign an SBOM with Sigstore."},
}


@pytest.mark.parametrize("key", sorted(KEYS))
def test_individual_control(repo, key):
    for path, body in HOMEGROWN[key].items():
        put(repo, path, body)
    assert controls(repo)[key] == "configured"


def test_reference_non_vendor_and_upgrade(repo):
    before = vb.scan(repo)
    assert before["axis_b"]["covered"] == 0
    for files in HOMEGROWN.values():
        for path, body in files.items():
            put(repo, path, body)
    after = vb.scan(repo)
    assert after["axis_b"]["covered"] == 12
    assert after["axis_b"]["controls"] == dict.fromkeys(KEYS, "configured")
    assert list(after["axis_b"]["layers"].values()) == [4, 4, 4]
    assert after["axis_b"]["unknown"] == 0
    assert "0/12" in vb.terminal(before) and "12/12" in vb.terminal(after)
    assert "- [ ]" not in vb.checklist(after["axis_b"]["controls"])


@pytest.mark.parametrize("term", ["SLSA", "Sigstore", "Ed25519", "SBOM"])
def test_equivalent_signing_conventions(repo, term):
    put(repo, "shipping.md", f"Generate {term} attestations.")
    assert controls(repo)["offline_receipt"] == "configured"


def test_owners_alone_and_disabled_rule(repo):
    put(repo, "CODEOWNERS", "* @someone")
    put(repo, "protection.json", '{"required_approving_review_count":0}')
    assert controls(repo)["independent_review"] == "missing"


def test_artifacts_vs_configuration_and_self_reports(repo):
    put(repo, "RELEASING.md", "Provide signed receipts.")
    put(repo, "attestation.json", '{"payload":"x","signatures":[]}')
    put(repo, "result.json", '{"control":"task_contract","result":"passed"}')
    (repo / "receipt.json").write_bytes(vb.receipt_bytes(dict.fromkeys(KEYS, "demonstrated")))
    initial = controls(repo)
    assert "demonstrated" not in initial.values()
    put(repo, "check.json", json.dumps(dict(control="task_contract", result="passed", sha256="e"*64)))
    put(repo, "attestation.json", '{"payload":"data","signatures":[{"sig":"signature"}]}')
    after = controls(repo)
    assert after["task_contract"] == after["offline_receipt"] == "demonstrated"
    assert after["work_items"] == "missing"
    put(repo, "attestation.json", '{"bomFormat":"CycloneDX","components":[{"name":"pkg"}]}')
    assert controls(repo)["offline_receipt"] == "demonstrated"


def test_deterministic_checklist(repo):
    put(repo, "Jenkinsfile", "legacy")
    put(repo, "TASKS.md", "one")
    result = controls(repo)
    text = vb.checklist(result)
    assert text == vb.checklist(dict(reversed(list(result.items()))))
    assert "Work items" not in text and "(unknown)" in text and "(missing)" in text
    assert text.count("- [ ]") == text.count("Scope call") == 11


def test_local_outputs_do_not_improve_coverage(repo):
    baseline = vb.scan(repo)
    assert vb.main([str(repo), "--checklist", str(repo / "day.md"),
                    "--export", str(repo / "config.json"), "--html", str(repo / "report.html")]) == 0
    put(repo, "settings/snapshot.json", json.dumps(baseline))
    put(repo, "review/topics.json", json.dumps({"topics": sorted(KEYS)}))
    assert vb.scan(repo) == baseline


def test_no_credit_for_generic_prose_or_empty_evidence(repo):
    put(repo, "CONTRIBUTING.md", "Every change must include a title.")
    put(repo, "evidence.json", '{"bomFormat":"CycloneDX","components":[{}]}')
    put(repo, ".github/workflows/whitespace.yml", "steps:\n  - run: git diff --check || exit 1")
    result = controls(repo)
    for key in ("required_evidence", "offline_receipt", "scope_enforcement"):
        assert result[key] == "missing"


def test_partial_history_failure_is_unknown(repo, monkeypatch):
    init(repo)
    put(repo, "tasks.md", "Handle the new request")
    commit(repo)
    monkeypatch.setattr(vb.shutil, "which", lambda name: None)
    result = vb.scan(repo)
    assert result["axis_a"]["change_concentration"] == "unknown"
    assert result["axis_b"]["controls"]["work_items"] == "configured"


def test_closed_schema_hash_and_zero_leak(repo, tmp_path):
    init(repo)
    secrets = ["secret-warehouse", "hidden_widget.py", "author@example.invalid",
               "proprietary_lambda", "customer_invoice", "do not ship until Tuesday"]
    put(repo, "hidden_widget.py", "def proprietary_lambda(customer_invoice): return 24")
    put(repo, "AGENTS.md", "Run pytest. Contact author@example.invalid.")
    commit(repo, secrets[-1])
    secrets.append(git(repo, "rev-parse", "HEAD").decode().strip())
    target = tmp_path / "receipt.json"
    assert vb.main([str(repo), "--export", str(target)]) == 0
    data = target.read_bytes()
    receipt = json.loads(data)
    assert set(receipt) == {"schema", "ruleset", "controls"}
    assert receipt["schema"] == "verification-baseline/1" and receipt["ruleset"] == "0.1.0"
    assert set(receipt["controls"]) == KEYS and set(receipt["controls"].values()) <= STATES
    assert data == json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    for secret in secrets + ["AGENTS.md", "axis_a", "timestamp", str(repo), "pytest"]:
        assert secret.encode() not in data
    digest = tmp_path / "receipt.json.sha256"
    assert digest.read_text().strip() == hashlib.sha256(data).hexdigest()
    result = cli("--verify-receipt", target)
    assert result.returncode == 0
    assert "verifies content integrity only; self-reported local output" in result.stdout
    target.write_bytes(data.replace(b"missing", b"unknown", 1))
    assert cli("--verify-receipt", target).returncode == 1
    digest.unlink()
    assert not vb.verify(target)


@pytest.mark.parametrize("attack", ["extra", "removed", "state", "key", "schema", "version",
                                    "whitespace", "duplicate", "not-json", "array"])
def test_structural_tampering_even_with_new_digest(tmp_path, attack):
    target = tmp_path / "receipt.json"
    obj = json.loads(vb.receipt_bytes(dict.fromkeys(KEYS, "missing")))
    if attack == "extra":
        obj["timestamp"] = "now"
    elif attack == "removed":
        del obj["controls"]["task_contract"]
    elif attack == "state":
        obj["controls"]["task_contract"] = "partial"
    elif attack == "key":
        obj["controls"]["other"] = "missing"
    elif attack == "schema":
        obj["schema"] = "verification-baseline/2"
    elif attack == "version":
        obj["ruleset"] = "0.1.1"
    raw = vb.canonical(obj)
    if attack == "duplicate":
        raw = b'{"ruleset":"0.1.0",' + raw[1:]
    elif attack == "whitespace":
        raw += b"\n"
    elif attack == "not-json":
        raw = b"\xff"
    elif attack == "array":
        raw = b"[]"
    target.write_bytes(raw)
    vb.sidecar(target).write_text(hashlib.sha256(raw).hexdigest())
    assert not vb.verify(target)


def test_topics_never_scan_or_infer(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vb, "scan", lambda _: pytest.fail("unexpected scan"))
    target = tmp_path / "topics.json"
    args = ["nonexistent", "--export-topics-only", str(target)]
    assert vb.main(args) == 0
    assert json.loads(target.read_bytes()) == {"topics": []}
    assert vb.main(args + ["--topic", "file_scope", "--topic", "task_contract",
                           "--topic", "file_scope"]) == 0
    assert json.loads(target.read_bytes()) == {"topics": ["task_contract", "file_scope"]}
    assert capsys.readouterr().out == ""
    assert list(tmp_path.iterdir()) == [target]
    for extra in (["--topic", "private text"], ["--json"], ["--export", "out"]):
        with pytest.raises(SystemExit):
            vb.main(args + extra)


def test_cli_json_html_checklist_and_errors(repo, tmp_path):
    put(repo, "AGENTS.md", "<script>danger()</script> Run pytest")
    target = tmp_path / "private.html"
    checklist = tmp_path / "day.md"
    proc = cli(repo, "--json", "--html", target, "--checklist", checklist)
    assert proc.returncode == 0, proc.stderr
    private = json.loads(proc.stdout)
    assert private["axis_a"]["ai_instruction_hygiene"]["verification_commands"]
    assert private["axis_b"]["unknown"] == 0
    page = target.read_text(encoding="utf-8")
    assert page == vb.report(private)
    assert "Engineering Verification Gap Report" in page and "@media print" in page
    assert "No source uploaded · Self-reported local scan · Financial impact requires your team's measured review rates" in page
    assert all(color in page for color in ("#FAFAF7", "#0B3D36", "#0B1320", "#F59E0B"))
    assert page.count("https://") == 1 and 'href="https://tldr-g.ai/booking"' in page
    assert not any(token in page for token in ("<script", "danger", "<link", "src=", "url(", "@@"))
    assert checklist.read_text(encoding="utf-8").count("- [ ]") == 12
    assert cli(repo, "--html", target, "--export", target).returncode == 2
    assert cli(repo / "missing").returncode == 2


def test_git_hardening_and_no_repository_execution(repo, tmp_path, monkeypatch):
    init(repo)
    marker = tmp_path / "unexpected"
    program = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
    for filename in ["setup.py", "conftest.py", "sitecustomize.py", "subprocess.py", "tests/test_bad.py"]:
        put(repo, filename, program)
    put(repo, ".gitattributes", "*.py diff=bad")
    commit(repo)
    malicious = f"touch '{marker.as_posix()}'"
    for setting in ["diff.bad.command", "diff.bad.textconv", "diff.external", "core.fsmonitor"]:
        git(repo, "config", setting, malicious)
    put(repo, ".git/hooks/post-checkout", "#!/bin/sh\n" + malicious).chmod(0o755)
    put(repo, ".git/config", "[invalid config\n")
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", malicious)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    monkeypatch.setenv("GIT_DIR", str(tmp_path))
    calls = []
    real = subprocess.run

    def observed(cmd, **kwargs):
        calls.append(cmd)
        assert kwargs["env"]["GIT_NO_LAZY_FETCH"] == "1"
        assert kwargs["env"]["GIT_ALLOW_PROTOCOL"] == ""
        assert "GIT_EXTERNAL_DIFF" not in kwargs["env"]
        assert "GIT_CONFIG_COUNT" not in kwargs["env"]
        assert Path(kwargs["cwd"]).resolve() != repo
        assert {"--no-ext-diff", "--no-textconv", "core.fsmonitor=false", "diff.external="} <= set(cmd)
        return real(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", observed)
    scanned = vb.scan(repo)
    assert scanned["axis_a"]["change_concentration"]["commits"] == 1
    assert scanned["axis_a"]["python_ast_exposure"]["parsed_files"] == 5
    assert len(calls) == 1 and not marker.exists()


def test_no_alternate_object_store_or_gitfile(repo, tmp_path, monkeypatch):
    init(repo)
    commit(repo)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("unexpected Git invocation"))
    put(repo, ".git/objects/info/alternates", "../outside")
    assert vb.history(repo) is None
    other = tmp_path / "other"
    put(other, ".git", "gitdir: ../outside")
    assert vb.history(other) is None


def example_repository(repo):
    """A small parcel service with churn, uneven tests and incomplete release policy."""
    init(repo)
    for name in ("address", "billing", "carrier", "events", "labels", "manifest", "rates",
                 "routing", "storage", "tracking", "validation", "zones"):
        put(repo, f"parcel/{name}.py", f'def read_{name}(shipment):\n    return shipment.get("{name}")\n')
    put(repo, "tests/test_rates.py", 'from parcel.rates import rate\n\ndef test_local():\n    assert rate(2) == 8\n')
    put(repo, "parcel/rates.py", "def rate(weight):\n    return 4 * weight\n")
    put(repo, ".github/pull_request_template.md", "## Acceptance criteria\n- [ ] Link regression test\n## Linked issue")
    put(repo, ".github/CODEOWNERS", "/parcel/ @logistics/core")
    put(repo, "branch-protection.json", '{"required_approving_review_count": 1}')
    put(repo, "AGENTS.md", "Run python -m pytest before review. Allowed paths: parcel/ and tests/.\n"
        "See [rates](docs/rates.md) and [zones](docs/zones.md).")
    put(repo, "docs/rates.md", "Round weight to the next unit before applying a rate.")
    put(repo, ".github/workflows/check.yml",
        "name: parcel checks\non: push\njobs:\n  unit:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - uses: actions/checkout@v4\n      - run: python -m pytest --junitxml=tests.xml\n"
        "      - run: ruff check parcel\n      - uses: actions/upload-artifact@v4\n"
        "        with:\n          path: tests.xml\n")
    commit(repo, "Introduce parcel quoting and label workflow")
    put(repo, "parcel/routing.py", "def route(row):\n    try:\n        return row['zone']\n    except KeyError:\n        return None\n")
    commit(repo, "Keep records with an unset zone")
    put(repo, "parcel/rates.py", "def rate(weight):\n    return max(5, 4 * weight)\n")
    commit(repo, "Apply a minimum fee")
    put(repo, "parcel/labels.py", "def label(row):\n    return row['id'].strip()\n")
    put(repo, "tests/test_labels.py", "from parcel.labels import label\n\ndef test_id():\n    assert label({'id':' A '}) == 'A'\n")
    commit(repo, "Trim label identifiers")
    put(repo, "parcel/rates.py", "from math import ceil\n\ndef rate(weight):\n    return max(5, 4 * ceil(weight))\n")
    commit(repo, "Round billable weight")
    put(repo, "docs/rates.md", "Round up. Minimum fee applies even to samples.")
    commit(repo, "Clarify the minimum rate")
    put(repo, "parcel/routing.py", "def route(row):\n    try:\n        if row['zone']:\n            return row['zone'].upper()\n    except KeyError:\n        return None\n")
    commit(repo, "Normalize zone identifiers")
    put(repo, "parcel/labels.py", "def label(row):\n    return str(row['id']).strip()\n")
    put(repo, "tests/test_labels.py", "from parcel.labels import label\n\ndef test_id():\n    assert label({'id':42}) == '42'\n")
    commit(repo, "Allow numeric identifiers")
    put(repo, "RELEASING.md", "The duty engineer approves a candidate after staging a test shipment.")
    commit(repo, "Document release approval")


def generate_examples(directory):
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        example_repository(Path(tmp))
        receipt = directory / "sample-receipt.json"
        assert vb.main([tmp, "--html", str(directory / "sample-gap-report.html"),
                        "--export", str(receipt)]) == 0
        vb.sidecar(receipt).replace(receipt.with_suffix(".sha256"))
        assert vb.verify(receipt)


def test_examples_match_fresh_synthetic_scan(tmp_path):
    generate_examples(tmp_path)
    for name in ("sample-gap-report.html", "sample-receipt.json", "sample-receipt.sha256"):
        assert (ROOT / "examples" / name).read_bytes() == (tmp_path / name).read_bytes()

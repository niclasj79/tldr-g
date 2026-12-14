#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verification Baseline. Only read local data. Only run trusted Git plumbing."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import hashlib
import html
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tokenize
from urllib.parse import unquote
import warnings

VERSION = "0.1.0"
SCHEMA = "verification-baseline/1"
UNKNOWN = "unknown"
STATES = ("demonstrated", "configured", "missing", UNKNOWN)
LAYERS = {
    "Research Factory": ("task_contract", "decision_reopen", "instruction_budget", "work_items"),
    "Swarm Factory": ("file_scope", "scope_enforcement", "execution_isolation", "independent_review"),
    "Release Check": ("release_policy", "required_evidence", "blocking_verdict", "offline_receipt"),
}
CONTROLS = tuple(key for group in LAYERS.values() for key in group)
EXERCISES = {
    "task_contract": ("Write acceptance criteria and an explicit non-goal for one change.",
                      "Who accepts the result and which check proves it?"),
    "decision_reopen": ("Add a revisit trigger and owner to a decision record.",
                        "Which new evidence should reopen the decision?"),
    "instruction_budget": ("Set a byte limit and measure the active instruction files.",
                           "Which files load together and who approves exceptions?"),
    "work_items": ("Split a change into two linked tickets with owners and exit criteria.",
                   "Where can reviewers trace each ticket to its change?"),
    "file_scope": ("List allowed paths and one forbidden path for a sample ticket.",
                   "How do contributors request a scope change?"),
    "scope_enforcement": ("Exercise a path guard with an out-of-scope change in a sandbox.",
                          "Which check rejects the change before merge?"),
    "execution_isolation": ("Design a disposable worktree or container per worker.",
                            "Which credentials, caches and files remain shared?"),
    "independent_review": ("Assign a second reviewer and require approval on a protected path.",
                           "Can the author approve or bypass their own change?"),
    "release_policy": ("Draft a release gate with an owner and an exception process.",
                       "Who can authorize an exception and where is it recorded?"),
    "required_evidence": ("List required artifacts and link one test report to a build.",
                          "What happens when an artifact is missing or stale?"),
    "blocking_verdict": ("Rehearse a failing check and record the blocked release.",
                         "Which failure must stop promotion automatically?"),
    "offline_receipt": ("Verify a signed manifest against a trusted key while offline.",
                        "How are the artifact digest and signer identity checked?"),
}
SKIP = {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
        ".tox", ".pytest_cache", "vendor", "build", "dist", "target", ".mypy_cache"}
SOURCE = set("py pyi js jsx ts tsx mjs cjs java kt kts go rs rb php swift c cc cpp cxx h hpp "
             "cs fs scala sh bash ps1 sql vue svelte dart ex exs lua r m mm clj hs zig".split())
MAX_BYTES = 2 * 1024 * 1024


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def regular(path):
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and not linked(info)


def read_small(path, limit=MAX_BYTES):
    if not regular(path):
        raise ValueError("not a regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("size limit")
    return data


def inventory(root):
    """Build a local link index without following symlinks, junctions or special files."""
    files, names, pending = {}, {""}, [root]
    incomplete = False
    while pending:
        directory = pending.pop()
        try:
            for path in directory.iterdir():
                name = path.relative_to(root).as_posix()
                info = path.lstat()
                if linked(info) or path.name.lower() == ".git":
                    continue
                names.add(name)
                if stat.S_ISDIR(info.st_mode) and path.name.lower() not in SKIP:
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    files[name] = path
        except OSError:
            incomplete = True
    return files, names, incomplete


def head_id(gitdir):
    """Read only local loose/packed refs. Never feed untrusted config to Git."""
    head = read_small(gitdir / "HEAD", 4096).strip()
    if head.startswith(b"ref: "):
        ref = head[5:]
        if not re.fullmatch(rb"refs/[\w./-]+", ref):
            raise ValueError
        path = gitdir
        for part in ref.decode("ascii").split("/"):
            if not part or part.endswith(".") or part.startswith("."):
                raise ValueError
            path /= part
            try:
                if linked(path.lstat()):
                    raise ValueError
            except FileNotFoundError:
                break
        try:
            head = read_small(path, 256).strip()
        except FileNotFoundError:
            rows = read_small(gitdir / "packed-refs", 16 * MAX_BYTES).splitlines()
            head = next((line.split(b" ")[0] for line in rows if line.endswith(b" " + ref)), b"")
    if not re.fullmatch(rb"(?:[a-f0-9]{40}|[a-f0-9]{64})", head):
        raise ValueError
    return head.decode("ascii")


def history(root):
    """Use a disposable bare repository with no remotes, hooks, attributes or worktree."""
    gitdir = root / ".git"
    try:
        if linked(gitdir.lstat()) or not gitdir.is_dir() or os.path.lexists(gitdir / "shallow"):
            return None
        oid = head_id(gitdir)
        objects = gitdir / "objects"
        if not local_objects(objects):
            return None
        binary = shutil.which("git.exe" if os.name == "nt" else "git")
        if not binary or Path(binary).resolve().is_relative_to(root):
            return None
        git = str(Path(binary).resolve())
        with tempfile.TemporaryDirectory(prefix="baseline-") as tmp:
            bare = Path(tmp)
            (bare / "refs").mkdir()
            (bare / "HEAD").write_text(oid + "\n", encoding="ascii")
            if len(oid) == 64:
                (bare / "config").write_text(
                    "[core]\nrepositoryformatversion=1\n[extensions]\nobjectformat=sha256\n",
                    encoding="ascii")
            env = {k: v for k, v in os.environ.items()
                   if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE"}}
            env.update(GIT_OBJECT_DIRECTORY=str(objects), GIT_CONFIG_NOSYSTEM="1",
                       GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1", GIT_NO_LAZY_FETCH="1",
                       GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="",
                       GIT_TERMINAL_PROMPT="0", HOME=tmp, LC_ALL="C")
            command = [git, "--no-pager", "--git-dir=" + tmp,
                       "-c", "core.hooksPath=" + str(bare / "disabled"),
                       "-c", "core.fsmonitor=false", "-c", "diff.external=",
                       "log", "--no-merges", "-100", "--no-renames", "--no-ext-diff",
                       "--no-textconv", "--no-notes", "--no-show-signature", "--root",
                       "--name-only", "-z", "--format=%x00/%x00", oid, "--"]
            data = subprocess.run(command, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  check=True, timeout=30).stdout
        # A single slash cannot be a Git path. Preserve newlines in filenames.
        commits = [set(os.fsdecode(p) for p in chunk.removeprefix(b"\0").removeprefix(b"\n")
                       .split(b"\0") if p) for chunk in data.split(b"\0/\0")[1:]]
        return commits[::-1] or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def local_objects(objects):
    """Reject alternate stores and filesystem redirects before letting Git read objects."""
    if linked(objects.lstat()):
        return False
    pending = [objects]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if entry.name.lower() in {"alternates", "http-alternates"}:
                    return False
                if entry.is_symlink() or os.name == "nt" and linked(entry.stat(follow_symlinks=False)):
                    return False
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                elif not entry.is_file(follow_symlinks=False):
                    return False
    return True


def ratio(numerator, denominator, **extra):
    return {"numerator": numerator, "denominator": denominator,
            "percent": round(100 * numerator / denominator, 1) if denominator else UNKNOWN, **extra}


def changes(commits):
    keys = ("change_concentration", "repeated_changes", "test_co_change")
    if not commits:
        return dict.fromkeys(keys, UNKNOWN)
    sources, paired = [], 0
    for commit in commits:
        paths, tested = set(), False
        for name in commit:
            path = PurePosixPath(name.lower())
            if SKIP.intersection(path.parts[:-1]):
                continue
            if ({"tests", "__tests__", "spec"}.intersection(path.parts[:-1])
                    or path.name.startswith("test_") or "_test." in path.name):
                tested = True
            elif path.suffix[1:] in SOURCE:
                paths.add(name)
        sources.append(paths)
        paired += bool(paths) and tested
    touches = Counter(name for paths in sources for name in paths)
    eligible, repeated = set(), set()
    for i, paths in enumerate(sources[:-5]):
        eligible.update(paths)
        repeated.update(paths.intersection(set().union(*sources[i+1:i+6])))
    return dict(zip(keys, (
        ratio(sum(count for _, count in touches.most_common(10)), sum(touches.values()),
              commits=len(commits)),
        ratio(len(repeated), len(eligible), eligible_commits=max(0, len(commits)-5)),
        ratio(paired, sum(map(bool, sources))),
    )))


FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
BLOCK = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith,
         ast.Match, getattr(ast, "TryStar", ast.Try))


def degenerate(node):
    if isinstance(node, (ast.Pass, ast.Continue)):
        return True
    if isinstance(node, ast.Return):
        value = node.value
        return (value is None or isinstance(value, ast.Constant) and not value.value
                or isinstance(value, (ast.Tuple, ast.List, ast.Set)) and not value.elts
                or isinstance(value, ast.Dict) and not value.keys)
    return False


def python_stats(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(data)
    marks = {tok.start[0] for tok in tokenize.tokenize(io.BytesIO(data).readline)
             if tok.type == tokenize.COMMENT and re.match(r"#\s*intentional-fallback\b", tok.string)}
    sizes, depth, silent = [], 0, 0
    pending = [(tree, 0)]
    while pending:
        node, level = pending.pop()
        if isinstance(node, FUNCTION):
            sizes.append(node.end_lineno - node.body[0].lineno + 1)
            level = 0
        if isinstance(node, BLOCK):
            level += 1
            depth = max(depth, level)
        if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and degenerate(node.body[0]):
            if not any(node.lineno <= line <= node.end_lineno for line in marks):
                silent += 1
        pending.extend((child, level) for child in ast.iter_child_nodes(node))
    return max(sizes, default=0), sum(size > 60 for size in sizes), depth, silent


def python_exposure(files):
    stats = []
    skipped = 0
    for name, path in files.items():
        if name.lower().endswith(".py"):
            try:
                stats.append(python_stats(read_small(path)))
            except (OSError, SyntaxError, UnicodeError, LookupError, ValueError, RecursionError,
                    tokenize.TokenError, OverflowError):
                skipped += 1
    if not stats:
        return UNKNOWN
    sizes, long, depth, silent = zip(*stats)
    return dict(parsed_files=len(stats), skipped_files=skipped, max_function_body_lines=max(sizes),
                functions_over_60=sum(long), max_nesting_depth=max(depth),
                silent_exception_swallows=sum(silent))


COMMANDS = {
    "test": r"pytest|unittest|(?:npm|pnpm|yarn|bun)(?: run)? test|(?:go|cargo|dotnet|mvn|make|gradle) test|jest|vitest|rspec|tox",
    "lint": r"ruff(?: check)?|flake8|eslint|pylint|golangci-lint|pre-commit run|(?:npm run|make|yarn|pnpm) lint|cargo clippy",
    "typecheck": r"mypy|pyright|tsc|(?:npm run|make|yarn|pnpm) typecheck|cargo check",
    "release": r"semantic-release|gh release|(?:cargo|npm|dotnet) publish|twine upload|make release|goreleaser|release-please|action-gh-release",
}
INSTRUCTIONS = {"agents.md", "claude.md", ".cursorrules", ".github/copilot-instructions.md"}
CI_ROOT = {".gitlab-ci.yml": "GitLab CI", ".gitlab-ci.yaml": "GitLab CI",
           ".pre-commit-config.yaml": "pre-commit", ".pre-commit-config.yml": "pre-commit"}
UNSUPPORTED = {"jenkinsfile", ".travis.yml", ".circleci/config.yml", "azure-pipelines.yml",
               "bitbucket-pipelines.yml", ".drone.yml", ".buildkite/pipeline.yml"}


def commands(text):
    return [kind for kind, pattern in COMMANDS.items()
            if re.search(r"(?<![\w-])(?:" + pattern + r")(?![\w-])", text, re.I)]


def instruction(name):
    return name in INSTRUCTIONS or re.fullmatch(r"\.claude/rules/[^/]+\.md", name)


def ci_kind(name):
    if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", name):
        return "GitHub Actions"
    return CI_ROOT.get(name)


def broken_links(name, text, names):
    count = 0
    for target in re.findall(r"!?\[[^\]\n]*\]\(\s*<?([^\s)>]+)", text):
        target = unquote(re.split("[?#]", target)[0]).replace("\\", "/")
        if not target or target.startswith("/") or re.match(r"^[\w+.-]+:", target):
            continue
        parts = list(PurePosixPath(name).parent.parts)
        for part in PurePosixPath(target).parts:
            if part == ".." and parts:
                parts.pop()
            elif part == "..":
                count += 1
                break
            else:
                parts.append(part)
        else:
            count += "/".join(parts) not in names
    return count


def proof(data):
    """Recognize structured artifacts only. No claims about signer authenticity."""
    if not isinstance(data, dict):
        return set()
    result = set()
    if (data.get("control") in CONTROLS and data.get("result") == "passed"
            and isinstance(data.get("sha256"), str) and re.fullmatch("[0-9a-f]{64}", data["sha256"])):
        result.add(data["control"])
    for matches, items in ((data.get("bomFormat") == "CycloneDX", data.get("components")),
                           (str(data.get("spdxVersion", "")).startswith("SPDX-"), data.get("packages"))):
        if matches and isinstance(items, list) and any(
                isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]
                for item in items):
            result.add("offline_receipt")
    if (isinstance(data.get("payload"), str) and data["payload"]
            and isinstance(data.get("signatures"), list)
            and any(isinstance(s, dict) and isinstance(s.get("sig"), str) and s["sig"]
                    for s in data["signatures"])):
        result.add("offline_receipt")
    return result


def signals(name, text, ci):
    """Match within a file. Only reviewer requirements may pair with a separate owner map."""
    path = PurePosixPath(name)
    words = re.sub(r"[_-]+", " ", text.lower())
    descriptor = re.sub(r"[_-]+", " ", name)
    hits = set()

    def has(pattern):
        return bool(re.search(pattern, words))

    if has(r"\b(acceptance criteria|definition of done|success criteria|task contract)\b"):
        hits.add("task_contract")
    if (re.search(r"(?:^|[/ ])(?:adrs?|rfcs?|decisions?)(?:\d|\b)", descriptor)
            or has(r"\b(decision record|reopen decision|decision reopen)\b")) and has(
                r"\b(reopen|revisit|reconsider|supersed\w*|review trigger|acceptance criteria)\b"):
        hits.add("decision_reopen")
    if has(r"\b(?:instructions?|agents\.md|claude\.md|context|prompts?)\b.{0,55}\b(?:budget|max\w*|limit|\d+ ?(?:bytes|tokens|kb|lines))\b"
           r"|\b(?:max\w*|limit|budget)\b.{0,30}\binstructions?\b"):
        hits.add("instruction_budget")
    if (".github/issue_template/" in name or ".gitlab/issue_templates/" in name
            or path.name in {"tasks.md", "backlog.md", "work_items.md", "work-items.md"}
            or has(r"\b(work items?|issue tracker|ticket id|linked issue|issue number)\b")):
        hits.add("work_items")
    if has(r"\b(allowed (?:files|paths)|file scope|path allowlist|in scope files|files in scope|permitted paths)\b"):
        hits.add("file_scope")
    if ci or path.suffix in {".sh", ".ps1", ".bash"}:
        if (has(r"\b(?:git diff[^\n]*(?:name only|name status)|changed files|paths? filter|diff name only)\b")
                and has(r"\b(exit [1-9]|fail\b|reject|deny|forbidden|disallowed|allowed paths|allowlist|out of scope)\b")
                or has(r"\b(?:check|enforce|guard) (?:file )?(?:scope|paths)\b|\b(?:scope|path) guard\b")):
            hits.add("scope_enforcement")
    if has(r"\b(git worktree add|docker run|podman run|isolated (?:worktree|container|sandbox|runner|workspace)"
           r"|(?:worktree|container) per (?:task|worker|job|agent)|execution isolation)\b") or (
            ci and has(r"(?m)^\s*(?:container|image):\s*\S")):
        hits.add("execution_isolation")
    if path.name == "codeowners" and re.search(r"(?m)^\s*[^#\s]\S*\s+\S*@\S+", text):
        hits.add("owners")
    if has(r"\b(?:required (?:pull request )?reviews?|required reviewers?|required approving review count"
           r"|require code owner reviews?|approvals required)\b[\"']?\s*[:=]?\s*[1-9]"
           r"|\b(?:require code owner reviews?|required reviews?|required reviewers?)\b[\"']?\s*[:=]\s*(?:true|@|\[)"
           r"|\b(?:require[s]? (?:a |one |two )?(?:independent |peer |code owner )?(?:review|approval)|required reviewers)\b(?![\"']?\s*[:=]\s*(?:0|false))"):
        hits.add("review_rule")
    if has(r"\b(independent review required|independent approval required|mandatory peer review|two person review|requires independent review)\b"):
        hits.add("independent_review")
    if (path.stem in {"release", "releasing", "release_policy", "release-policy"}
            or has(r"\b(release (?:policy|gate|criteria|checklist|requirements|approval)|promotion policy|deployment gate)\b")):
        hits.add("release_policy")
    if has(r"\b(required (?:release )?(?:evidence|artifacts|checks|reports|status checks)|evidence required|must (?:attach|provide|include) .{0,30}(?:evidence|report|artifact|log)|"
           r"(?:evidence|artifacts|reports|checks) (?:are )?mandatory)\b") or (
            ci and has(r"upload artifact|artifacts:\s*|junitxml|junit:")):
        hits.add("required_evidence")
    if has(r"\b(blocking verdict|fail closed|block(?:s|ed)? (?:the )?(?:release|merge|deployment|promotion)"
           r"|must pass|required status checks|deny on failure|stop (?:the )?release)\b") or (
            ci and has(r"\b(?:exit [1-9]|allow failure:\s*false|continue on error:\s*false)\b")):
        hits.add("blocking_verdict")
    if has(r"\b(sbom|spdx|cyclonedx|slsa|sigstore|cosign|ed25519|signed (?:receipt|manifest|attestation)"
           r"|offline receipt|attest build provenance|provenance attestation)\b"):
        hits.add("offline_receipt")
    return hits


def inspect_files(files, names, incomplete):
    hits, artifacts, systems, actions = set(), set(), set(), set()
    size = broken = count = 0
    verified = unsupported = False
    partial_ci = partial_ai = False
    for name, path in files.items():
        lower = name.lower()
        ai, ci = instruction(lower), ci_kind(lower)
        unsupported |= lower in UNSUPPORTED
        if not (ai or ci or lower in UNSUPPORTED or path.name.lower() == "codeowners"
                or path.suffix.lower() in {".md", ".mdx", ".rst", ".yml", ".yaml", ".toml",
                                           ".json", ".sh", ".bash", ".ps1", ".txt"}):
            continue
        if lower.endswith(("package-lock.json", "pnpm-lock.yaml", "yarn.lock")):
            continue
        try:
            raw = read_small(path)
            body = raw.decode("utf-8-sig")
        except (OSError, ValueError):
            incomplete = True
            partial_ci |= bool(ci)
            partial_ai |= bool(ai)
            continue
        if body.startswith("# Day-1 workshop checklist\n\nVerification Baseline "):
            continue
        if ai:
            count += 1
            size += len(raw)
            broken += broken_links(name, body, names)
            verified |= bool(commands(body))
        if lower.endswith(".json"):
            try:
                data = json.loads(body)
            except (ValueError, RecursionError):
                continue
            # A saved report, receipt or topic selection is not evidence, regardless of its path.
            if not isinstance(data, dict) or (data.get("schema") == SCHEMA
                    or {"axis_a", "axis_b"} <= data.keys() or set(data) == {"topics"}):
                continue
            artifacts.update(proof(data))
            if not re.search(r"protection|ruleset|review|policy|settings|config", lower):
                continue
        if ci or lower.endswith((".sh", ".ps1", ".bash", ".yml", ".yaml", ".toml")):
            body = re.sub(r"(?m)^[ \t]*#.*$", "", body)
        if ci:
            systems.add(ci)
            actions.update(commands(body))
        if body.strip():
            hits.update(signals(lower, body, ci))
    if {"owners", "review_rule"} <= hits:
        hits.add("independent_review")
    ai_summary = UNKNOWN if partial_ai else dict(files=count, total_bytes=size,
                                                 broken_relative_links=broken,
                                                 verification_commands=verified)
    ci_summary = (dict(systems=sorted(systems), invocations=sorted(actions))
                  if systems and not partial_ci else UNKNOWN)
    controls = {}
    for key in CONTROLS:
        if key in artifacts:
            controls[key] = "demonstrated"
        elif key in hits:
            controls[key] = "configured"
        elif incomplete or (unsupported and key in {*LAYERS["Swarm Factory"][1:], *LAYERS["Release Check"]}):
            controls[key] = UNKNOWN
        else:
            controls[key] = "missing"
    return ai_summary, ci_summary, controls


def covered(controls, group=CONTROLS):
    return sum(controls[key] in ("configured", "demonstrated") for key in group)


def scan(root):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("expected a local directory")
    files, names, incomplete = inventory(root)
    ai, ci, controls = inspect_files(files, names, incomplete)
    exposure = changes(history(root))
    exposure.update(python_ast_exposure=python_exposure(files), ai_instruction_hygiene=ai,
                    ci_presence=ci)
    return {"ruleset": VERSION, "axis_a": exposure,
            "axis_b": {"controls": controls, "covered": covered(controls),
                       "unknown": list(controls.values()).count(UNKNOWN),
                       "layers": {k: covered(controls, v) for k, v in LAYERS.items()}}}

def count_label(number, noun):
    return f"{number} {noun}" + ("" if number == 1 else "s")


def observations(axis):
    for key, title, unit in (
        ("change_concentration", "Top-ten concentration", "source touches"),
        ("repeated_changes", "Repeated within five commits", "eligible source paths"),
        ("test_co_change", "Test co-change", "source-changing commits"),
    ):
        value = axis[key]
        if value == UNKNOWN:
            yield title, UNKNOWN
            continue
        percent = value["percent"]
        label = f"{percent:.1f}%" if percent != UNKNOWN else UNKNOWN
        detail = f"{value['numerator']}/{value['denominator']} {unit}"
        if "commits" in value:
            detail += " across " + count_label(value["commits"], "non-merge commit")
        if "eligible_commits" in value:
            detail += " in " + count_label(value["eligible_commits"], "complete window")
        yield title, f"{label} ({detail})"
    py = axis["python_ast_exposure"]
    yield "Python AST", UNKNOWN if py == UNKNOWN else (
        f"{py['parsed_files']} parsed, {py['skipped_files']} skipped · "
        f"longest body {py['max_function_body_lines']} lines · {py['functions_over_60']} over 60 · "
        f"depth {py['max_nesting_depth']} · {count_label(py['silent_exception_swallows'], 'silent handler')}")
    ai = axis["ai_instruction_hygiene"]
    yield "AI instructions", UNKNOWN if ai == UNKNOWN else (
        f"{count_label(ai['files'], 'file')} · {ai['total_bytes']} bytes · "
        f"{count_label(ai['broken_relative_links'], 'broken link')} · "
        f"verification commands {'found' if ai['verification_commands'] else 'not detected'}")
    ci = axis["ci_presence"]
    yield "CI & hooks", UNKNOWN if ci == UNKNOWN else (
        ", ".join(ci["systems"]) + " · " + (", ".join(ci["invocations"]) or "no recognized invocations"))


def title(key):
    return key.replace("_", " ").capitalize()


def terminal(result):
    b = result["axis_b"]
    lines = [f"Verification Baseline  {VERSION}", "", "Axis A  /  Verification exposure"]
    lines.extend(f"  {name:<30} {value}" for name, value in observations(result["axis_a"]))
    lines.extend(["", f"Axis B  /  Verification control coverage   {b['covered']}/12"
                  f"   ·   {b['unknown']} unknown"])
    for layer, keys in LAYERS.items():
        lines.append(f"  {layer:<20} {b['layers'][layer]}/4")
        lines.extend(f"    {key:<26} {b['controls'][key]}" for key in keys)
    return "\n".join(lines).replace("·", "|")


def checklist(controls):
    lines = ["# Day-1 workshop checklist", "", f"Verification Baseline {VERSION}", ""]
    for layer, keys in LAYERS.items():
        gaps = [k for k in keys if controls[k] in ("missing", UNKNOWN)]
        if gaps:
            lines.extend([f"## {layer}", ""])
        for key in gaps:
            task, question = EXERCISES[key]
            lines.extend([f"- [ ] **{title(key)}** ({controls[key]}) — {task}",
                          f"  - Scope call — {question}", ""])
    if covered(controls) == 12:
        lines.append("No missing or unknown controls. Confirm each configuration against a recent run.")
    return "\n".join(lines).rstrip() + "\n"


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Engineering Verification Gap Report</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#0B1320;background:#FAFAF7;font:16px/1.5 system-ui,sans-serif}
main{width:min(1040px,91%);margin:auto;padding:36px 0}header,section,footer{margin-bottom:40px}
.bar,.heading{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.bar,.label{font:700 .77rem/1.5 ui-monospace,monospace;text-transform:uppercase;letter-spacing:.11em}
.bar{border-bottom:2px solid #0B3D36;padding-bottom:14px;color:#0B3D36}
.brand{display:inline-flex;align-items:center;gap:12px}.brand svg{height:24px;width:auto;display:block}
.brand-sep{color:#9aa9a3;font-weight:400}
h1,h2,h3,p,dl,dd{margin:0}h1,h2{font-family:Georgia,serif;font-weight:400;line-height:1.04}
h1{font-size:clamp(2.6rem,6.6vw,5.4rem);letter-spacing:-.05em;max-width:16ch;margin:30px 0 18px}
h2{font-size:clamp(1.9rem,4vw,2.7rem);letter-spacing:-.03em}h3{font-size:1.04rem}
p{color:#415552;max-width:80ch;margin-top:12px}.label{color:#0B3D36;display:block;margin-bottom:8px}
dl{margin-top:20px;border-top:2px solid #0B3D36}dl div{display:grid;grid-template-columns:32% auto;gap:1em}
dl div,li,.step{border-bottom:1px solid #ced8d2;padding:13px 0;break-inside:avoid}
dt{font-weight:650}dd{font-variant-numeric:tabular-nums}.total{font:bold 2.4rem Georgia;color:#0B3D36}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:25px;margin-top:22px}
h3{border-top:4px solid #0B3D36;padding:13px 0}h3 span{float:right}ul{list-style:none;padding:0;margin:0}
li{display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;font-size:.88rem}
em{font:600 .76rem ui-monospace,monospace;background:#dcece5;color:#0B3D36;padding:4px 7px}
.missing{background:#ffedc7;color:#764100}.unknown{background:#e8e8e5;color:#414852}
.demonstrated{background:#0B3D36;color:white}.step{display:grid;grid-template-columns:2em 1fr;gap:10px}
.step span{font:bold 1.2rem Georgia;color:#805000}.step p{margin-top:3px}
footer{padding:28px;background:#0B3D36;color:#FAFAF7}footer p{color:inherit;margin:0 0 20px}
a{display:inline-block;color:#0B1320;background:#F59E0B;font-weight:700;text-decoration:none;padding:11px 18px}
a:hover,a:focus{text-decoration:underline}small{display:block;color:#415552}
@media(max-width:850px){.grid{grid-template-columns:1fr}dl div{grid-template-columns:1fr;gap:4px}}
@media print{@page{margin:14mm}body{font-size:10pt;background:white}main{width:100%;padding:0}
header,section,footer{margin-bottom:20px}h1{font-size:34pt;max-width:none;margin:16px 0}
h2{font-size:22pt}.heading,h2,h3,.label{break-after:avoid}.grid{grid-template-columns:repeat(3,1fr);gap:10px}
.grid article,footer{break-inside:avoid}dl div{grid-template-columns:32% auto;gap:6px}
li,dl div,.step{padding:6px 0}footer,a,em,.demonstrated{color:#0B1320;background:white;padding:2px}
a:after{content:"  " attr(href)}}
</style></head><body><main>
<header><div class="bar"><span class="brand"><svg viewBox="0 0 593.942 158.9" stroke-linecap="butt" role="img" aria-label="TLDR-G"><path d="M155.945 69.705A64.059 64.059 0 1 1 135.91 32.221" fill="none" stroke="#0B1320" stroke-width="6.783"></path><path d="M143.623 40.676A64.059 64.059 0 0 1 155.172 65.585" fill="none" stroke="#0B1320" stroke-width="6.783"></path><path d="M29.389 117.362L146.091 30.98" stroke="#0B1320" stroke-width="3.423"></path><path d="M80.866 79.26L113.397 102.403" stroke="#0B1320" stroke-width="3.423"></path><path d="M113.397 102.403L146.764 77.705" stroke="#0B1320" stroke-width="3.423"></path><path d="M114.232 54.562L146.764 77.705" stroke="#0B1320" stroke-width="3.423"></path><circle cx="21.64" cy="123.098" r="7.411" fill="none" stroke="#0B1320" stroke-width="4.459"></circle><circle cx="153.84" cy="25.245" r="7.411" fill="none" stroke="#0B1320" stroke-width="4.459"></circle><circle cx="80.866" cy="79.26" r="10.048" fill="#FBC11E"></circle><circle cx="114.232" cy="54.562" r="10.048" fill="#FBC11E"></circle><circle cx="113.397" cy="102.403" r="10.048" fill="#FBC11E"></circle><circle cx="146.764" cy="77.705" r="10.048" fill="#0B1320"></circle><path d="M213.342 114.95V56.73H192.082V43.95H249.862V56.73H228.602V114.95ZM262.302 114.95V43.95H277.502V110.89L269.062 102.17H310.242V114.95ZM325.202 114.95V43.95H349.662Q366.962 43.95 376.262 53.2Q385.562 62.45 385.562 79.55Q385.562 96.55 376.412 105.75Q367.262 114.95 350.262 114.95ZM340.402 102.17H349.662Q360.002 102.17 364.952 96.59Q369.902 91.01 369.902 79.49Q369.902 67.89 364.952 62.31Q360.002 56.73 349.662 56.73H340.402ZM400.802 114.95V43.95H431.902Q439.702 43.95 445.432 46.55Q451.162 49.15 454.292 53.91Q457.422 58.67 457.422 65.15Q457.422 70.07 455.382 73.88Q453.342 77.69 449.782 80.07Q446.222 82.45 441.642 83.07L441.282 82.11Q448.382 82.11 452.102 85.2Q455.822 88.29 456.302 94.59L458.062 114.95H442.582L441.262 96.99Q440.982 92.89 438.742 90.94Q436.502 88.99 431.142 88.99H416.002V114.95ZM416.002 76.21H430.182Q435.722 76.21 438.772 73.66Q441.822 71.11 441.822 66.45Q441.822 61.69 438.732 59.21Q435.642 56.73 429.742 56.73H416.002ZM470.782 91.91V79.63H505.142V91.91ZM549.782 116.55Q539.542 116.55 532.202 111.84Q524.862 107.13 520.932 98.81Q517.002 90.49 517.002 79.55Q517.002 68.85 521.012 60.45Q525.022 52.05 532.562 47.2Q540.102 42.35 550.702 42.35Q559.922 42.35 566.252 45.42Q572.582 48.49 576.392 54.09Q580.202 59.69 581.742 67.25L565.962 67.97Q564.902 62.03 561.362 58.58Q557.822 55.13 550.822 55.13Q544.702 55.13 540.672 58.35Q536.642 61.57 534.652 67.07Q532.662 72.57 532.662 79.55Q532.662 86.63 534.612 92.09Q536.562 97.55 540.642 100.66Q544.722 103.77 551.062 103.77Q555.802 103.77 559.232 101.88Q562.662 99.99 564.652 96.66Q566.642 93.33 566.982 89.11H550.842V78.03H581.942V114.95H572.542L571.702 99.75L573.502 100.55Q572.482 105.29 569.112 108.89Q565.742 112.49 560.752 114.52Q555.762 116.55 549.782 116.55Z" fill="#0B1320"></path></svg><span class="brand-sep">/</span><b>Verification Baseline · @@version@@</b></span><span>Private · Local report</span></div>
<h1>Engineering Verification Gap Report</h1>
<p>No source uploaded · Self-reported local scan · Financial impact requires your team's measured review rates</p>
</header>
<section><span class="label">Axis A / Observations</span><h2>Verification exposure</h2>
<p>Read these measures separately. Compare the same repository and ruleset before and after a change.</p>
<dl>@@metrics@@</dl></section>
<section><span class="label">Axis B / Controls</span>
<div class="heading"><h2>Verification control coverage</h2><strong class="total">@@total@@/12</strong></div>
<p>@@unknown@@ unknown · Configured and demonstrated controls each count once. A configuration shows intent.
An artifact can demonstrate a recorded result. Neither guarantees enforcement.</p>
<div class="grid">@@layers@@</div></section>
<section><span class="label">Day 1 / Workshop</span><h2>Where to start</h2>
<p>Confirm missing controls with the team. For unknowns, first establish what the scan could inspect.</p>
@@steps@@</section>
<footer><p>Bring a recent change and its review evidence to a working session.</p>
<a href="https://tldr-g.ai/booking" rel="noreferrer">Book a verification workshop ↗</a></footer>
<small>Local diagnostic · Keep this report private. Share only a reviewed receipt or selected topics.</small>
</main></body></html>
"""


def report(result):
    b = result["axis_b"]
    metrics = "".join(f"<div><dt>{html.escape(k)}</dt><dd>{html.escape(v)}</dd></div>"
                      for k, v in observations(result["axis_a"]))
    layers, steps = [], []
    for layer, keys in LAYERS.items():
        rows = []
        for key in keys:
            state = b["controls"][key]
            rows.append(f'<li>{title(key)} <em class="{state}">{state}</em></li>')
            if state in ("missing", UNKNOWN):
                task, question = EXERCISES[key]
                steps.append(f'<div class="step"><span>{len(steps)+1:02}</span><div>'
                             f'<strong>{title(key)}</strong> — {html.escape(task)}'
                             f'<p>{html.escape(question)}</p></div></div>')
        layers.append(f'<article><h3><span>{b["layers"][layer]}/4</span>{layer}</h3>'
                      f'<ul>{"".join(rows)}</ul></article>')
    values = dict(version=VERSION, metrics=metrics, layers="".join(layers), total=b["covered"],
                  unknown=b["unknown"], steps="".join(steps) or
                  "<p>No open gaps detected. Confirm each control against a recent run.</p>")
    return re.sub("@@([a-z]+)@@", lambda m: str(values[m[1]]), PAGE)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")


def receipt_bytes(controls):
    if (type(controls) is not dict or set(controls) != set(CONTROLS)
            or any(value not in STATES for value in controls.values())):
        raise ValueError("invalid controls")
    return canonical({"schema": SCHEMA, "ruleset": VERSION, "controls": controls})


def sidecar(path):
    return Path(str(path) + ".sha256")


def verify(path):
    try:
        raw = read_small(path, 4096)
        obj = json.loads(raw)
        # Exact byte equality rejects extra fields, duplicate keys and noncanonical encodings.
        if not isinstance(obj, dict) or raw != receipt_bytes(obj.get("controls")):
            return False
        digest = sidecar(path)
        if not digest.exists():
            digest = path.with_suffix(".sha256")
        return read_small(digest, 128).strip() == hashlib.sha256(raw).hexdigest().encode("ascii")
    except (OSError, ValueError, RecursionError):
        return False


def write_output(path, data):
    if path.is_symlink() or path.exists() and not regular(path):
        raise ValueError("invalid output")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("repo_path", nargs="?", type=Path, help="local repository root")
    parser.add_argument("--html", type=Path, help="private HTML report")
    parser.add_argument("--export", type=Path, help="shareable receipt and .sha256 sidecar")
    parser.add_argument("--checklist", type=Path, help="Day-1 checklist")
    parser.add_argument("--json", action="store_true", help="print private scan as JSON")
    parser.add_argument("--verify-receipt", type=Path, help="check canonical schema and checksum, then exit")
    parser.add_argument("--export-topics-only", type=Path, metavar="FILE", help="write only explicit topics")
    parser.add_argument("--topic", action="append", choices=CONTROLS, default=[], help="repeat to select topics")
    args = parser.parse_args(argv)
    outputs = [p for p in (args.html, args.export, args.checklist) if p]
    if args.export:
        outputs.append(sidecar(args.export))
    if args.verify_receipt:
        if outputs or args.json or args.export_topics_only or args.topic:
            parser.error("verification is a standalone operation")
        ok = verify(args.verify_receipt)
        print(("Valid receipt" if ok else "Invalid receipt or checksum") +
              " - verifies content integrity only; self-reported local output")
        return 0 if ok else 1
    try:
        if args.export_topics_only:
            if outputs or args.json:
                parser.error("topics-only cannot be combined with scan outputs")
            topics = [key for key in CONTROLS if key in args.topic]
            write_output(args.export_topics_only, canonical({"topics": topics}))
            return 0
        if args.topic or not args.repo_path:
            parser.error("provide a repository path, or use --export-topics-only with --topic")
        if len(set(p.resolve() for p in outputs)) != len(outputs):
            parser.error("output paths must be distinct")
        result = scan(args.repo_path)
        controls = result["axis_b"]["controls"]
        if args.html:
            write_output(args.html, report(result).encode("utf-8"))
        if args.checklist:
            write_output(args.checklist, checklist(controls).encode("utf-8"))
        if args.export:
            data = receipt_bytes(controls)
            write_output(args.export, data)
            write_output(sidecar(args.export), (hashlib.sha256(data).hexdigest() + "\n").encode("ascii"))
        print(json.dumps(result, indent=2) if args.json else terminal(result))
        return 0
    except (OSError, ValueError, RuntimeError):
        print("Scan or write failed. Check local paths and permissions.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

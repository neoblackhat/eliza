from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
from pathlib import Path

from baseline import Baseline, filter_by_baseline
from config import (
    IgnoreFile,
    RulesFile,
    load_elizaignore,
    load_pyproject_config,
    load_rules_file,
)
from fixes import apply_fixes
from report import render
from visitor import Issue, SeniorElizaVisitor

EXCLUDE_DIRS = {
    ".venv",
    "venv",
    ".git",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
}


def _should_skip_path(
    path: Path, linter_name: str, extra_excludes: set[str], include_tests: bool = False
) -> bool:
    if path.name == linter_name:
        return True
    if not include_tests and (
        path.name.startswith("test_") or "tests" in path.parts or "test" in path.parts
    ):
        return True
    all_excludes = EXCLUDE_DIRS | extra_excludes
    return bool(any(part in all_excludes for part in path.parts))


def _is_ignored_inline(source_lines: list[str], lineno: int, rule_id: str) -> bool:
    import re

    pat = re.compile(
        r"#\s*eliza:\s*ignore\[([A-Z]+-\d+)\]\s*(?:---|—|--|-|:)\s*(.{5,})"
    )
    for idx in (lineno - 1, lineno - 2):
        if 0 <= idx < len(source_lines):
            m = pat.search(source_lines[idx])
            if m and m.group(1) == rule_id:
                return True
    return False


def check_file(
    path: Path,
    ignored_rules: set[str],
    rules_severity: dict,
    rules_file,
    ignore_file,
    check_all: bool = False,
) -> list[Issue]:
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [
            Issue(str(path), 1, "ELIZA-000", f"File is not valid UTF-8: {exc}", "ERROR")
        ]
    try:
        import ast

        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return [
            Issue(
                str(path),
                exc.lineno or 1,
                "ELIZA-000",
                f"SyntaxError: {exc.msg}",
                "ERROR",
            )
        ]

    source_lines = source.splitlines()
    visitor = SeniorElizaVisitor(str(path), source_lines, rules_severity=rules_severity)
    # attach parent pointers for ELIZA-017 tracking
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child._parent = parent  # type: ignore[attr-defined]
    visitor.visit(tree)

    rel = str(path)
    with contextlib.suppress(ValueError):
        rel = str(path.resolve().relative_to(Path.cwd().resolve()))

    results: list[Issue] = []
    for issue in visitor.issues:
        if not check_all:
            if issue.rule in ignored_rules:
                continue
            if rules_file.is_disabled(issue.rule):
                continue
            if _is_ignored_inline(source_lines, issue.line, issue.rule):
                continue
            if ignore_file.matches(issue.rule, rel) is not None:
                continue
        results.append(issue)
    return results


def detect_ci_format() -> str:
    if os.getenv("GITHUB_ACTIONS") == "true":
        return "github"
    if os.getenv("GITLAB_CI") == "true":
        return "gitlab"
    return "text"


def detect_git_base_ref() -> str:
    gh_base = os.getenv("GITHUB_BASE_REF")
    if gh_base:
        return f"origin/{gh_base}"
    gl_base = os.getenv("CI_MERGE_REQUEST_TARGET_BRANCH_NAME")
    if gl_base:
        return f"origin/{gl_base}"
    return "origin/main"


def get_git_diff_files(base_ref: str) -> list[Path]:
    # three-dot: diff against merge-base (correct on PRs with stale branches)
    cmd = ["git", "diff", "--name-only", "--diff-filter=ACMR", f"{base_ref}...HEAD"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        res = subprocess.run(
            ["git", "diff", "--name-only", "--diff-filter=ACMR", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            print(f"git diff failed: {res.stderr.strip()}", file=sys.stderr)
            sys.exit(2)
    return [Path(p) for p in res.stdout.splitlines() if p.endswith(".py")]


def print_rules_catalog(rules_file) -> None:
    print(f"{'RULE ID':<11} | {'SEVERITY':<8} | DESCRIPTION")
    print("-" * 90)
    for rule_id in sorted(rules_file.all_rule_ids()):
        sev = rules_file.severity_of(rule_id)
        desc = rules_file.description_of(rule_id)
        print(f"{rule_id:<11} | {sev:<8} | {desc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="ELIZA AST Linter for AI Agents")
    parser.add_argument("paths", nargs="*", help="Files or directories to check")
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="Include tests, ignore suppressions, treat warnings as errors",
    )
    parser.add_argument(
        "--diff", action="store_true", help="Check only files changed in git diff"
    )
    parser.add_argument(
        "--base-ref", default="AUTO", help="Base ref for --diff (default: AUTO)"
    )
    parser.add_argument(
        "--format", choices=["auto", "text", "json", "github", "gitlab"], default="auto"
    )
    parser.add_argument("--report-file", type=Path)
    parser.add_argument("--strict", action="store_true", help="Fail on warnings too")
    parser.add_argument(
        "--ignore", default="", help="Comma-separated rule IDs to ignore"
    )
    parser.add_argument("--exclude", default="", help="Comma-separated dirs to exclude")
    parser.add_argument("--list-rules", action="store_true")
    parser.add_argument("--verbose", action="store_true", help="Show INFO-level rules")
    parser.add_argument(
        "--baseline", type=Path, help="Baseline file: suppress issues already present"
    )
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Write current issues to --baseline file",
    )
    parser.add_argument(
        "--baseline-strict",
        action="store_true",
        help="Show issues even if in baseline (audit mode)",
    )
    parser.add_argument(
        "--fix", action="store_true", help="Apply safe autofixes (ELIZA-010, ELIZA-014)"
    )
    parser.add_argument(
        "--fix-dry-run", action="store_true", help="Show fixes without applying"
    )
    parser.add_argument(
        "--no-ignore-files",
        action="store_true",
        help="Do not read .elizaignore / .rules from cwd",
    )

    args = parser.parse_args()

    if args.base_ref != "AUTO" and not args.diff:
        parser.error("--base-ref requires --diff")
    if args.update_baseline and not args.baseline:
        parser.error("--update-baseline requires --baseline")

    # load configs
    config = load_pyproject_config()
    rules_file = load_rules_file()
    ignore_file = load_elizaignore()

    # print warnings from config files
    for w in rules_file.warnings + ignore_file.warnings:
        print(f"warning: {w}", file=sys.stderr)

    if args.list_rules:
        print_rules_catalog(rules_file)
        sys.exit(0)

    if args.no_ignore_files:
        ignore_file = IgnoreFile()
        rules_file = RulesFile()

    # build severity map from rules_file (overrides + custom)
    rules_severity: dict = {}
    for rid in rules_file.all_rule_ids():
        rules_severity[rid] = rules_file.severity_of(rid)

    ignored_rules: set[str] = set(config.get("ignore", []))
    if args.ignore:
        ignored_rules.update(r.strip() for r in args.ignore.split(",") if r.strip())
    extra_excludes: set[str] = set(config.get("exclude", []))
    if args.exclude:
        extra_excludes.update(d.strip() for d in args.exclude.split(",") if d.strip())

    if args.all:
        ignored_rules.clear()
        args.strict = True

    out_format = detect_ci_format() if args.format == "auto" else args.format
    linter_name = Path(__file__).name

    raw_targets: list[Path] = []
    if args.diff:
        base_ref = detect_git_base_ref() if args.base_ref == "AUTO" else args.base_ref
        raw_targets = get_git_diff_files(base_ref)
    elif args.paths:
        for p_str in args.paths:
            p = Path(p_str)
            if p.is_dir():
                raw_targets.extend(p.rglob("*.py"))
            elif p.is_file():
                raw_targets.append(p)
            else:
                print(f"Error: path not found: {p_str}", file=sys.stderr)
                sys.exit(2)
    else:
        raw_targets = list(Path(".").rglob("*.py"))

    explicit_files = {Path(p).resolve() for p in args.paths if Path(p).is_file()}
    targets = [
        p
        for p in raw_targets
        if p.is_file()
        and (
            p.resolve() in explicit_files
            or not _should_skip_path(
                p, linter_name, extra_excludes, include_tests=args.all
            )
        )
    ]

    if args.fix or args.fix_dry_run:
        fixes = apply_fixes(targets, dry_run=args.fix_dry_run)
        for f in fixes:
            prefix = "[DRY-RUN] " if args.fix_dry_run else ""
            print(f"{prefix}{f.file}:{f.line}: [{f.rule}] {f.old!r} -> {f.new!r}")
        if args.fix_dry_run:
            sys.exit(0)
        targets = [p for p in targets if p.is_file()]

    all_issues: list[Issue] = []
    for file_path in targets:
        all_issues.extend(
            check_file(
                file_path,
                ignored_rules=ignored_rules,
                rules_severity=rules_severity,
                rules_file=rules_file,
                ignore_file=ignore_file,
                check_all=args.all,
            )
        )

    baseline = Baseline.load(args.baseline) if args.baseline else Baseline()
    current_counts = baseline.counts(all_issues)

    if args.update_baseline and args.baseline:
        baseline.files = current_counts
        baseline.save(args.baseline)
        print(
            f"Baseline updated: {args.baseline} "
            f"({sum(sum(c.values()) for c in current_counts.values())} issues)"
        )
        sys.exit(0)

    if args.baseline and not args.baseline_strict:
        all_issues, suppressed = filter_by_baseline(all_issues, baseline)
        if suppressed:
            print(f"# baseline: suppressed {suppressed} issue(s)", file=sys.stderr)

    if not args.verbose and not args.all:
        all_issues = [i for i in all_issues if i.severity != "INFO"]

    if args.baseline:
        fresh = Baseline.load(args.baseline)
        diff = fresh.diff(current_counts)
        if diff:
            print("# baseline diff:", file=sys.stderr)
            for filepath, rules in diff.items():
                for rule_id, (old_cnt, new_cnt) in rules.items():
                    arrow = (
                        "✅"
                        if new_cnt < old_cnt
                        else ("❌" if new_cnt > old_cnt else "⏸")
                    )
                    print(
                        f"#   {filepath}: {rule_id}: {old_cnt} → {new_cnt} {arrow}",
                        file=sys.stderr,
                    )

    rendered = render(all_issues, out_format, args.strict)
    if args.report_file:
        args.report_file.write_text(rendered or "[]", encoding="utf-8")
    if rendered:
        print(rendered)
    elif out_format == "text":
        print(f"ELIZA check passed ({len(targets)} files checked).")

    if args.strict:
        blocking = bool(all_issues)
    else:
        blocking = any(i.severity == "ERROR" for i in all_issues)
    sys.exit(1 if blocking else 0)

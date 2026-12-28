from __future__ import annotations

import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from visitor import SeniorElizaVisitor


@dataclass
class Fix:
    file: str
    line: int
    rule: str
    old: str
    new: str


def _apply_fix_010(line: str) -> str | None:
    m = re.match(r"^(\s*)except\s*:\s*(#.*)?$", line)
    if m:
        indent, comment = m.group(1), m.group(2) or ""
        return f"{indent}except Exception:{('  ' + comment) if comment else ''}"
    return None


def _apply_fix_014_ast(path: Path, source: str) -> tuple[str | None, list[Fix]]:
    """Insert encoding="utf-8" into synchronous single-line text-mode open() calls."""
    try:
        tree = ast.parse(source, filename=str(path))
    # eliza: ignore[ELIZA-004] — skip files with syntax errors during autofix
    except SyntaxError:
        return None, []

    async_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            end_lineno = getattr(node, "end_lineno", node.lineno)
            async_lines.update(range(node.lineno, end_lineno + 1))

    edits_by_line: dict[int, list[tuple[int, int]]] = {}

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not (isinstance(node.func, ast.Name) and node.func.id == "open"):
            continue
        if node.lineno in async_lines:
            continue

        end_lineno = getattr(node, "end_lineno", node.lineno)
        end_col = getattr(node, "end_col_offset", None)
        if end_lineno != node.lineno or end_col is None:
            continue

        kw_names = {kw.arg for kw in node.keywords if kw.arg}
        if "encoding" in kw_names:
            continue

        mode = "r"
        mode_node: ast.expr | None = node.args[1] if len(node.args) >= 2 else None
        for kw in node.keywords:
            if kw.arg == "mode":
                mode_node = kw.value
        if isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str):
            mode = mode_node.value

        if "b" in mode:
            continue

        edits_by_line.setdefault(node.lineno, []).append((node.col_offset, end_col))

    if not edits_by_line:
        return None, []

    lines = source.splitlines(keepends=True)
    fix_records: list[Fix] = []

    for lineno in sorted(edits_by_line.keys()):
        old_line = lines[lineno - 1]
        line_bytes = old_line.encode("utf-8")
        for start_col, end_col in sorted(edits_by_line[lineno], key=lambda x: -x[0]):
            call_str = line_bytes[start_col:end_col].decode("utf-8")
            open_paren = call_str.find("(")
            if open_paren == -1 or not call_str.endswith(")"):
                continue

            inner = call_str[open_paren + 1 : -1].strip()
            if inner.endswith(","):
                new_inner = f'{inner} encoding="utf-8"'
            elif inner:
                new_inner = f'{inner}, encoding="utf-8"'
            else:
                new_inner = 'encoding="utf-8"'

            new_call_bytes = f"{call_str[:open_paren + 1]}{new_inner})".encode()
            line_bytes = line_bytes[:start_col] + new_call_bytes + line_bytes[end_col:]

        new_line = line_bytes.decode("utf-8")
        if new_line != old_line:
            lines[lineno - 1] = new_line
            fix_records.append(
                Fix(
                    str(path),
                    lineno,
                    "ELIZA-014",
                    old_line.rstrip("\r\n"),
                    new_line.rstrip("\r\n"),
                )
            )

    if not fix_records:
        return None, []

    return "".join(lines), fix_records


def apply_fixes(targets: list[Path], dry_run: bool) -> list[Fix]:
    fixes: list[Fix] = []
    for path in targets:
        try:
            text = path.read_text(encoding="utf-8")
            # eliza: ignore[ELIZA-004] — skip unreadable files with warning
        except (OSError, UnicodeDecodeError) as exc:
            print(f"warning: skipping {path}: {exc}", file=sys.stderr)
            continue

        # ELIZA-010: line-based (safe, no AST needed)
        visitor = SeniorElizaVisitor(str(path), text.splitlines(), rules_severity={})
        try:
            tree = ast.parse(text, filename=str(path))
            visitor.visit(tree)
        # eliza: ignore[ELIZA-004] — skip files with syntax errors during autofix
        except SyntaxError:
            continue

        new_lines = text.splitlines(keepends=True)
        changed = False
        for issue in visitor.issues:
            if issue.rule != "ELIZA-010":
                continue
            idx = issue.line - 1
            if not (0 <= idx < len(new_lines)):
                continue
            old = new_lines[idx]
            new = _apply_fix_010(old.rstrip("\n"))
            if new is not None and new != old.rstrip("\n"):
                new_lines[idx] = new + ("\n" if old.endswith("\n") else "")
                fixes.append(Fix(str(path), issue.line, "ELIZA-010", old.rstrip(), new))
                changed = True
        if changed:
            text = "".join(new_lines)

        # ELIZA-014: AST-based
        new_text, fix_014_records = _apply_fix_014_ast(path, text)
        if new_text is not None and new_text != text:
            fixes.extend(fix_014_records)
            text = new_text
            changed = True

        if changed and not dry_run:
            path.write_text(text, encoding="utf-8")
    return fixes

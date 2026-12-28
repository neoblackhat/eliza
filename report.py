from __future__ import annotations

import hashlib
import json

from visitor import Issue


def format_gitlab_codequality(issues: list[Issue]) -> str:
    report = []
    for i in issues:
        fingerprint = hashlib.md5(f"{i.file}:{i.line}:{i.rule}".encode()).hexdigest()
        sev = i.severity
        severity = "info" if sev == "INFO" else ("minor" if sev == "WARN" else "major")
        report.append(
            {
                "description": f"[{i.rule}] {i.message}",
                "check_name": i.rule,
                "fingerprint": fingerprint,
                "severity": severity,
                "location": {"path": i.file, "lines": {"begin": i.line}},
            }
        )
    return json.dumps(report, indent=2, ensure_ascii=False)


def render(issues: list[Issue], out_format: str, strict: bool) -> str:
    if out_format == "json":
        from dataclasses import asdict

        return json.dumps([asdict(i) for i in issues], indent=2, ensure_ascii=False)
    if out_format == "gitlab":
        return format_gitlab_codequality(issues)
    if out_format == "github":
        lines = []
        for i in issues:
            level = "warning" if (i.severity == "WARN" and not strict) else "error"
            lines.append(
                f"::{level} file={i.file},line={i.line},title={i.rule}::{i.message}"
            )
        return "\n".join(lines)
    # text
    lines = []
    for i in issues:
        tag = (
            "INFO"
            if i.severity == "INFO"
            else ("WARN" if (i.severity == "WARN" and not strict) else "ERR ")
        )
        lines.append(f"{i.file}:{i.line}: [{tag}] [{i.rule}] {i.message}")
    return "\n".join(lines)

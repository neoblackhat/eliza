from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ImportError:
    tomllib = None  # type: ignore

from rules import RULES_CATALOG


# ---------------------------------------------------------------------------
# .elizaignore
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class IgnoreEntry:
    rule: str
    path_glob: str  # relative to repo root, fnmatch-style
    reason: str
    line: int  # line number in .elizaignore, for diagnostics


@dataclass
class IgnoreFile:
    entries: list[IgnoreEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def matches(self, rule: str, file_path: str) -> IgnoreEntry | None:
        """Return the first matching entry, or None.

        `file_path` is normalized with forward slashes and made relative
        to the current working directory (the repo root).
        """
        norm = file_path.replace("\\", "/")
        for e in self.entries:
            if e.rule != rule:
                continue
            if fnmatch.fnmatch(norm, e.path_glob):
                return e
            # also match if the glob matches any suffix
            if fnmatch.fnmatch(norm, f"**/{e.path_glob}"):
                return e
        return None


_IGNORE_LINE = re.compile(r"^\s*([A-Z]+-\d+)\s+(\S+)\s+(?:---|—|--|-|:)?\s*(.+?)\s*$")


def load_elizaignore(root: Path | None = None) -> IgnoreFile:
    """Parse `.elizaignore` from `root` (default: cwd). Missing file → empty."""
    root = root or Path.cwd()
    path = root / ".elizaignore"
    result = IgnoreFile()
    if not path.is_file():
        return result
    for i, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _IGNORE_LINE.match(raw)
        if not m:
            result.warnings.append(
                f".elizaignore:{i}: cannot parse line: {raw!r} "
                f"(expected `RULE-ID <path-glob> — reason`)"
            )
            continue
        rule, glob, reason = m.group(1), m.group(2), m.group(3)
        if rule not in RULES_CATALOG:
            result.warnings.append(
                f".elizaignore:{i}: unknown rule id `{rule}` (ignored)"
            )
            continue
        if len(reason) < 5:
            result.warnings.append(
                f".elizaignore:{i}: reason for {rule} is too short "
                f"(need at least 5 chars); entry ignored"
            )
            continue
        result.entries.append(
            IgnoreEntry(rule=rule, path_glob=glob, reason=reason, line=i)
        )
    return result


# ---------------------------------------------------------------------------
# .rules — custom rule overrides / additions
# ---------------------------------------------------------------------------
@dataclass
class RuleOverride:
    severity: str | None = None  # ERROR/WARN/INFO
    enabled: bool | None = None  # false → force-ignore globally
    message: str | None = None


@dataclass
class RulesFile:
    overrides: dict[str, RuleOverride] = field(default_factory=dict)
    custom: dict[str, tuple[str, str]] = field(
        default_factory=dict
    )  # id -> (sev, desc)
    warnings: list[str] = field(default_factory=list)

    def severity_of(self, rule_id: str) -> str:
        if rule_id in self.custom:
            return self.custom[rule_id][0]
        if rule_id in self.overrides and self.overrides[rule_id].severity:
            return self.overrides[rule_id].severity  # type: ignore[return-value]
        return RULES_CATALOG.get(rule_id, ("ERROR", ""))[0]

    def description_of(self, rule_id: str) -> str:
        if rule_id in self.custom:
            return self.custom[rule_id][1]
        if rule_id in self.overrides and self.overrides[rule_id].message:
            return self.overrides[rule_id].message  # type: ignore[return-value]
        return RULES_CATALOG.get(rule_id, ("", ""))[1]

    def is_disabled(self, rule_id: str) -> bool:
        ov = self.overrides.get(rule_id)
        return bool(ov and ov.enabled is False)

    def all_rule_ids(self) -> set[str]:
        return set(RULES_CATALOG) | set(self.custom)


_VALID_SEV = {"ERROR", "WARN", "INFO"}


def _strip_json_comments(text: str) -> str:
    # remove // line comments (outside strings) — simple state machine
    out: list[str] = []
    in_str = False
    esc = False
    i = 0
    while i < len(text):
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < len(text) and text[i + 1] == "/":
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def load_rules_file(root: Path | None = None) -> RulesFile:
    """Parse `.rules` from `root` (default: cwd). Missing file → empty."""
    root = root or Path.cwd()
    path = root / ".rules"
    result = RulesFile()
    if not path.is_file():
        return result
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(_strip_json_comments(raw))
    except (OSError, json.JSONDecodeError) as exc:

        result.warnings.append(f".rules: cannot parse JSON: {exc}")
        return result

    overrides = data.get("overrides", {})
    if isinstance(overrides, dict):
        for rule_id, spec in overrides.items():
            if rule_id not in RULES_CATALOG:
                result.warnings.append(
                    f".rules: override for unknown rule `{rule_id}` (ignored)"
                )
                continue
            if not isinstance(spec, dict):
                result.warnings.append(
                    f".rules: override for `{rule_id}` must be an object"
                )
                continue
            sev = spec.get("severity")
            if sev is not None and sev not in _VALID_SEV:
                result.warnings.append(
                    f".rules: invalid severity `{sev}` for `{rule_id}` (ignored)"
                )
                sev = None
            enabled = spec.get("enabled")
            if enabled is not None and not isinstance(enabled, bool):
                result.warnings.append(
                    f".rules: `enabled` for `{rule_id}` must be a boolean (ignored)"
                )
                enabled = None
            msg = spec.get("message")
            if msg is not None and not isinstance(msg, str):
                result.warnings.append(
                    f".rules: `message` for `{rule_id}` must be a string"
                )
                msg = None
            result.overrides[rule_id] = RuleOverride(
                severity=sev, enabled=enabled, message=msg
            )

    custom = data.get("custom", {})
    if isinstance(custom, dict):
        for rule_id, spec in custom.items():
            if not re.match(r"^[A-Z]+-\d+$", rule_id):
                result.warnings.append(
                    f".rules: custom rule id `{rule_id}` must match [A-Z]+-\\d+"
                )
                continue
            if rule_id in RULES_CATALOG:
                result.warnings.append(
                    f".rules: custom rule `{rule_id}`"
                    f"collides with built-in; use `overrides`"
                )
                continue
            if not isinstance(spec, dict):
                result.warnings.append(
                    f".rules: custom rule `{rule_id}` must be an object"
                )
                continue
            sev = spec.get("severity", "WARN")
            desc = spec.get("description")
            if sev not in _VALID_SEV:
                result.warnings.append(
                    f".rules: custom `{rule_id}` has invalid severity `{sev}`"
                )
                continue
            if not isinstance(desc, str) or len(desc) < 5:
                result.warnings.append(
                    f".rules: custom `{rule_id}` needs `description` (>=5 chars)"
                )
                continue
            result.custom[rule_id] = (sev, desc)

    return result


# ---------------------------------------------------------------------------
# pyproject.toml
# ---------------------------------------------------------------------------
def load_pyproject_config(root: Path | None = None) -> dict:
    root = root or Path.cwd()
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return {}
    if tomllib is None:
        return {}
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return data.get("tool", {}).get("eliza", {})
    except (OSError, tomllib.TOMLDecodeError, ValueError):

        return {}

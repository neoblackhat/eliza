
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple


@dataclass
class Baseline:
    version: int = 1
    files: Dict[str, Dict[str, int]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "Baseline":
        if not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(version=data.get("version", 1), files=data.get("files", {}))
        except Exception:
            return cls()

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps({"version": self.version, "files": self.files}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def counts(self, issues) -> Dict[str, Dict[str, int]]:
        out: Dict[str, Dict[str, int]] = {}
        for i in issues:
            out.setdefault(i.file, {})
            out[i.file][i.rule] = out[i.file].get(i.rule, 0) + 1
        return out

    def diff(self, current: Dict[str, Dict[str, int]]) -> Dict[str, Dict[str, Tuple[int, int]]]:
        result: Dict[str, Dict[str, Tuple[int, int]]] = {}
        all_files = set(self.files) | set(current)
        for f in all_files:
            old = self.files.get(f, {})
            new = current.get(f, {})
            rules = set(old) | set(new)
            for r in rules:
                o, n = old.get(r, 0), new.get(r, 0)
                if o != n:
                    result.setdefault(f, {})[r] = (o, n)
        return result


def filter_by_baseline(issues: List, baseline: Baseline) -> Tuple[List, int]:
    """Return (remaining, suppressed_count). Does not mutate `baseline`."""
    remaining: List = []
    suppressed = 0
    budget: Dict[str, Dict[str, int]] = {f: dict(r) for f, r in baseline.files.items()}
    for issue in issues:
        old = budget.get(issue.file, {}).get(issue.rule, 0)
        if old > 0:
            budget[issue.file][issue.rule] = old - 1
            suppressed += 1
        else:
            remaining.append(issue)
    return remaining, suppressed
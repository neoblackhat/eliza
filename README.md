# ELIZA — AST Linter for AI-Agent-Generated Python

`eliza` is a static analyzer built specifically for Python code produced by LLM agents. It catches the failure modes that generic linters miss: blocking I/O in `async def`, leaked secrets in logs, unbounded context growth in `while` loops, fire-and-forget tasks, missing `timeout=` on network calls, deprecated imports, and architectural anti-patterns that show up again and again in agent-written code.

It parses Python with `ast` (no regex heuristics on source text), tracks client construction in `__init__` to distinguish sync vs async calls, and ships with a baseline mechanism so it can be dropped into an existing repository without drowning in pre-existing issues.

---

## Why

LLM agents write code that *looks* right. It imports the right libraries, uses `async`/`await` correctly on the surface, and passes the happy path. What it systematically gets wrong:

- **Blocking calls inside `async def`** — `requests.get()`, sync DB drivers, `time.sleep()`, `open()` — silently stall the event loop under load.
- **Secrets in logs** — `logger.info(f"prompt={self.system_prompt}")`, `logger.debug(headers)` where `headers` contains `Authorization`, hardcoded `os.getenv("API_KEY", "sk-...")` defaults.
- **Unbounded context** — `while True: messages.append(...)` with no trim, `.get()` on a vector collection with no `limit=`, LLM calls with no `max_tokens=`.
- **Swallowed exceptions** — `except Exception: pass`, `logger.error(...)` without `exc_info=True`, nested `try/except` inside an `except` block.
- **Fire-and-forget tasks** — `asyncio.create_task(coro)` as a statement, no reference kept, GC cancels it mid-flight.
- **Deprecated APIs** — `asyncio.coroutine`, `datetime.utcnow()`, `openai.ChatCompletion`, `pydantic.parse_obj`, `imp`, `distutils`, `pkg_resources`.
- **Architectural drift** — `AsyncClient()` constructed inside a request handler (no pooling), `asyncio.run()` inside `async def`, `eval()`/`exec()` on LLM output, `shell=True` with interpolated strings.

ELIZA encodes these as **35 rules** with severity levels, inline suppression with mandatory justification, and two declarative config files (`.elizaignore` and `.rules`) for team-wide overrides.

---

## Install

```bash
# as a module in your repo
cp -r eliza/ your-repo/tools/eliza/

# or pip-installable (pyproject.toml not included — add your own)
```

- **Dependencies:** None (zero third-party dependencies).
- **Requirements:** Python 3.9+ (`tomllib` is optional, used only for `pyproject.toml` config on Python 3.11+).

---

## Quick Start

```bash
# check a directory
python -m eliza src/

# check only files changed in the current PR
python -m eliza --diff --strict --format github

# see all rules and their current severity (including .rules overrides)
python -m eliza --list-rules

# record existing issues, fail only on new ones
python -m eliza --baseline .eliza-baseline.json --update-baseline
python -m eliza --baseline .eliza-baseline.json src/

# preview autofixes without writing
python -m eliza --fix-dry-run src/
```

**Exit codes & flags:**
- Exit code is `1` if any `ERROR`-severity issue is found, `0` otherwise.
- `--strict` makes `WARN` blocking too.
- `--all` clears all suppressions and implies `--strict`.

---

## Rules

| ID | Severity | Description |
| :--- | :--- | :--- |
| `ELIZA-001` | `ERROR` | `get_or_create_collection()` used for read/migration (silently creates empty collection) |
| `ELIZA-002` | `ERROR` | Blocking I/O or sync DB call inside `async def` |
| `ELIZA-003` | `ERROR` | Unbounded vector DB `.get()` without `limit=` or `ids=` |
| `ELIZA-004` | `ERROR` | Exception swallowed without `raise` or error logging |
| `ELIZA-005` | `ERROR` | `logger.error()` without `exc_info=True` or re-raising |
| `ELIZA-006` | `ERROR` | Mutable default argument (`list`/`dict`/`set`) |
| `ELIZA-007` | `ERROR` | Nested `try/except` inside an exception handler |
| `ELIZA-008` | `ERROR` | Possible hardcoded credential (entropy + known prefixes + env defaults) |
| `ELIZA-009` | `WARN` | `print()` instead of structured logger |
| `ELIZA-010` | `ERROR` | Bare `except:` or `except BaseException:` |
| `ELIZA-011` | `ERROR` | Network/LLM call without explicit `timeout=` |
| `ELIZA-012` | `ERROR` | `eval()` / `exec()` (RCE risk) |
| `ELIZA-013` | `ERROR` | `while True:` without `break`, `return`, or `raise` |
| `ELIZA-014` | `ERROR` | Sync `open()` in `async def`, or text `open()` without `encoding='utf-8'` |
| `ELIZA-015` | `ERROR` | Stateful HTTP/LLM client constructed outside `__init__` (no pooling) |
| `ELIZA-016` | `ERROR` | `shell=True` command injection, `pickle.load`, or `yaml.load` without `SafeLoader` |
| `ELIZA-017` | `WARN` | Fire-and-forget `asyncio.create_task()` without keeping a reference |
| `ELIZA-018` | `INFO` | Sequential `await` inside a `for` loop (N+1 latency) |
| `ELIZA-019` | `INFO` | Untyped `dict`/`Any` in function signature *(catalog only — no detector yet)* |
| `ELIZA-020` | `ERROR` | Unbounded `.append()` to message/context list inside a loop |
| `ELIZA-021` | `ERROR` | LLM call without `max_tokens` / `max_output_tokens` |
| `ELIZA-022` | `ERROR` | Tool-call result parsed outside `try/except` |
| `ELIZA-023` | `ERROR` | Possible secret/system-prompt leak into logs or `print()` |
| `ELIZA-024` | `WARN` | LLM/network call inside a loop without retry/backoff |
| `ELIZA-025` | `WARN` | Deprecated/removed stdlib or library import |
| `ELIZA-026` | `WARN` | Short or non-descriptive variable name |
| `ELIZA-027` | `ERROR` | `random` used for secrets (use `secrets`) |
| `ELIZA-028` | `ERROR` | Weak hash for passwords (`md5`/`sha1`) |
| `ELIZA-029` | `WARN` | `assert` used for input validation (disabled under `-O`) |
| `ELIZA-030` | `WARN` | `time.time()` used for duration measurement (use `monotonic()`) |
| `ELIZA-031` | `ERROR` | `asyncio.run()` called inside `async def` |
| `ELIZA-032` | `WARN` | Resource opened without `with` (leaks fd) |
| `ELIZA-033` | `WARN` | Naive datetime via `datetime.utcnow()` (deprecated in 3.12) |
| `ELIZA-034` | `INFO` | `any([...])`/`all([...])` allocates a list; use a generator |
| `ELIZA-035` | `WARN` | `if len(x) > 0:` instead of `if x:` |

> Run `python -m eliza --list-rules` for the live catalog after `.rules` overrides.

---

## Configuration

ELIZA reads three config sources, merged in order (later wins):

1. **`pyproject.toml`** — `[tool.eliza]` table (`ignore = [...]`, `exclude = [...]`). Requires Python 3.11+.
2. **`.rules`** — JSON with `//` line comments. Per-rule overrides and custom rule declarations.
3. **`.elizaignore`** — line-based suppressions with mandatory reason.

CLI flags (`--ignore`, `--exclude`) merge on top of all three.

### `.elizaignore`

```text
# Format: RULE-ID <path-glob> --- <reason (>=5 chars)>
# Paths are relative to repo root; fnmatch globs (*, ?, **/).

ELIZA-002 legacy/sync_client.py --- legacy module, async migration in Q3
ELIZA-009 scripts/**/*.py --- CLI scripts print to stdout intentionally
ELIZA-018 src/batch/process.py --- sequential required by upstream rate limit
ELIZA-026 src/legacy/**.py --- legacy names kept for public API compat
```

- `RULE-ID` must be known (unknown → warning on `stderr`, entry ignored).
- Reason is mandatory and must be at least 5 characters.
- Malformed lines do not suppress anything; they emit a warning. **Fail loud, not silent.**

### `.rules`

```jsonc
// .rules --- overrides and custom rules. JSON with // comments.
{
  "overrides": {
    "ELIZA-009": { "severity": "INFO" },
    "ELIZA-018": { "enabled": false },
    "ELIZA-026": {
      "severity": "WARN",
      "message": "Short variable name in function scope (team convention: >=4 chars)"
    }
  },
  "custom": {
    "TEAM-001": {
      "severity": "ERROR",
      "description": "Direct httpx.get in service layer --- use self.client with pooling"
    }
  }
}
```

- `overrides.<RULE>.severity` — `ERROR` | `WARN` | `INFO`.
- `overrides.<RULE>.enabled: false` — disables the rule globally (declarative alternative to `--ignore`).
- `overrides.<RULE>.message` — replaces the diagnostic text.
- `custom.<RULE>` — registers a new rule ID with severity and description. *Currently catalog-only:* custom rules appear in `--list-rules` and are respected by severity rendering, but have no AST detector. Detectors live in code, not in config.

### Inline Suppression

```python
client.get(url, timeout=10)  # eliza: ignore[ELIZA-011] --- timeout set via httpx defaults
```

- The comment must be on the flagged line or the line immediately above it.
- It must include a reason of at least 5 characters after `---`, `--`, `-`, or `:`.
- A bare `# eliza: ignore[ELIZA-011]` without a reason is ignored.

---

## CI Integration

### GitHub Actions

```yaml
- name: ELIZA
  run: python -m eliza --diff --strict --format github src/
```

- `--format github` emits `::error` / `::warning` annotations.
- `--strict` promotes `WARN` to blocking.
- `--diff` uses `git diff --name-only --diff-filter=ACMR <base>...HEAD`, where `base` is auto-detected from `GITHUB_BASE_REF`.

### GitLab CI

```yaml
eliza:
  script:
    - python -m eliza --diff --format gitlab --report-file gl-code-quality-report.json src/
  artifacts:
    reports:
      codequality: gl-code-quality-report.json
```

- `--format gitlab` emits Code Quality JSON with MD5 fingerprints based on `(file, line, rule)`.

---

## Baseline Workflow

```bash
# one-time: record current state
python -m eliza --baseline .eliza-baseline.json --update-baseline src/

# in CI: fail only on new issues, print delta to stderr
python -m eliza --baseline .eliza-baseline.json src/
```

- Baseline format is `{version, files: {path: {rule: count}}}`.
- Each issue is matched against the budget by `(file, rule)` and consumes one slot; the surplus fails the run.
- `--baseline-strict` shows all issues regardless of baseline (audit mode).
- The delta summary is printed to `stderr` with ✅/❌ per changed count.

---

## Autofixes

Two rules have safe, deterministic autofixes:

- **`ELIZA-010`** — `except:` → `except Exception:` (preserves trailing comment).
- **`ELIZA-014`** — text-mode `open(...)` without `encoding=` → inserts `encoding="utf-8"`.

```bash
python -m eliza --fix-dry-run src/  # show diff, do not write
python -m eliza --fix src/          # apply
```

The `open()` fix is AST-driven: it locates the call node, checks the actual mode argument (so `open("backup.txt")` is not broken by a naive `"b" in line` check), and skips binary modes. Multi-line `open()` calls are skipped rather than mangled.

---

## Design Notes

- **AST, not regex:** Source is parsed with `ast.parse`. Rules operate on nodes, not text. This is what makes `ELIZA-002` (blocking-in-async) possible at all: the visitor tracks `self.client = AsyncClient(...)` in `__init__` and records `InitAttr(is_async=True)`. Later, `self.client.get(...)` inside `async def` is not flagged, because the client is known to be async. A regex linter cannot do this.
- **`_init_attrs` and `_params`:** Two scopes are tracked per class/function:
  - `_init_attrs: Dict[str, InitAttr]` — attributes assigned in `__init__` via a constructor call. Records `ctor`, `is_async`, `has_timeout`. Used by `_is_network_call`, `_is_llm_call`, `_is_blocking_db_call`, `_caller_has_timeout`.
  - `_params: Dict[str, ParamInfo]` — function parameters with annotations. Used to avoid `ELIZA-002` false positives on FastAPI-style `async def endpoint(db: AsyncSession)`.
  - `_init_attrs` is cleared on `visit_ClassDef` so attributes do not leak between classes.
- **`to_thread` argument semantics:** `asyncio.to_thread(f, g())` does not make `g()` safe — `g()` is evaluated synchronously before `to_thread` is entered. The visitor visits `to_thread`'s arguments with `_in_safe_wrapper=False`, so `g()` is still checked. Only the call itself is marked safe.
- **Baseline is non-mutating:** `filter_by_baseline` copies the budget map before consuming slots. The original `Baseline` object is not modified, so diff against the on-disk file works correctly.
- **`--diff` uses three-dot `git diff`:** `base...HEAD` diffs against the merge-base, which is correct for PRs on stale branches. `git diff base` (two-dot) would include unrelated changes merged into `base` since the branch diverged.

---

## Limitations

These are honest constraints, not bugs to be fixed in the next patch:

- **`ELIZA-019` is catalog-only.** No detector yet for untyped `dict`/`Any` in signatures. It requires annotation collection (partially done via `_params`) and a policy about what counts as "typed enough".
- **Custom rules in `.rules` are catalog-only.** No regex or plugin detector. Detectors live in code.
- **`ELIZA-026` can be noisy on comprehensions.** `[x for x in xs]` flags `x` if inside a function. Add an `isinstance(parent, ast.comprehension)` guard if this is a problem for your codebase.
- **`ELIZA-028` is heuristic.** It looks for `hashlib.md5`/`sha1` near identifiers or literals containing `password`/`secret`/`token`. Without data-flow analysis, `hashlib.md5(p.encode())` where `p` is a password will be missed. Accepted trade-off.
- **`ELIZA-008` entropy threshold is `4.5` over `>=8` chars.** Base64 secrets pass; short API keys without a known prefix may not. Known prefixes (`sk-`, `ghp_`, `AKIA`, `AIza`, `eyJ`, `xoxb-`) are matched regardless of length.
- **`ELIZA-017` requires parent pointers.** Set by `check_file` before visiting. If you call `SeniorElizaVisitor` directly without setting `_parent`, every `create_task` will be flagged.
- **Multi-line `open()` calls are not autofixed.** Only single-line calls. A partial fix that breaks syntax is worse than no fix.
- **No data-flow analysis.** Taint from `input()` to `eval()`, secret from env to log — not tracked. Out of scope for an AST linter.

---

## Architecture

```text
eliza/
├── __init__.py      # version
├── __main__.py      # python -m eliza entry
├── cli.py           # argparse, main(), check_file, git diff, CI format detection
├── config.py        # pyproject.toml, .elizaignore, .rules loaders
├── visitor.py       # SeniorElizaVisitor, Issue, InitAttr, ExceptContext, _params
├── rules.py         # RULES_CATALOG, DEPRECATED_IMPORTS table, lookup_deprecated
├── baseline.py      # Baseline, filter_by_baseline (non-mutating)
├── fixes.py         # apply_fixes, AST-based open() encoding fix
└── report.py        # text / json / github / gitlab renderers
```

- `visitor.py` is the core.
- `rules.py` is pure data (catalog + deprecated imports table).
- `config.py` has three independent loaders, each returning a dataclass with a warnings list that `cli.py` drains to stderr.
- `baseline.py` is deliberately minimal — it must stay non-mutating.

---

## Extending

### Add a rule

1. Add an entry to `RULES_CATALOG` in `rules.py`:
   ```python
   "ELIZA-036": ("WARN", "Description")
   ```
2. Emit it from `SeniorElizaVisitor` via:
   ```python
   self._warn(node, "ELIZA-036", "message")
   ```
3. If it has an autofix, add a handler in `fixes.py` and allow-list the rule ID there.

### Add a deprecated import

Append a `DeprecatedImport` to `_STDLIB` or `_THIRD_PARTY` in `rules.py`:

```python
DeprecatedImport(
    "some_module",
    "`some_module` is deprecated; use `other_module`.",
    severity="WARN",
    symbols=("old_function",),  # optional: only flag `from some_module import old_function`
)
```

`lookup_deprecated(module, symbol)` handles both `import module` and `from module import symbol`.

---

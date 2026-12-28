# Project Engineering Standards & AI Agent Workflow

You are working in a Python codebase protected by strict automated static analysis (`black`, `ruff`, `mypy`, and **ELIZA AST Linter**).

## Mandatory Verification Loop (Before Finishing Any Task)

Before reporting that a task is complete, you **MUST** execute the following pipeline and fix every error or warning:

1. **Auto-format & safe AST fixes**:
   ```bash
   invoke format
   ```
2. **Run linters & type checks on modified files**:
   ```bash
   invoke linters --diff
   ```
3. **Run test suite** (if logic or public interfaces changed):
   ```bash
   pytest -q
   ```

> **CRITICAL RULE ON SUPPRESSIONS:**
> Never add `# eliza: ignore[...]`, `# type: ignore`, or `# noqa` comments to silence warnings unless explicitly instructed by the user. Fix the underlying architectural or typing issue instead.

---

## Coding Standards Enforced by ELIZA

Write code that passes these checks on the first pass:

### 1. Async & Event Loop Safety
- **No blocking I/O in `async def`**: Never call `requests`, `urllib`, `time.sleep()`, synchronous `open()`, or synchronous DB drivers inside `async` functions (`ELIZA-002`, `ELIZA-014`). Use async clients (`httpx.AsyncClient`, `AsyncSession`, `aiofiles`) or offload via `await asyncio.to_thread(...)`.
- **No nested `asyncio.run()`**: Never call `asyncio.run()` inside an already running event loop (`ELIZA-031`).
- **Concurrency over sequential `await`**: Avoid sequential `await` inside `for` loops (`ELIZA-018`); batch independent I/O calls with `asyncio.gather()` or `asyncio.TaskGroup`.
- **Task lifecycle**: Always store a reference to `asyncio.create_task(...)` or await it; never leave fire-and-forget tasks unreferenced (`ELIZA-017`).

### 2. LLM, Agents & Network Resilience
- **Explicit timeouts**: Every HTTP, DB, or LLM client/call must specify an explicit `timeout=` (`ELIZA-011`).
- **Bounded generation**: Every LLM completion call (`create`, `invoke`, `ainvoke`) must specify `max_tokens` or `max_output_tokens` (`ELIZA-021`).
- **Connection pooling**: Instantiate stateful clients (`AsyncOpenAI`, `AsyncClient`, `ClientSession`) once in `__init__`, factory functions, or dependency injection—never inside regular request handlers (`ELIZA-015`).
- **Bounded loops & memory**:
  - Never write `while True:` without a `break`, `return`, or `raise` exit guard (`ELIZA-013`).
  - When appending to conversation history (`messages`, `history`, `context`) inside a loop, always bound its size (`messages[-N:]` or `collections.deque(maxlen=N)`) (`ELIZA-020`).
  - Wrap LLM/network calls inside loops with retry/backoff (`tenacity`) (`ELIZA-024`).
- **Safe tool output parsing**: Always wrap `json.loads()` or `model_validate()` on LLM/tool outputs in `try/except` (`ELIZA-022`).

### 3. Error Handling & Logging
- **Never swallow exceptions**: Never use bare `except:` or `except BaseException:` (`ELIZA-010`). Never silently ignore exceptions (`except Exception: pass`) outside `validate_*` / `is_*` / `check_*` helpers (`ELIZA-004`).
- **Preserve tracebacks**: Inside `except` blocks, either re-raise (`raise`) or use `logger.exception(...)` / `logger.error(..., exc_info=True)` (`ELIZA-005`). Avoid nested `try/except` blocks inside `except` handlers (`ELIZA-007`).
- **Structured logging**: Use `logger` instead of `print()` in library/application modules (`ELIZA-009`).

### 4. Typing, Security & Clean Python
- **Strict data contracts**: Do not use untyped `dict` or `Any` in public function parameters (`ELIZA-019`). Define explicit Pydantic `BaseModel` or `TypedDict` schemas.
- **No hardcoded secrets or prompt leaks**: Load credentials from environment variables without hardcoded fallback secrets (`ELIZA-008`). Never log variables containing `api_key`, `token`, `password`, or `system_prompt` (`ELIZA-023`).
- **Safe primitives**:
  - Always pass `encoding="utf-8"` to text-mode `open()` inside a `with` statement (`ELIZA-014`, `ELIZA-032`).
  - Never use `eval()`, `exec()`, `pickle.loads()`, `subprocess(..., shell=True)`, or `yaml.load()` without `SafeLoader` (`ELIZA-012`, `ELIZA-016`).
  - Use `secrets` instead of `random` for tokens (`ELIZA-027`), `time.monotonic()` for durations (`ELIZA-030`), `datetime.now(timezone.utc)` instead of `utcnow()` (`ELIZA-033`), and explicit `if ...: raise` instead of `assert` for input validation (`ELIZA-029`).
  - Use descriptive variable names (`>= 4` chars in function scopes, avoiding generic names like `data`, `res`, `tmp`) (`ELIZA-026`).

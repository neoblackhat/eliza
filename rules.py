from __future__ import annotations

from dataclasses import dataclass

RULES_CATALOG: dict[str, tuple[str, str]] = {
    "ELIZA-000": ("ERROR", "SyntaxError or invalid UTF-8 encoding in Python file"),
    "ELIZA-001": (
        "ERROR",
        "Calling `get_or_create_collection()` on read/migration operations",
    ),
    "ELIZA-002": (
        "ERROR",
        "Blocking I/O or sync DB call inside `async def` (blocks event loop)",
    ),
    "ELIZA-003": ("ERROR", "Unbounded vector DB `.get()` without `limit=` or `ids=`"),
    "ELIZA-004": ("ERROR", "Exception swallowed without `raise` or error logging"),
    "ELIZA-005": (
        "ERROR",
        "`logger.error()` without `exc_info=True` or re-raising (drops traceback)",
    ),
    "ELIZA-006": (
        "ERROR",
        "Mutable default argument (`list`/`dict`/`set`) in function signature",
    ),
    "ELIZA-007": ("ERROR", "Nested `try/except` inside an exception handler"),
    "ELIZA-008": (
        "ERROR",
        "Possible hardcoded credential/secret in variable assignment",
    ),
    "ELIZA-009": (
        "WARN",
        "Using `print()` instead of structured `logger` in production code",
    ),
    "ELIZA-010": (
        "ERROR",
        "Bare `except:` or `except BaseException:` catching system exits",
    ),
    "ELIZA-011": ("ERROR", "Network or LLM API call without an explicit `timeout=`"),
    "ELIZA-012": (
        "ERROR",
        "Dynamic code execution via `eval()` or `exec()` (RCE risk)",
    ),
    "ELIZA-013": ("ERROR", "`while True:` loop without `break`, `return`, or `raise`"),
    "ELIZA-014": (
        "ERROR",
        "Sync `open()` in `async def` or text `open()` without `encoding='utf-8'`",
    ),
    "ELIZA-015": (
        "ERROR",
        "Instantiating stateful HTTP/LLM client outside `__init__` (no pooling)",
    ),
    "ELIZA-016": (
        "ERROR",
        "Command injection (`shell=True`) or unsafe deserialization "
        "(`pickle`/`yaml.load`)",
    ),
    "ELIZA-017": (
        "WARN",
        "Fire-and-forget `asyncio.create_task()` without keeping a reference",
    ),
    "ELIZA-018": (
        "INFO",
        "Sequential `await` inside a `for` loop (N+1 network latency)",
    ),
    "ELIZA-019": (
        "INFO",
        "Untyped `dict` or `Any` in function signature instead of Pydantic/TypedDict",
    ),
    "ELIZA-020": (
        "ERROR",
        "Unbounded `.append()` to message/context list inside a loop without trimming",
    ),
    "ELIZA-021": ("ERROR", "LLM call without `max_tokens`/`max_output_tokens`"),
    "ELIZA-022": (
        "ERROR",
        "Tool-call result parsed (`json.loads`/`model_validate`) outside `try/except`",
    ),
    "ELIZA-023": ("ERROR", "Possible secret/system prompt leak into logs or `print()`"),
    "ELIZA-024": ("WARN", "LLM/network call inside a loop without retry/backoff"),
    "ELIZA-025": ("WARN", "Deprecated/removed stdlib or library import"),
    "ELIZA-026": ("WARN", "Short or non-descriptive variable name"),
    "ELIZA-027": (
        "ERROR",
        "Insecure randomness for secrets (`random` instead of `secrets`)",
    ),
    "ELIZA-028": ("ERROR", "Weak hash for passwords (`md5`/`sha1`)"),
    "ELIZA-029": ("WARN", "`assert` used for input validation (disabled under `-O`)"),
    "ELIZA-030": (
        "WARN",
        "`time.time()` used for duration measurement (use `time.monotonic()`)",
    ),
    "ELIZA-031": ("ERROR", "`asyncio.run()` called inside `async def`"),
    "ELIZA-032": ("WARN", "Resource opened without `with` (leaks file descriptor)"),
    "ELIZA-033": ("WARN", "Naive datetime (`datetime.utcnow()` deprecated in 3.12)"),
    "ELIZA-034": ("INFO", "`any([...])`/`all([...])` allocates a list; use generator"),
    "ELIZA-035": ("WARN", "`if len(x) > 0:` instead of `if x:`"),
}


# ---------------------------------------------------------------------------
# Deprecated imports table
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DeprecatedImport:
    module: str  # dotted path as it appears in `import X` / `from X import Y`
    message: str
    since: str | None = None
    severity: str = "WARN"
    # if `symbols` is set, only those `from module import symbol` are flagged
    symbols: tuple[str, ...] | None = None


# stdlib removals / deprecations
_STDLIB: tuple[DeprecatedImport, ...] = (
    DeprecatedImport("imp", "`imp` was removed in Python 3.12; use `importlib`."),
    DeprecatedImport(
        "distutils",
        "`distutils` was removed in Python 3.12; use `setuptools` or `sysconfig`.",
    ),
    DeprecatedImport(
        "asynchat", "`asynchat` was removed in Python 3.12; use `asyncio`."
    ),
    DeprecatedImport(
        "asyncore", "`asyncore` was removed in Python 3.12; use `asyncio`."
    ),
    DeprecatedImport("smtpd", "`smtpd` was removed in Python 3.12."),
    DeprecatedImport(
        "cgi", "`cgi` was removed in Python 3.13; use `urllib.parse` / `multipart`."
    ),
    DeprecatedImport("cgitb", "`cgitb` was removed in Python 3.13."),
    DeprecatedImport(
        "crypt", "`crypt` was removed in Python 3.13; use `passlib`/`argon2-cffi`."
    ),
    DeprecatedImport("telnetlib", "`telnetlib` was removed in Python 3.13."),
    DeprecatedImport("nntplib", "`nntplib` was removed in Python 3.13."),
    DeprecatedImport("uu", "`uu` was removed in Python 3.13."),
    DeprecatedImport("aifc", "`aifc` was removed in Python 3.13."),
    DeprecatedImport("audioop", "`audioop` was removed in Python 3.13."),
    DeprecatedImport("chunk", "`chunk` was removed in Python 3.13."),
    DeprecatedImport("msilib", "`msilib` was removed in Python 3.13."),
    DeprecatedImport("nis", "`nis` was removed in Python 3.13."),
    DeprecatedImport("ossaudiodev", "`ossaudiodev` was removed in Python 3.13."),
    DeprecatedImport("spwd", "`spwd` was removed in Python 3.13."),
    DeprecatedImport("sunau", "`sunau` was removed in Python 3.13."),
    DeprecatedImport("xdrlib", "`xdrlib` was removed in Python 3.13."),
    DeprecatedImport(
        "pkg_resources",
        "`pkg_resources` is deprecated; "
        "use `importlib.metadata` / `importlib.resources`.",
    ),
    DeprecatedImport(
        "asyncio",
        "`asyncio.coroutine` was removed in Python 3.11; use `async def`.",
        symbols=("coroutine",),
    ),
    DeprecatedImport(
        "asyncio",
        "`asyncio.get_event_loop()` is deprecated inside running loops.",
        symbols=("get_event_loop",),
    ),
    DeprecatedImport(
        "datetime",
        "`datetime.utcnow()` is deprecated in 3.12; use `datetime.now(timezone.utc)`.",
        symbols=("utcnow",),
    ),
    DeprecatedImport(
        "datetime",
        "`datetime.utcfromtimestamp()` is deprecated in 3.12.",
        symbols=("utcfromtimestamp",),
    ),
    DeprecatedImport(
        "typing",
        "`typing.ByteString` is deprecated; use `bytes | bytearray | memoryview`.",
        symbols=("ByteString",),
    ),
)

# third-party
_THIRD_PARTY: tuple[DeprecatedImport, ...] = (
    DeprecatedImport(
        "pytz",
        "`pytz` is superseded by stdlib `zoneinfo` (Python 3.9+).",
        severity="INFO",
    ),
    DeprecatedImport(
        "openai",
        "`openai.ChatCompletion` is from the <1.0 API;"
        " use `client.chat.completions.create(...)`.",
        symbols=("ChatCompletion",),
    ),
    DeprecatedImport(
        "openai",
        "`openai.Completion` is from the <1.0 API;"
        " use `client.completions.create(...)`.",
        symbols=("Completion",),
    ),
    DeprecatedImport(
        "openai",
        "`openai.Embedding` is from the <1.0 API;"
        " use `client.embeddings.create(...)`.",
        symbols=("Embedding",),
    ),
    DeprecatedImport(
        "pydantic",
        "`parse_obj`/`parse_raw` are deprecated in Pydantic v2;"
        " use `model_validate`/`model_validate_json`.",
        symbols=("parse_obj", "parse_raw"),
    ),
    DeprecatedImport(
        "pydantic",
        "`.dict()`/`.json()` are deprecated in Pydantic v2;"
        " use `model_dump`/`model_dump_json`.",
        symbols=("dict", "json"),
    ),
    DeprecatedImport(
        "requests",
        "Sync `requests` inside `async def` blocks the event loop; "
        "use `httpx.AsyncClient`.",
        severity="INFO",
    ),
    DeprecatedImport(
        "urllib.request",
        "Sync `urllib.request` inside `async def`; " "use `httpx`/`aiohttp`.",
        severity="INFO",
    ),
)

DEPRECATED_IMPORTS: dict[str, tuple[DeprecatedImport, ...]] = {}
for _d in _STDLIB + _THIRD_PARTY:
    DEPRECATED_IMPORTS.setdefault(_d.module, ())
    DEPRECATED_IMPORTS[_d.module] = DEPRECATED_IMPORTS[_d.module] + (_d,)


def lookup_deprecated(
    module: str, symbol: str | None = None
) -> DeprecatedImport | None:
    """Return the first matching DeprecatedImport for
    `import module` or `from module import symbol`."""
    entries = DEPRECATED_IMPORTS.get(module)
    if not entries:
        return None
    for e in entries:
        if e.symbols is None:
            if symbol is None:
                return e
            # module-level rule also applies to `from module import symbol`
            return e
        if symbol is not None and symbol in e.symbols:
            return e
    return None


WARNING_RULES = {r for r, (sev, _) in RULES_CATALOG.items() if sev == "WARN"}
INFO_RULES = {r for r, (sev, _) in RULES_CATALOG.items() if sev == "INFO"}

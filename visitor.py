from __future__ import annotations

import ast
import math
import re
from collections import Counter
from dataclasses import dataclass

from rules import lookup_deprecated

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
CONTEXT_LIST_HINTS = (
    "messages",
    "history",
    "chat_history",
    "context",
    "memory",
    "prompt",
)
TRIM_METHOD_HINTS = (
    "pop",
    "clear",
    "trim",
    "truncate",
    "compress",
    "summarize",
    "popleft",
)
BLOCKING_DB_METHODS = {
    "get",
    "upsert",
    "add",
    "query",
    "delete",
    "count",
    "get_collection",
}
BLOCKING_MODULES = {
    "requests",
    "urllib",
    "psycopg2",
    "sqlite3",
    "pymysql",
    "redis",
    "boto3",
    "time",
    "concurrent",
}
BLOCKING_CALLS = {("time", "sleep")}
FORBIDDEN_READ_CALLS = {"get_or_create_collection"}
SAFE_ASYNC_WRAPPERS = {"to_thread", "run_in_executor"}
STATEFUL_CLIENTS = {
    "AsyncClient",
    "ClientSession",
    "AsyncOpenAI",
    "OpenAI",
    "AsyncAnthropic",
    "Anthropic",
}
# NOTE: bare `Client` removed from STATEFUL_CLIENTS (too generic: Kafka, DB, etc.)

NETWORK_CLIENTS = {
    "httpx",
    "aiohttp",
    "requests",
    "openai",
    "anthropic",
    "session",
    "http",
    "api",
    "llm",
    "model",
    "chat",
    "AsyncClient",
    "ClientSession",
    "AsyncOpenAI",
    "OpenAI",
    "AsyncAnthropic",
    "Anthropic",
}
NETWORK_METHODS = {"get", "post", "put", "delete", "patch", "request", "send", "create"}

LLM_METHODS = {"create", "chat", "completion", "invoke", "acreate", "ainvoke"}
LLM_CTORS = {"AsyncOpenAI", "OpenAI", "AsyncAnthropic", "Anthropic"}
LLM_MAX_TOKENS_KW = {"max_tokens", "max_output_tokens", "max_completion_tokens"}
RETRY_HINTS = {
    "retry",
    "backoff",
    "tenacity",
    "sleep",
    "wait_exponential",
    "retry_if_exception",
}

DANGEROUS_BUILTINS = {"eval", "exec"}
DB_HINTS = (
    "col",
    "collection",
    "chroma",
    "db",
    "database",
    "store",
    "index",
    "s3",
    "vector",
    "qdrant",
    "pinecone",
    "faiss",
    "milvus",
)
SECRET_VAR_HINTS = (
    "api_key",
    "secret",
    "password",
    "token",
    "access_key",
    "private_key",
    "jwt",
)
SECRET_LOG_HINTS = (
    "system_prompt",
    "api_key",
    "secret",
    "password",
    "token",
    "access_key",
    "authorization",
)

# ELIZA-008 patterns: known secret prefixes
SECRET_PREFIXES = (
    "sk-",
    "sk_live_",
    "pk_live_",
    "ghp_",
    "gho_",
    "ghu_",
    "ghs_",
    "ghr_",
    "AKIA",
    "AIza",
    "xoxb-",
    "xoxp-",
    "eyJ",
    "Bearer ",
    "-----BEGIN",
)
_SECRET_JWT = re.compile(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")

ASYNC_ATTR_HINTS = ("async", "aio", "awaitable")
ASYNC_ANNOTATION_HINTS = (
    "AsyncSession",
    "AsyncEngine",
    "AsyncClient",
    "AsyncConnection",
    "AsyncCursor",
)

INIT_LIKE_METHODS = {
    "__init__",
    "__aenter__",
    "setup",
    "initialize",
    "init",
    "connect",
    "startup",
}
FACTORY_PREFIXES = ("create_", "build_", "make_", "get_", "_get_", "new_", "_create_")
SWALLOW_OK_PREFIXES = ("validate_", "is_", "try_", "check_", "has_", "load_", "load")

# Short / non-descriptive names (ELIZA-026)
GENERIC_NAMES = {
    "data",
    "result",
    "res",
    "tmp",
    "temp",
    "obj",
    "val",
    "value",
    "info",
    "item",
    "thing",
    "stuff",
    "foo",
    "bar",
    "baz",
}
SHORT_NAME_EXEMPT = {"i", "j", "k", "x", "y", "z", "n", "m", "_"}

IGNORE_PATTERN = re.compile(
    r"#\s*eliza:\s*ignore\[([A-Z]+-\d+)\]\s*(?:—|--|-|:)\s*(.{5,})"
)


@dataclass
class Issue:
    file: str
    line: int
    rule: str
    message: str
    severity: str = ""


@dataclass
class ExceptContext:
    has_raise: bool = False
    has_exception_log: bool = False
    has_error_log: bool = False
    has_warning_log: bool = False


@dataclass
class InitAttr:
    ctor: str
    is_async: bool = False
    has_timeout: bool = False
    annotation: str | None = None  # e.g. "AsyncSession"


@dataclass
class ParamInfo:
    name: str
    annotation: str | None = None


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = Counter(s)
    length = len(s)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _annotation_to_str(ann: ast.expr | None) -> str | None:
    if ann is None:
        return None
    if isinstance(ann, ast.Name):
        return ann.id
    if isinstance(ann, ast.Attribute):
        return ann.attr
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        return ann.value
    if isinstance(ann, ast.Subscript):
        return _annotation_to_str(ann.value)
    return None


class SeniorElizaVisitor(ast.NodeVisitor):
    def __init__(
        self,
        filename: str,
        source_lines: list[str],
        rules_severity: dict[str, str] | None = None,
    ):
        self.filename = filename
        self.source_lines = source_lines
        self._rules_severity = rules_severity or {}
        self.issues: list[Issue] = []
        self._in_async = False
        self._in_safe_wrapper = False
        self._sync_for_depth = 0
        self._loop_has_batch_await_stack: list[bool] = []
        self._function_stack: list[str] = []
        self._class_stack: list[str] = []
        self._except_stack: list[ExceptContext] = []
        self._try_depth = 0
        self._init_attrs: dict[str, InitAttr] = {}
        self._params: dict[str, ParamInfo] = {}
        self._in_main = False
        self._bounded_deques: set[str] = set()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _severity(self, rule_id: str) -> str:
        if rule_id in self._rules_severity:
            return self._rules_severity[rule_id]
        return "ERROR"

    def _warn(self, node: ast.AST, rule_id: str, msg: str) -> None:
        self.issues.append(
            Issue(
                file=self.filename,
                line=getattr(node, "lineno", 0),
                rule=rule_id,
                message=msg,
                severity=self._severity(rule_id),
            )
        )

    def _current_func(self) -> str:
        return self._function_stack[-1] if self._function_stack else ""

    def _is_in_init(self) -> bool:
        return self._current_func() in INIT_LIKE_METHODS

    def _is_factory(self) -> bool:
        return self._current_func().startswith(FACTORY_PREFIXES)

    def _is_swallow_ok(self) -> bool:
        return self._current_func().startswith(SWALLOW_OK_PREFIXES)

    # ------------------------------------------------------------------
    # scope
    # ------------------------------------------------------------------
    def visit_Module(self, node: ast.Module) -> None:
        for stmt in node.body:
            if isinstance(stmt, ast.If) and self._is_main_guard(stmt.test):
                self._in_main = True
                for child in stmt.body:
                    self.visit(child)
                self._in_main = False
            else:
                self.visit(stmt)
        self._bounded_deques = set()
        self._init_attrs.clear()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        saved_init = self._init_attrs
        self._init_attrs = {}
        self._class_stack.append(node.name)
        try:
            self.generic_visit(node)
        finally:
            self._class_stack.pop()
            self._init_attrs = saved_init

    @staticmethod
    def _is_main_guard(test: ast.expr) -> bool:
        if not isinstance(test, ast.Compare):
            return False
        if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
            return False
        left, right = test.left, test.comparators[0]

        def is_name(n: ast.expr) -> bool:
            return isinstance(n, ast.Name) and n.id == "__name__"

        def is_main(n: ast.expr) -> bool:
            return isinstance(n, ast.Constant) and n.value == "__main__"

        return (is_name(left) and is_main(right)) or (is_main(left) and is_name(right))

    def _enter_function(self, node: ast.AST, is_async: bool) -> None:
        self._check_mutable_defaults(node)
        self._params = {}
        self._collect_params(node)
        self._check_untyped_params(node)
        self._in_async = is_async
        func_name = node.name  # type: ignore[attr-defined]
        self._function_stack.append(func_name)
        if func_name == "__init__":
            self._init_attrs = {}

    def _exit_function(
        self, node: ast.AST, prev_async: bool, prev_params: dict[str, ParamInfo]
    ) -> None:
        self._function_stack.pop()
        self._in_async = prev_async
        self._params = prev_params

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        prev_async = self._in_async
        prev_params = self._params
        self._enter_function(node, is_async=False)
        try:
            self.generic_visit(node)
        finally:
            self._exit_function(node, prev_async, prev_params)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        prev_async = self._in_async
        prev_params = self._params
        self._enter_function(node, is_async=True)
        try:
            self.generic_visit(node)
        finally:
            self._exit_function(node, prev_async, prev_params)

    def _collect_params(self, node: ast.AST) -> None:
        args = getattr(node, "args", None)
        if not args:
            return
        all_args = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
        if args.vararg:
            all_args.append(args.vararg)
        if args.kwarg:
            all_args.append(args.kwarg)
        for a in all_args:
            ann = _annotation_to_str(a.annotation) if a.annotation else None
            self._params[a.arg] = ParamInfo(name=a.arg, annotation=ann)

    def _check_untyped_params(self, node: ast.AST) -> None:
        """ELIZA-019: untyped dict or Any in public function signatures."""
        func_name = getattr(node, "name", "")
        if func_name.startswith("_"):
            return
        args = getattr(node, "args", None)
        if not args:
            return
        regular_args = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
        for a in regular_args:
            if a.arg in {"self", "cls"} or a.annotation is None:
                continue
            ann_str = _annotation_to_str(a.annotation)
            if ann_str in {"dict", "Dict", "Any"}:
                self._warn(
                    a,
                    "ELIZA-019",
                    f"Parameter `{a.arg}` is typed as `{ann_str}`. "
                    "Use a Pydantic `BaseModel` or `TypedDict` for structured data.",
                )

    def _check_mutable_defaults(self, node: ast.AST) -> None:
        args = getattr(node, "args", None)
        if not args:
            return
        defaults = list(args.defaults) + [d for d in args.kw_defaults if d is not None]
        for default in defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._warn(
                    default,
                    "ELIZA-006",
                    "Mutable default argument (list/dict/set)."
                    " Use `None` and initialize inside the function.",
                )

    # ------------------------------------------------------------------
    # ELIZA-025: deprecated imports
    # ------------------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            entry = lookup_deprecated(alias.name, symbol=None)
            if entry:
                self._warn(node, "ELIZA-025", f"`import {alias.name}`: {entry.message}")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        for alias in node.names:
            if alias.name == "*":
                entry = lookup_deprecated(module, symbol=None)
                if entry:
                    self._warn(
                        node, "ELIZA-025", f"`from {module} import *`: {entry.message}"
                    )
                continue
            entry = lookup_deprecated(module, symbol=alias.name)
            if entry:
                self._warn(
                    node,
                    "ELIZA-025",
                    f"`from {module} import {alias.name}`: {entry.message}",
                )
        self.generic_visit(node)

    # ------------------------------------------------------------------
    # assignments
    # ------------------------------------------------------------------
    def visit_Assign(self, node: ast.Assign) -> None:
        self._check_secret_assignment(node.targets, node.value)
        self._track_bounded_deque(node.targets, node.value)
        self._track_init_attr(node.targets, node.value)
        self._check_env_default_secret(node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self._check_secret_assignment([node.target], node.value)
            self._track_bounded_deque([node.target], node.value)
            self._track_init_attr([node.target], node.value)
            self._check_env_default_secret(node.value)
        self.generic_visit(node)

    def _track_bounded_deque(self, targets: list[ast.expr], value: ast.expr) -> None:
        if (
            isinstance(value, ast.Call)
            and self._get_call_name(value.func) == "deque"
            and any(
                kw.arg == "maxlen" and kw.value is not None for kw in value.keywords
            )
        ):
            for tgt in targets:
                if isinstance(tgt, ast.Name):
                    self._bounded_deques.add(tgt.id.lower())

    def _track_init_attr(self, targets: list[ast.expr], value: ast.expr) -> None:
        if not self._is_in_init():
            return
        if not isinstance(value, ast.Call):
            return
        ctor = self._get_call_name(value.func)
        if not ctor:
            return
        for t in targets:
            if (
                isinstance(t, ast.Attribute)
                and isinstance(t.value, ast.Name)
                and t.value.id == "self"
            ):
                attr_name = t.attr
                is_async = (
                    ctor.startswith("Async")
                    or "aio" in ctor.lower()
                    or any(h in attr_name.lower() for h in ASYNC_ATTR_HINTS)
                )
                has_timeout = any(
                    kw.arg == "timeout" for kw in value.keywords if kw.arg
                )
                self._init_attrs[attr_name] = InitAttr(
                    ctor=ctor, is_async=is_async, has_timeout=has_timeout
                )

    def _check_env_default_secret(self, value: ast.expr) -> None:
        """ELIZA-008: `os.getenv("API_KEY", "sk-hardcoded")`."""
        if not isinstance(value, ast.Call):
            return
        func = value.func
        func_name = self._get_call_name(func)
        if func_name not in {"getenv", "get"}:
            return
        root = self._get_root_name(func)
        if (
            (root == "os" and func_name == "getenv")
            or (root == "environ" and func_name == "get")
        ) and (
            len(value.args) >= 2
            and isinstance(value.args[1], ast.Constant)
            and isinstance(value.args[1].value, str)
        ):
            default = value.args[1].value
            key_name = (
                value.args[0].value.lower()
                if isinstance(value.args[0], ast.Constant)
                and isinstance(value.args[0].value, str)
                else ""
            )
            if any(h in key_name for h in SECRET_VAR_HINTS):
                self._warn(
                    value,
                    "ELIZA-008",
                    f"Hardcoded default secret in `{root}.{func_name}(...)`: "
                    f"{default!r}. "
                    "Load from env and fail fast if missing.",
                )

    def _check_secret_assignment(
        self, targets: list[ast.expr], value: ast.expr
    ) -> None:
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            return
        val = value.value.strip()
        if not val:
            return
        if val.startswith(
            ("http", "/", "env:", "${", "<", "mock", "test", "dummy", "example")
        ):
            return
        looks_like_secret = False
        if (
            any(val.startswith(p) for p in SECRET_PREFIXES)
            or _SECRET_JWT.match(val)
            or len(val) >= 8
            and _shannon_entropy(val) >= 4.5
        ):
            looks_like_secret = True

        for target in targets:
            name = None
            if isinstance(target, ast.Name):
                name = target.id
            elif isinstance(target, ast.Attribute):
                name = target.attr
            if not name:
                continue
            if not any(h in name.lower() for h in SECRET_VAR_HINTS):
                continue
            if looks_like_secret or len(val) >= 12:
                self._warn(
                    target,
                    "ELIZA-008",
                    f"Possible hardcoded credential in `{name}`. Load secrets from environment/config.",
                )

    # ------------------------------------------------------------------
    # loops
    # ------------------------------------------------------------------
    def visit_For(self, node: ast.For) -> None:
        self._sync_for_depth += 1
        self._loop_has_batch_await_stack.append(self._node_has_batch_await(node))
        if self._loop_has_llm_call(node) and not self._loop_has_retry(node):
            self._warn(
                node,
                "ELIZA-024",
                "LLM/network call inside a loop without retry/backoff. "
                "Transient failures will abort the whole loop. "
                "Add `tenacity`/`backoff`.",
            )
        try:
            self.generic_visit(node)
        finally:
            self._loop_has_batch_await_stack.pop()
            self._sync_for_depth -= 1

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        if self._loop_has_llm_call(node) and not self._loop_has_retry(node):
            self._warn(
                node,
                "ELIZA-024",
                "LLM/network call inside a loop without retry/backoff. "
                "Transient failures will abort the whole loop."
                " Add `tenacity`/`backoff`.",
            )
        self.generic_visit(node)

    def visit_While(self, node: ast.While) -> None:
        is_while_true = isinstance(node.test, ast.Constant) and node.test.value is True
        if is_while_true:
            has_exit = any(
                isinstance(n, (ast.Break, ast.Return, ast.Raise))
                for n in ast.walk(node)
            )
            if not has_exit:
                self._warn(
                    node,
                    "ELIZA-013",
                    "`while True:` loop has no `break`, `return`, or `raise`. "
                    "Add a `max_iterations` guard to prevent infinite agent loops.",
                )

        # ELIZA-020: unbounded append to context/messages in while loop
        appended_vars: set[str] = set()
        has_trimming = False
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func_name = self._get_call_name(child.func)
                chain = self._get_attr_chain(child.func)
                if func_name == "append" and len(chain) >= 2:
                    target = chain[-2].lower()
                    if target not in self._bounded_deques and any(
                        h in target for h in CONTEXT_LIST_HINTS
                    ):
                        appended_vars.add(target)
                if any(h in func_name.lower() for h in TRIM_METHOD_HINTS):
                    has_trimming = True
                if func_name in {"maxlen"}:
                    has_trimming = True
            if isinstance(child, ast.Subscript) and isinstance(child.slice, ast.Slice):
                target = self._get_root_name(child.value).lower()
                if any(h in target for h in CONTEXT_LIST_HINTS):
                    has_trimming = True
            if isinstance(child, ast.Assign):
                for tgt in child.targets:
                    if (
                        isinstance(tgt, ast.Name)
                        and any(h in tgt.id.lower() for h in CONTEXT_LIST_HINTS)
                        and isinstance(child.value, ast.Subscript)
                        and isinstance(child.value.slice, ast.Slice)
                    ):
                        has_trimming = True
            if isinstance(child, ast.Delete):
                for tgt in child.targets:
                    if isinstance(tgt, ast.Subscript):
                        target = self._get_root_name(tgt.value).lower()
                        if any(h in target for h in CONTEXT_LIST_HINTS):
                            has_trimming = True
        if appended_vars and not has_trimming:
            self._warn(
                node,
                "ELIZA-020",
                f"Unbounded `.append()` "
                f"to `{', '.join(sorted(appended_vars))}` "
                f"inside a `while` loop "
                "without trimming. Add a sliding window (`messages[-N:]`), "
                "`deque(maxlen=N)`, "
                "or token-budget trimmer to prevent context overflow.",
            )

        if self._loop_has_llm_call(node) and not self._loop_has_retry(node):
            self._warn(
                node,
                "ELIZA-024",
                "LLM/network call inside "
                "a loop without retry/backoff. "
                "Transient failures will abort "
                "the whole loop. Add `tenacity`/`backoff`.",
            )

        self.generic_visit(node)

    def _loop_has_llm_call(self, node: ast.AST) -> bool:
        for child in ast.walk(node):
            if isinstance(child, ast.Call) and self._is_llm_call(child):
                return True
        return False

    def _loop_has_retry(self, node: ast.AST) -> bool:
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and child.id.lower() in RETRY_HINTS:
                return True
            if isinstance(child, ast.Attribute) and child.attr.lower() in RETRY_HINTS:
                return True
            if isinstance(child, ast.Call):
                fn = self._get_call_name(child.func)
                if fn in RETRY_HINTS or fn == "sleep":
                    return True
        return False

    def _node_has_batch_await(self, node: ast.AST) -> bool:
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                fn = self._get_call_name(child.func)
                if fn in {"gather", "TaskGroup", "wait", "as_completed", "Semaphore"}:
                    return True
            if isinstance(child, ast.AsyncWith):
                return True
        return False

    def visit_Await(self, node: ast.Await) -> None:
        if self._sync_for_depth > 0 and not any(self._loop_has_batch_await_stack):
            self._warn(
                node,
                "ELIZA-018",
                "`await` inside a `for` loop executes sequentially (N+1 latency). "
                "Consider batching with `asyncio.gather()` or `asyncio.TaskGroup`.",
            )
        self.generic_visit(node)

    # ------------------------------------------------------------------
    # exceptions
    # ------------------------------------------------------------------
    def visit_Try(self, node: ast.Try) -> None:
        self._try_depth += 1
        try:
            self.generic_visit(node)
        finally:
            self._try_depth -= 1

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id == "BaseException"
        ):
            self._warn(
                node,
                "ELIZA-010",
                "Bare `except:` or `except BaseException:` catches SystemExit/KeyboardInterrupt. "
                "Catch `Exception` or a specific error class.",
            )

        if self._except_stack:
            self._warn(
                node,
                "ELIZA-007",
                "Nested `try/except` inside an exception handler masks root causes. "
                "Extract cleanup/fallback logic into a dedicated helper.",
            )

        ctx = ExceptContext()
        self._except_stack.append(ctx)
        self.generic_visit(node)
        self._except_stack.pop()

        is_import_error = (
            isinstance(node.type, ast.Name) and node.type.id == "ImportError"
        )
        if (
            not ctx.has_raise
            and not self._is_swallow_ok()
            and not is_import_error
            and (
                ctx.has_warning_log or not (ctx.has_error_log or ctx.has_exception_log)
            )
        ):
            self._warn(
                node,
                "ELIZA-004",
                "Exception swallowed without raise (or downgraded to warning/info). "
                "Propagate critical errors or justify why silent fallback is safe.",
            )

        if ctx.has_error_log and not ctx.has_exception_log and not ctx.has_raise:
            self._warn(
                node,
                "ELIZA-005",
                "Using logger.error() without exc_info=True or re-raising drops the stack trace. "
                "Use logger.exception() instead.",
            )

    def visit_Raise(self, node: ast.Raise) -> None:
        if self._except_stack:
            self._except_stack[-1].has_raise = True
        self.generic_visit(node)

    # ------------------------------------------------------------------
    # calls
    # ------------------------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:
        func_name = self._get_call_name(node.func)
        root_obj = self._get_root_name(node.func)
        attr_chain = self._get_attr_chain(node.func)
        kw_names = {kw.arg for kw in node.keywords if kw.arg}

        # ELIZA-017: fire-and-forget create_task()
        if func_name == "create_task":
            parent = getattr(node, "_parent", None)
            if isinstance(parent, ast.Expr):
                self._warn(
                    node,
                    "ELIZA-017",
                    "Fire-and-forget `asyncio.create_task()`"
                    " without keeping a reference. "
                    "GC may cancel the task mid-execution and swallow exceptions.",
                )

        # exception context tracking
        if self._except_stack:
            ctx = self._except_stack[-1]
            if func_name == "exception":
                ctx.has_exception_log = True
            elif func_name in {"error", "critical"}:
                if self._has_true_kwarg(node, "exc_info"):
                    ctx.has_exception_log = True
                else:
                    ctx.has_error_log = True
            elif func_name == "print" and any(
                kw.arg == "file" and self._get_call_name(kw.value) == "stderr"
                for kw in node.keywords
            ):
                ctx.has_exception_log = True
            elif func_name in {"warning", "info", "debug"}:
                ctx.has_warning_log = True

        # ELIZA-023: leak system_prompt / secret into logs
        if func_name in {
            "info",
            "debug",
            "warning",
            "error",
            "exception",
            "critical",
            "print",
        } and self._args_contain_secret(node):
            self._warn(
                node,
                "ELIZA-023",
                f"Possible secret/system prompt leak into `{func_name}()`. "
                "Redact before logging.",
            )

        # ELIZA-001
        if func_name in FORBIDDEN_READ_CALLS:
            self._warn(
                node,
                "ELIZA-001",
                f"Calling `{func_name}()` can silently create an empty collection. "
                f"Use `get_collection()` for read/migration operations.",
            )

        # ELIZA-015: stateful client outside __init__
        if (
            func_name in STATEFUL_CLIENTS
            and not self._is_in_init()
            and not self._is_factory()
        ):
            self._warn(
                node,
                "ELIZA-015",
                f"Instantiating `{func_name}()` "
                f"inside a regular function disables connection pooling. "
                "Initialize it once in `__init__` "
                "or via lifespan/dependency injection.",
            )

        # ELIZA-016: subprocess
        if func_name in {
            "run",
            "Popen",
            "call",
            "check_output",
            "create_subprocess_shell",
        } and (
            self._has_true_kwarg(node, "shell")
            or func_name == "create_subprocess_shell"
        ):
            self._warn(
                node,
                "ELIZA-016",
                "Subprocess with"
                " `shell=True` allows command injection from LLM outputs. "
                "Pass a list of arguments with `shell=False`.",
            )

        # ELIZA-016: unsafe deserialization (yaml.load with SafeLoader is OK)
        if root_obj in {"pickle", "dill"} and func_name in {"load", "loads"}:
            self._warn(
                node,
                "ELIZA-016",
                f"Unsafe deserialization via `{root_obj}.{func_name}()`."
                f" Use `json.loads()`.",
            )
        if root_obj == "yaml" and func_name in {"load", "load_all"}:
            if "Loader" not in kw_names:
                self._warn(
                    node,
                    "ELIZA-016",
                    "`yaml.load()` without `Loader=SafeLoader`"
                    " allows arbitrary object construction. "
                    "Use `yaml.safe_load()` or pass `Loader=yaml.SafeLoader`.",
                )
            else:
                safe_loaders = {"SafeLoader", "CSafeLoader", "BaseLoader"}
                has_safe_loader = False
                for kw in node.keywords:
                    if kw.arg == "Loader":
                        val = kw.value
                        if (
                            isinstance(val, ast.Attribute) and val.attr in safe_loaders
                        ) or (isinstance(val, ast.Name) and val.id in safe_loaders):
                            has_safe_loader = True
                if not has_safe_loader:
                    self._warn(
                        node,
                        "ELIZA-016",
                        "`yaml.load()` with a non-safe Loader. Use `yaml.SafeLoader`.",
                    )

        # ELIZA-002: blocking call in async
        if self._in_async and not self._in_safe_wrapper:
            if self._is_blocking_db_call(
                attr_chain, func_name, node
            ) or self._is_blocking_stdlib_call(root_obj, func_name):
                call_repr = ".".join(attr_chain) if attr_chain else func_name
                self._warn(
                    node,
                    "ELIZA-002",
                    f"Blocking call `{call_repr}()` "
                    f"inside `async def` blocks the event loop. "
                    f"Wrap it in `await asyncio.to_thread(...)`"
                    f" or use an async client.",
                )
            elif func_name == "sleep" and root_obj in {"time", ""}:
                self._warn(
                    node,
                    "ELIZA-002",
                    "`time.sleep()` inside `async def`"
                    " blocks the event loop. Use `await asyncio.sleep(...)`.",
                )

        # ELIZA-003: unbounded db .get()
        if (
            func_name == "get"
            and self._looks_like_db_call(attr_chain, node)
            and "limit" not in kw_names
            and "ids" not in kw_names
            and "id" not in kw_names
        ):
            self._warn(
                node,
                "ELIZA-003",
                "Unbounded `.get()` without `limit=` or `ids=` loads the entire collection into RAM. "
                "Fetch data in batches using `limit` and `offset`.",
            )

        # ELIZA-009: print
        if (
            func_name == "print"
            and isinstance(node.func, ast.Name)
            and not self._in_main
        ):
            self._warn(
                node,
                "ELIZA-009",
                "Use structured `logger` instead of"
                " `print()` in production modules.",
            )

        # ELIZA-011: network call without timeout
        if (
            self._is_network_call(node)
            and "timeout" not in kw_names
            and not self._caller_has_timeout(attr_chain)
        ):
            call_repr = ".".join(attr_chain)
            self._warn(
                node,
                "ELIZA-011",
                f"Network/LLM call `{call_repr}()` has no explicit `timeout=`. "
                "Hanging external APIs will stall the agent indefinitely.",
            )

        # ELIZA-021: LLM call without max_tokens
        if self._is_llm_call(node) and not (LLM_MAX_TOKENS_KW & kw_names):
            call_repr = ".".join(attr_chain)
            self._warn(
                node,
                "ELIZA-021",
                f"LLM call `{call_repr}()` "
                f"without `max_tokens`/`max_output_tokens`. "
                "Model may return unbounded output and blow up cost/latency.",
            )

        # ELIZA-022: tool-call result parsed outside try
        if (
            func_name in {"loads", "model_validate", "parse_obj"}
            and self._try_depth == 0
        ) and any(
            isinstance(arg, ast.Name)
            and any(
                h in arg.id.lower() for h in ("tool", "result", "response", "output")
            )
            for arg in node.args
        ):
            self._warn(
                node,
                "ELIZA-022",
                f"`{func_name}()` on tool-call result outside `try/except`. "
                "LLM may return invalid JSON; wrap parsing in try.",
            )

        # ELIZA-012: eval/exec
        if func_name in DANGEROUS_BUILTINS and isinstance(node.func, ast.Name):
            self._warn(
                node,
                "ELIZA-012",
                f"Dynamic code execution via `{func_name}()` "
                f"is a critical security risk (RCE). "
                "Use `ast.literal_eval()` or `json.loads()` instead.",
            )

        # ELIZA-032 & ELIZA-014: open()
        if func_name == "open" and isinstance(node.func, ast.Name):
            if getattr(self, "_with_depth", 0) == 0:
                self._warn(
                    node,
                    "ELIZA-032",
                    "Resource opened without `with` (leaks file descriptor).",
                )
            if self._in_async and not self._in_safe_wrapper:
                self._warn(
                    node,
                    "ELIZA-014",
                    "Synchronous `open()` inside `async def`"
                    " blocks the event loop. "
                    "Use `aiofiles` or `asyncio.to_thread()`.",
                )
            else:
                mode = self._get_open_mode(node)
                if "b" not in mode and "encoding" not in kw_names:
                    self._warn(
                        node,
                        "ELIZA-014",
                        "Text `open()` without"
                        " `encoding='utf-8'` causes platform-dependent bugs.",
                    )

        # ELIZA-027: random for secrets
        if root_obj == "random" and func_name in {
            "random",
            "randint",
            "choice",
            "randrange",
            "uniform",
        }:
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                if (
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and any(h in arg.value.lower() for h in SECRET_VAR_HINTS)
                ):
                    self._warn(
                        node,
                        "ELIZA-027",
                        "`random` module "
                        "is not cryptographically secure."
                        " Use `secrets` for tokens/keys.",
                    )
                    break

        # ELIZA-028: weak hash for passwords
        if root_obj == "hashlib" and func_name in {"md5", "sha1"}:
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                if (
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and any(
                        h in arg.value.lower()
                        for h in ("password", "passwd", "secret", "token")
                    )
                ):
                    self._warn(
                        node,
                        "ELIZA-028",
                        f"`hashlib.{func_name}()`"
                        f" is too weak for passwords. "
                        f"Use `bcrypt`/`argon2-cffi`/`hashlib.pbkdf2_hmac`.",
                    )
                    break
            for v in ast.walk(node):
                if isinstance(v, ast.Name) and any(
                    h in v.id.lower() for h in ("password", "passwd", "secret")
                ):
                    self._warn(
                        node,
                        "ELIZA-028",
                        f"`hashlib.{func_name}()` "
                        f"is too weak for passwords."
                        f" Use `bcrypt`/`argon2-cffi`/`hashlib.pbkdf2_hmac`.",
                    )
                    break

        # ELIZA-030: time.time() for duration
        if root_obj == "time" and func_name == "time":
            self._warn(
                node,
                "ELIZA-030",
                "`time.time()`"
                " is not monotonic. Use `time.monotonic()` for durations.",
            )

        # ELIZA-031: asyncio.run() inside async
        if self._in_async and func_name == "run" and root_obj == "asyncio":
            self._warn(
                node,
                "ELIZA-031",
                "`asyncio.run()` cannot be called from a running event loop. "
                "Use `await` on the coroutine directly.",
            )

        # ELIZA-033: datetime.utcnow()
        if root_obj == "datetime" and func_name == "utcnow":
            self._warn(
                node,
                "ELIZA-033",
                "`datetime.utcnow()` "
                "is deprecated in 3.12 and returns a naive datetime. "
                "Use `datetime.now(timezone.utc)`.",
            )

        # ELIZA-034: any([...]) / all([...])
        if (
            func_name in {"any", "all"}
            and isinstance(node.func, ast.Name)
            and node.args
            and isinstance(node.args[0], (ast.ListComp, ast.List, ast.Tuple))
        ):
            self._warn(
                node,
                "ELIZA-034",
                f"`{func_name}([...])` allocates a list; use a generator `{func_name}(x for x in ...)`.",
            )

        # safe wrapper handling (do NOT mark args as safe)
        if func_name in SAFE_ASYNC_WRAPPERS:
            prev = self._in_safe_wrapper
            for arg in node.args:
                self._in_safe_wrapper = False
                self.visit(arg)
            for kw in node.keywords:
                self._in_safe_wrapper = False
                self.visit(kw.value)
            self._in_safe_wrapper = prev
            return

        self.generic_visit(node)

    # ------------------------------------------------------------------
    # ELIZA-026: short / non-descriptive names
    # ------------------------------------------------------------------
    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            name = node.id
            if name in SHORT_NAME_EXEMPT or name.startswith("_"):
                self.generic_visit(node)
                return
            if len(name) <= 2 and self._is_meaningful_context(node):
                self._warn(
                    node,
                    "ELIZA-026",
                    f"Variable name `{name}` is too short; use a descriptive name.",
                )
            elif name.lower() in GENERIC_NAMES:
                self._warn(
                    node,
                    "ELIZA-026",
                    f"Variable name `{name}`"
                    f" is non-descriptive; use a domain-specific name.",
                )
        self.generic_visit(node)

    def _is_meaningful_context(self, node: ast.Name) -> bool:
        if self._current_func() in {"", "<module>"}:
            return False
        curr = getattr(node, "_parent", None)
        while isinstance(curr, (ast.Tuple, ast.List)):
            curr = getattr(curr, "_parent", None)
        return not isinstance(curr, (ast.comprehension, ast.For, ast.AsyncFor))

    # ------------------------------------------------------------------
    # ELIZA-035: if len(x) > 0
    # ------------------------------------------------------------------
    def visit_If(self, node: ast.If) -> None:
        test = node.test
        if (
            isinstance(test, ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], (ast.Gt, ast.GtE))
        ):
            left = test.left
            right = test.comparators[0]
            if (
                isinstance(left, ast.Call)
                and self._get_call_name(left.func) == "len"
                and isinstance(right, ast.Constant)
                and right.value in (0,)
            ):
                self._warn(
                    node,
                    "ELIZA-035",
                    "`if len(x) > 0:` is redundant; use `if x:` directly.",
                )
        self.generic_visit(node)

    # ------------------------------------------------------------------
    # ELIZA-029: assert
    # ------------------------------------------------------------------
    def visit_Assert(self, node: ast.Assert) -> None:
        if not self._in_main:
            self._warn(
                node,
                "ELIZA-029",
                "`assert` is disabled under `python -O`."
                " Use explicit `if ...: raise` for input validation.",
            )
        self.generic_visit(node)

    # ------------------------------------------------------------------
    # ELIZA-032: open() without with
    # ------------------------------------------------------------------
    def visit_With(self, node: ast.With) -> None:
        self._with_depth = getattr(self, "_with_depth", 0) + 1
        try:
            self.generic_visit(node)
        finally:
            self._with_depth -= 1

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._with_depth = getattr(self, "_with_depth", 0) + 1
        try:
            self.generic_visit(node)
        finally:
            self._with_depth -= 1

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _args_contain_secret(self, node: ast.Call) -> bool:
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            for v in ast.walk(arg):
                if isinstance(v, ast.Name) and any(
                    h in v.id.lower() for h in SECRET_LOG_HINTS
                ):
                    return True
                if isinstance(v, ast.Attribute) and any(
                    h in v.attr.lower() for h in SECRET_LOG_HINTS
                ):
                    return True
        return False

    def _is_blocking_db_call(
        self, attr_chain: list[str], func_name: str, node: ast.Call | None = None
    ) -> bool:
        if func_name not in BLOCKING_DB_METHODS:
            return False
        if not self._looks_like_db_call(attr_chain, node):
            return False
        for part in attr_chain[:-1]:
            info = self._init_attrs.get(part)
            if info and info.is_async:
                return False
            param = self._params.get(part)
            if (
                param
                and param.annotation
                and any(h in param.annotation for h in ASYNC_ANNOTATION_HINTS)
            ):
                return False
        return True

    def _is_blocking_stdlib_call(self, root_obj: str, func_name: str) -> bool:
        if root_obj in BLOCKING_MODULES and func_name not in {"sleep"}:
            return True
        if (root_obj, func_name) in BLOCKING_CALLS:
            return True
        return func_name == "sleep" and root_obj == ""

    def _caller_has_timeout(self, attr_chain: list[str]) -> bool:
        for part in attr_chain[:-1]:
            info = self._init_attrs.get(part)
            if info and info.has_timeout:
                return True
        return False

    @staticmethod
    def _get_call_name(func_node: ast.expr) -> str:
        if isinstance(func_node, ast.Name):
            return func_node.id
        if isinstance(func_node, ast.Attribute):
            return func_node.attr
        return ""

    @staticmethod
    def _get_root_name(func_node: ast.expr) -> str:
        curr = func_node
        while isinstance(curr, ast.Attribute):
            curr = curr.value
        if isinstance(curr, ast.Call):
            return SeniorElizaVisitor._get_root_name(curr.func)
        return curr.id if isinstance(curr, ast.Name) else ""

    @staticmethod
    def _get_attr_chain(func_node: ast.expr) -> list[str]:
        chain: list[str] = []
        curr = func_node
        while isinstance(curr, ast.Attribute):
            chain.append(curr.attr)
            curr = curr.value
        if isinstance(curr, ast.Name):
            chain.append(curr.id)
        elif isinstance(curr, ast.Call):
            chain.extend(reversed(SeniorElizaVisitor._get_attr_chain(curr.func)))
        return list(reversed(chain))

    @staticmethod
    def _looks_like_db_call(
        attr_chain: list[str], node: ast.Call | None = None
    ) -> bool:
        if len(attr_chain) < 2:
            return False
        # Avoid false positives on plain dict `.get("key")`
        if (
            node is not None
            and attr_chain[-1] == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            return False
        obj_parts = [p.lower() for p in attr_chain[:-1] if p not in {"self", "cls"}]
        for part in obj_parts:
            for hint in DB_HINTS:
                if part == hint or part.endswith(hint) or part.startswith(hint):
                    return True
        return False

    @staticmethod
    def _has_true_kwarg(node: ast.Call, kw_name: str) -> bool:
        for kw in node.keywords:
            if (
                kw.arg == kw_name
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
            ):
                return True
        return False

    @staticmethod
    def _get_open_mode(node: ast.Call) -> str:
        if (
            len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            return node.args[1].value
        for kw in node.keywords:
            if (
                kw.arg == "mode"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                return kw.value.value
        return "r"

    # ------------------------------------------------------------------
    # network / LLM detection (uses _init_attrs and _params)
    # ------------------------------------------------------------------
    def _is_network_call(self, node: ast.Call) -> bool:
        func_name = self._get_call_name(node.func)
        if func_name not in NETWORK_METHODS:
            return False
        chain = self._get_attr_chain(node.func)
        if not chain or chain[-1] != func_name:
            return False
        network_lower = {c.lower() for c in NETWORK_CLIENTS}
        # 1) root is a known network module
        if any(c.lower() in network_lower for c in chain[:-1]):
            return True
        # 2) object was created in __init__ or passed as typed param
        for part in chain[:-1]:
            info = self._init_attrs.get(part)
            if info and info.ctor.lower() in network_lower:
                return True
            param = self._params.get(part)
            if param and param.annotation and param.annotation.lower() in network_lower:
                return True
        return False

    def _is_llm_call(self, node: ast.Call) -> bool:
        func_name = self._get_call_name(node.func)
        if func_name not in LLM_METHODS:
            return False
        chain = self._get_attr_chain(node.func)
        if not chain or chain[-1] != func_name:
            return False
        llm_modules = {"openai", "anthropic", "litellm", "cohere", "groq"}
        # 1) root module name
        if any(c.lower() in llm_modules for c in chain[:-1]):
            return True
        # 2) object created in __init__ or passed as typed param
        for part in chain[:-1]:
            info = self._init_attrs.get(part)
            if info and info.ctor in LLM_CTORS:
                return True
            param = self._params.get(part)
            if param and param.annotation and param.annotation in LLM_CTORS:
                return True
        return False

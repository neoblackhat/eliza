from __future__ import annotations

import ast
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from baseline import Baseline, filter_by_baseline  # noqa: E402
from cli import check_file  # noqa: E402
from config import load_elizaignore, load_rules_file  # noqa: E402
from fixes import apply_fixes  # noqa: E402
from rules import RULES_CATALOG  # noqa: E402
from visitor import Issue, SeniorElizaVisitor  # noqa: E402


def lint_code(code: str) -> list[str]:
    src = textwrap.dedent(code).lstrip("\n")
    lines = src.splitlines()
    tree = ast.parse(src)
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child._parent = parent  # type: ignore[attr-defined]
    severities = {rid: sev for rid, (sev, _) in RULES_CATALOG.items()}
    visitor = SeniorElizaVisitor("test.py", lines, rules_severity=severities)
    visitor.visit(tree)
    return [issue.rule for issue in visitor.issues]


def test_eliza_001_get_or_create_collection() -> None:
    assert "ELIZA-001" in lint_code("col = client.get_or_create_collection('docs')")


def test_eliza_002_blocking_in_async() -> None:
    bad = """
    import requests
    async def fetch():
        return requests.get("https://example.com", timeout=5)
    """
    assert "ELIZA-002" in lint_code(bad)

    good_init = """
    class Service:
        def __init__(self):
            self.client = AsyncClient(timeout=5)
        async def fetch(self):
            return await self.client.get("https://example.com")
    """
    assert "ELIZA-002" not in lint_code(good_init)

    good_param = """
    async def handler(db: AsyncSession):
        return await db.query()
    """
    assert "ELIZA-002" not in lint_code(good_param)

    bad_to_thread = """
    import asyncio, requests
    async def fetch():
        return await asyncio.to_thread(print, requests.get("https://x.com", timeout=5))
    """
    assert "ELIZA-002" in lint_code(bad_to_thread)


def test_eliza_003_unbounded_vector_get() -> None:
    assert "ELIZA-003" in lint_code("vector_db.get()")
    assert "ELIZA-003" not in lint_code("vector_db.get(limit=100)")
    assert "ELIZA-003" not in lint_code("vector_db.get(ids=['1'])")
    assert "ELIZA-003" not in lint_code('user_index.get("user_id")')


def test_eliza_004_and_005_exceptions() -> None:
    swallowed = """
    try:
        work()
    except Exception:
        pass
    """
    assert "ELIZA-004" in lint_code(swallowed)
    optional_import = """
    try:
        import tomllib
    except ImportError:
        tomllib = None
    """
    assert "ELIZA-004" not in lint_code(optional_import)

    no_exc_info = """
    import logging
    logger = logging.getLogger(__name__)
    try:
        work()
    except Exception:
        logger.error("failed")
    """
    assert "ELIZA-005" in lint_code(no_exc_info)

    good_exc = """
    import logging
    logger = logging.getLogger(__name__)
    try:
        work()
    except Exception:
        logger.exception("failed")
    """
    rules = lint_code(good_exc)
    assert "ELIZA-004" not in rules
    assert "ELIZA-005" not in rules


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("def f(items=[]): pass", True),
        ("def f(cfg={}): pass", True),
        ("def f(items=None): pass", False),
    ],
)
def test_eliza_006_mutable_defaults(code: str, expected: bool) -> None:
    assert ("ELIZA-006" in lint_code(code)) is expected


def test_eliza_007_nested_try_in_except() -> None:
    code = """
    try:
        a()
    except Exception:
        try:
            cleanup()
        except Exception:
            pass
    """
    assert "ELIZA-007" in lint_code(code)


def test_eliza_008_hardcoded_secrets() -> None:
    assert "ELIZA-008" in lint_code('api_key = "sk-1234567890abcdef"')
    assert "ELIZA-008" in lint_code('key = os.getenv("API_KEY", "sk-fallback-secret")')
    assert "ELIZA-008" not in lint_code('api_key = os.getenv("API_KEY")')


def test_eliza_009_print_statement() -> None:
    assert "ELIZA-009" in lint_code('def run():\n    print("hello")')
    main_code = """
    if __name__ == "__main__":
        print("cli output")
    """
    assert "ELIZA-009" not in lint_code(main_code)


def test_eliza_010_bare_except() -> None:
    assert "ELIZA-010" in lint_code("try:\n    x()\nexcept:\n    raise")
    assert "ELIZA-010" in lint_code("try:\n    x()\nexcept BaseException:\n    raise")


def test_eliza_011_missing_timeout() -> None:
    assert "ELIZA-011" in lint_code('httpx.get("https://example.com")')
    assert "ELIZA-011" not in lint_code('httpx.get("https://example.com", timeout=10)')


def test_eliza_012_eval_exec() -> None:
    assert "ELIZA-012" in lint_code("eval(user_input)")
    assert "ELIZA-012" in lint_code("exec(code_str)")


def test_eliza_013_infinite_while_true() -> None:
    assert "ELIZA-013" in lint_code("while True:\n    step()")
    assert "ELIZA-013" not in lint_code("while True:\n    if done():\n        break")


def test_eliza_014_and_032_open_usage() -> None:
    rules = lint_code('file_handle = open("data.txt", "r")')
    assert "ELIZA-014" in rules
    assert "ELIZA-032" in rules

    good = 'with open("data.txt", "r", encoding="utf-8") as file_handle:\n    pass'
    good_rules = lint_code(good)
    assert "ELIZA-014" not in good_rules
    assert "ELIZA-032" not in good_rules

    bin_code = 'with open("data.bin", "rb") as file_handle:\n    pass'
    assert "ELIZA-014" not in lint_code(bin_code)


def test_eliza_015_stateful_client_outside_init() -> None:
    bad = """
    async def handle():
        client = AsyncClient(timeout=5)
    """
    assert "ELIZA-015" in lint_code(bad)

    factory = """
    def create_client():
        return AsyncClient(timeout=5)
    """
    assert "ELIZA-015" not in lint_code(factory)


def test_eliza_016_command_injection_and_deserialization() -> None:
    assert "ELIZA-016" in lint_code('subprocess.run("ls -la", shell=True)')
    assert "ELIZA-016" in lint_code(
        "pickle.loads(raw_bytes)"
    )  # Распаковка кортежей в циклах разрешена
    assert "ELIZA-016" in lint_code("yaml.load(stream)")
    assert "ELIZA-016" not in lint_code("yaml.load(stream, Loader=yaml.SafeLoader)")


def test_eliza_017_fire_and_forget_task() -> None:
    bad = """
    import asyncio
    async def main():
        asyncio.create_task(bg())
    """
    assert "ELIZA-017" in lint_code(bad)

    good = """
    import asyncio
    async def main():
        task = asyncio.create_task(bg())
        await task
    """
    assert "ELIZA-017" not in lint_code(good)


def test_eliza_018_sequential_await_in_loop() -> None:
    bad = """
    async def fetch_all(urls):
        for url in urls:
            await fetch(url)
    """
    assert "ELIZA-018" in lint_code(bad)

    stream = """
    async def read_stream(chunks):
        async for chunk in chunks:
            await process(chunk)
    """
    assert "ELIZA-018" not in lint_code(stream)


def test_eliza_019_untyped_params() -> None:
    assert "ELIZA-019" in lint_code("def process(payload: dict) -> None:\n    pass")
    assert "ELIZA-019" in lint_code("def process(payload: Any) -> None:\n    pass")
    assert "ELIZA-019" not in lint_code(
        "def process(payload: UserModel) -> None:\n    pass"
    )


def test_eliza_020_unbounded_context_append() -> None:
    bad = """
    while running():
        messages.append({"role": "user", "content": "hi"})
    """
    assert "ELIZA-020" in lint_code(bad)

    good = """
    while running():
        messages.append({"role": "user", "content": "hi"})
        messages = messages[-20:]
    """
    assert "ELIZA-020" not in lint_code(good)


def test_eliza_021_llm_without_max_tokens() -> None:
    bad = 'openai.chat.completions.create(model="gpt-4o", messages=[], timeout=10)'
    good = (
        'openai.chat.completions.create(model="gpt-4o", messages=[], '
        "max_tokens=512, timeout=10)"
    )
    assert "ELIZA-021" in lint_code(bad)
    assert "ELIZA-021" not in lint_code(good)


def test_eliza_022_unprotected_tool_parse() -> None:
    assert "ELIZA-022" in lint_code("parsed = json.loads(tool_result)")
    assert "ELIZA-022" not in lint_code(
        "try:\n    parsed = json.loads(tool_result)\nexcept Exception:\n    raise"
    )


def test_eliza_023_secret_in_logs() -> None:
    assert "ELIZA-023" in lint_code('logger.info(f"Prompt: {system_prompt}")')
    assert "ELIZA-023" in lint_code("logger.debug(self.api_key)")


def test_eliza_024_llm_in_loop_without_retry() -> None:
    bad = """
    for prompt in prompts:
        openai.chat.completions.create(
            model="gpt-4o", messages=[], max_tokens=100, timeout=10
        )
    """
    assert "ELIZA-024" in lint_code(bad)


def test_eliza_025_deprecated_imports() -> None:
    assert "ELIZA-025" in lint_code("import imp")
    assert "ELIZA-025" in lint_code("from datetime import utcnow")


def test_eliza_026_short_and_generic_names() -> None:
    assert "ELIZA-026" in lint_code("def fn():\n    ab = 1")
    assert "ELIZA-026" in lint_code("def fn():\n    data = 1")
    assert "ELIZA-026" not in lint_code("def fn():\n    user_count = 1")
    loop_unpack = """
    def fn(pairs):
        for k, v in pairs:
            pass
    """
    assert "ELIZA-026" not in lint_code(loop_unpack)


def test_eliza_027_and_028_crypto() -> None:
    assert "ELIZA-027" in lint_code('tok = random.choice("api_key_chars")')
    assert "ELIZA-028" in lint_code(
        "digest = hashlib.md5(password.encode()).hexdigest()"
    )


def test_eliza_029_030_031_033_034_035_misc() -> None:
    assert "ELIZA-029" in lint_code("def check(val_x):\n    assert val_x > 0")
    assert "ELIZA-030" in lint_code("start = time.time()")
    assert "ELIZA-031" in lint_code("async def fn():\n    asyncio.run(other())")
    assert "ELIZA-033" in lint_code("now = datetime.utcnow()")
    assert "ELIZA-034" in lint_code("ok = any([flag for flag in flags])")
    assert "ELIZA-035" in lint_code("if len(items) > 0:\n    pass")


def test_inline_ignore_and_configs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".elizaignore").write_text(
        "ELIZA-009 scripts/*.py --- CLI scripts use stdout\n",
        encoding="utf-8",
    )
    (tmp_path / ".rules").write_text(
        '{"overrides": {"ELIZA-035": {"enabled": false}}}\n',
        encoding="utf-8",
    )
    script = tmp_path / "scripts" / "run.py"
    script.parent.mkdir()
    script.write_text(
        textwrap.dedent("""
            def main():
                print("allowed via .elizaignore")
                if len(items) > 0:  # disabled via .rules
                    eval("1+1")  # eliza: ignore[ELIZA-012] --- safe constant expression
        """),
        encoding="utf-8",
    )

    ignore_file = load_elizaignore(tmp_path)
    rules_file = load_rules_file(tmp_path)
    assert ignore_file.warnings == []
    assert rules_file.warnings == []

    monkeypatch.chdir(tmp_path)
    issues = check_file(
        Path("scripts/run.py"),
        ignored_rules=set(),
        rules_severity={},
        rules_file=rules_file,
        ignore_file=ignore_file,
    )
    assert issues == []


def test_baseline_non_mutating() -> None:
    issues = [
        Issue("a.py", 1, "ELIZA-009", "msg", "WARN"),
        Issue("a.py", 2, "ELIZA-009", "msg", "WARN"),
        Issue("b.py", 1, "ELIZA-011", "msg", "ERROR"),
    ]
    baseline = Baseline(version=1, files={"a.py": {"ELIZA-009": 1}})
    remaining, suppressed = filter_by_baseline(issues, baseline)
    assert suppressed == 1
    assert len(remaining) == 2
    assert baseline.files["a.py"]["ELIZA-009"] == 1


def test_autofixes_010_and_014(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(
        textwrap.dedent("""
            try:
                file_obj = open("notes.txt", "r")
            except:
                pass
        """).lstrip("\n"),
        encoding="utf-8",
    )

    fixes = apply_fixes([sample], dry_run=False)
    rules_fixed = {fix.rule for fix in fixes}
    assert rules_fixed == {"ELIZA-010", "ELIZA-014"}

    updated = sample.read_text(encoding="utf-8")
    assert 'open("notes.txt", "r", encoding="utf-8")' in updated
    assert "except Exception:" in updated


def test_edge_class_isolation_and_init_timeout() -> None:
    """self.client."""
    code = """
    class SafeService:
        def __init__(self):
            self.client = AsyncClient(timeout=10)

        async def fetch(self):
            return await self.client.get("https://example.com")

    class UnsafeService:
        def __init__(self):
            self.client = AsyncClient()

        async def fetch(self):
            return await self.client.get("https://example.com")
    """
    rules = lint_code(code)
    assert rules.count("ELIZA-011") == 1


def test_edge_gather_scope_isolation_in_loops() -> None:
    """N+1"""
    code = """
    import asyncio

    async def process(batch_a, batch_b):
        for item in batch_a:
            await asyncio.gather(work(item))

        for item in batch_b:
            await slow_io(item)
    """
    rules = lint_code(code)
    assert rules.count("ELIZA-018") == 1


def test_edge_yaml_unsafe_loader_variants() -> None:
    """yaml.load UnsafeLoader or without Loader fail, with CSafeLoader — ran."""
    assert "ELIZA-016" in lint_code("yaml.load(stream, Loader=yaml.UnsafeLoader)")
    assert "ELIZA-016" in lint_code("yaml.load_all(stream)")
    assert "ELIZA-016" not in lint_code("yaml.load(stream, Loader=yaml.CSafeLoader)")


def test_edge_context_trimming_variants_in_while() -> None:
    """ELIZA-020."""
    deque_code = """
    from collections import deque
    history = deque(maxlen=20)
    while running():
        history.append({"role": "user", "content": "ping"})
    """
    assert "ELIZA-020" not in lint_code(deque_code)

    del_code = """
    while running():
        messages.append({"role": "user", "content": "ping"})
        if len(messages) > 50:
            del messages[0]
    """
    assert "ELIZA-020" not in lint_code(del_code)


def test_edge_utf8_and_syntax_error_resilience(tmp_path: Path) -> None:
    """ELIZA-000."""
    broken_syntax = tmp_path / "broken.py"
    broken_syntax.write_text("def broken(:\n    pass\n", encoding="utf-8")

    bad_utf8 = tmp_path / "binary.py"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x01")

    rules_file = load_rules_file(tmp_path)
    ignore_file = load_elizaignore(tmp_path)

    syntax_issues = check_file(broken_syntax, set(), {}, rules_file, ignore_file)
    utf8_issues = check_file(bad_utf8, set(), {}, rules_file, ignore_file)

    assert len(syntax_issues) == 1 and syntax_issues[0].rule == "ELIZA-000"
    assert len(utf8_issues) == 1 and utf8_issues[0].rule == "ELIZA-000"

def test_edge_sync_wrapper_in_async_and_arguments() -> None:

    safe_wrapped = """
    import asyncio, requests

    async def fetch():
        return await asyncio.to_thread(requests.get, "https://example.com", timeout=5)
    """
    assert "ELIZA-002" not in lint_code(safe_wrapped)

    unsafe_arg = """
    import asyncio, time

    async def run():
        return await asyncio.to_thread(print, time.sleep(1))
    """
    assert "ELIZA-002" in lint_code(unsafe_arg)


def test_edge_baseline_budget_and_diff_calculation() -> None:
    """Baseline."""
    issues = [
        Issue("app.py", 10, "ELIZA-009", "msg1", "WARN"),
        Issue("app.py", 20, "ELIZA-009", "msg2", "WARN"),
        Issue("app.py", 30, "ELIZA-009", "msg3", "WARN"),
    ]
    baseline = Baseline(version=1, files={"app.py": {"ELIZA-009": 2}})
    remaining, suppressed = filter_by_baseline(issues, baseline)

    assert suppressed == 2
    assert len(remaining) == 1
    assert remaining[0].line == 30

    diff = baseline.diff(baseline.counts(issues))
    assert diff == {"app.py": {"ELIZA-009": (2, 3)}}


def test_edge_autofix_014_preserves_multibyte_utf8_offsets(tmp_path: Path) -> None:
    """ELIZA-014."""
    sample = tmp_path / "cyrillic.py"
    sample.write_text(
        'header = "Привет, мир!"; handle = open("log.txt", "w")\n',
        encoding="utf-8",
    )

    fixes = apply_fixes([sample], dry_run=False)
    assert len(fixes) == 1
    assert fixes[0].rule == "ELIZA-014"

    result = sample.read_text(encoding="utf-8")
    assert result == 'header = "Привет, мир!"; handle = open("log.txt", "w", encoding="utf-8")\n'


def test_edge_typed_param_llm_client_checks() -> None:
    """LLM max_tokens/timeout."""
    bad = """
    async def ask(client: AsyncOpenAI):
        return await client.chat.completions.create(model="gpt-4o", messages=[])
    """
    rules = lint_code(bad)
    assert "ELIZA-011" in rules
    assert "ELIZA-021" in rules


def test_edge_swallow_prefixes_and_re_raise_in_except() -> None:
    """validate_*/is_* ELIZA-004."""
    validator = """
    def is_valid_json(raw: str) -> bool:
        try:
            json.loads(raw)
            return True
        except Exception:
            return False
    """
    assert "ELIZA-004" not in lint_code(validator)

    reraised = """
    def parse_strict(raw: str):
        try:
            return json.loads(raw)
        except ValueError:
            raise
    """
    assert "ELIZA-004" not in lint_code(reraised)


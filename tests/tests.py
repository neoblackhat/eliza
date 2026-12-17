
from __future__ import annotations

import ast
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from baseline import Baseline, filter_by_baseline
from cli import check_file
from config import load_elizaignore, load_rules_file
from rules import RULES_CATALOG
from visitor import SeniorElizaVisitor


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


class TestElizaRules(unittest.TestCase):
    def test_eliza_001_get_or_create_collection(self):
        rules = lint_code("col = client.get_or_create_collection('docs')")
        self.assertIn("ELIZA-001", rules)

    def test_eliza_002_blocking_in_async(self):
        bad = """
        import requests
        async def fetch():
            return requests.get("https://example.com", timeout=5)
        """
        self.assertIn("ELIZA-002", lint_code(bad))

        good_init = """
        class Service:
            def __init__(self):
                self.client = AsyncClient(timeout=5)
            async def fetch(self):
                return await self.client.get("https://example.com")
        """
        self.assertNotIn("ELIZA-002", lint_code(good_init))

        good_param = """
        async def handler(db: AsyncSession):
            return await db.query()
        """
        self.assertNotIn("ELIZA-002", lint_code(good_param))

        bad_to_thread = """
        import asyncio, requests
        async def fetch():
            return await asyncio.to_thread(print, requests.get("https://x.com", timeout=5))
        """
        self.assertIn("ELIZA-002", lint_code(bad_to_thread))

    def test_eliza_003_unbounded_vector_get(self):
        self.assertIn("ELIZA-003", lint_code("vector_db.get()"))
        self.assertNotIn("ELIZA-003", lint_code("vector_db.get(limit=100)"))
        self.assertNotIn("ELIZA-003", lint_code("vector_db.get(ids=['1'])"))

    def test_eliza_004_and_005_exceptions(self):
        swallowed = """
        try:
            work()
        except Exception:
            pass
        """
        self.assertIn("ELIZA-004", lint_code(swallowed))

        no_exc_info = """
        import logging
        logger = logging.getLogger(__name__)
        try:
            work()
        except Exception:
            logger.error("failed")
        """
        self.assertIn("ELIZA-005", lint_code(no_exc_info))

        good_exc = """
        import logging
        logger = logging.getLogger(__name__)
        try:
            work()
        except Exception:
            logger.exception("failed")
        """
        rules = lint_code(good_exc)
        self.assertNotIn("ELIZA-004", rules)
        self.assertNotIn("ELIZA-005", rules)

    def test_eliza_006_mutable_defaults(self):
        self.assertIn("ELIZA-006", lint_code("def f(items=[]): pass"))
        self.assertIn("ELIZA-006", lint_code("def f(cfg={}): pass"))
        self.assertNotIn("ELIZA-006", lint_code("def f(items=None): pass"))

    def test_eliza_007_nested_try_in_except(self):
        code = """
        try:
            a()
        except Exception:
            try:
                cleanup()
            except Exception:
                pass
        """
        self.assertIn("ELIZA-007", lint_code(code))

    def test_eliza_008_hardcoded_secrets(self):
        self.assertIn("ELIZA-008", lint_code('api_key = "sk-1234567890abcdef"'))
        self.assertIn("ELIZA-008", lint_code('key = os.getenv("API_KEY", "sk-fallback-secret")'))
        self.assertNotIn("ELIZA-008", lint_code('api_key = os.getenv("API_KEY")'))

    def test_eliza_009_print_statement(self):
        self.assertIn("ELIZA-009", lint_code('def run():\n    print("hello")'))
        # Внутри if __name__ == "__main__": разрешено
        main_code = """
        if __name__ == "__main__":
            print("cli output")
        """
        self.assertNotIn("ELIZA-009", lint_code(main_code))

    def test_eliza_010_bare_except(self):
        self.assertIn("ELIZA-010", lint_code("try:\n    x()\nexcept:\n    raise"))
        self.assertIn("ELIZA-010", lint_code("try:\n    x()\nexcept BaseException:\n    raise"))

    def test_eliza_011_missing_timeout(self):
        self.assertIn("ELIZA-011", lint_code('httpx.get("https://example.com")'))
        self.assertNotIn("ELIZA-011", lint_code('httpx.get("https://example.com", timeout=10)'))

    def test_eliza_012_eval_exec(self):
        self.assertIn("ELIZA-012", lint_code("eval(user_input)"))
        self.assertIn("ELIZA-012", lint_code("exec(code_str)"))

    def test_eliza_013_infinite_while_true(self):
        self.assertIn("ELIZA-013", lint_code("while True:\n    step()"))
        self.assertNotIn("ELIZA-013", lint_code("while True:\n    if done():\n        break"))

    def test_eliza_014_and_032_open_usage(self):
        rules = lint_code('file_handle = open("data.txt", "r")')
        self.assertIn("ELIZA-014", rules)
        self.assertIn("ELIZA-032", rules)

        good = 'with open("data.txt", "r", encoding="utf-8") as file_handle:\n    pass'
        good_rules = lint_code(good)
        self.assertNotIn("ELIZA-014", good_rules)
        self.assertNotIn("ELIZA-032", good_rules)

        bin_code = 'with open("data.bin", "rb") as file_handle:\n    pass'
        self.assertNotIn("ELIZA-014", lint_code(bin_code))

    def test_eliza_015_stateful_client_outside_init(self):
        bad = """
        async def handle():
            client = AsyncClient(timeout=5)
        """
        self.assertIn("ELIZA-015", lint_code(bad))

        factory = """
        def create_client():
            return AsyncClient(timeout=5)
        """
        self.assertNotIn("ELIZA-015", lint_code(factory))

    def test_eliza_016_command_injection_and_deserialization(self):
        self.assertIn("ELIZA-016", lint_code('subprocess.run("ls -la", shell=True)'))
        self.assertIn("ELIZA-016", lint_code("pickle.loads(raw_bytes)"))
        self.assertIn("ELIZA-016", lint_code("yaml.load(stream)"))
        self.assertNotIn("ELIZA-016", lint_code("yaml.load(stream, Loader=yaml.SafeLoader)"))

    def test_eliza_017_fire_and_forget_task(self):
        bad = """
        import asyncio
        async def main():
            asyncio.create_task(bg())
        """
        self.assertIn("ELIZA-017", lint_code(bad))

        good = """
        import asyncio
        async def main():
            task = asyncio.create_task(bg())
            await task
        """
        self.assertNotIn("ELIZA-017", lint_code(good))

    def test_eliza_018_sequential_await_in_loop(self):
        bad = """
        async def fetch_all(urls):
            for url in urls:
                await fetch(url)
        """
        self.assertIn("ELIZA-018", lint_code(bad))

    def test_eliza_020_unbounded_context_append(self):
        bad = """
        while running():
            messages.append({"role": "user", "content": "hi"})
        """
        self.assertIn("ELIZA-020", lint_code(bad))

        good = """
        while running():
            messages.append({"role": "user", "content": "hi"})
            messages = messages[-20:]
        """
        self.assertNotIn("ELIZA-020", lint_code(good))

    def test_eliza_021_llm_without_max_tokens(self):
        bad = 'openai.chat.completions.create(model="gpt-4o", messages=[], timeout=10)'
        good = 'openai.chat.completions.create(model="gpt-4o", messages=[], max_tokens=512, timeout=10)'
        self.assertIn("ELIZA-021", lint_code(bad))
        self.assertNotIn("ELIZA-021", lint_code(good))

    def test_eliza_022_unprotected_tool_parse(self):
        self.assertIn("ELIZA-022", lint_code("parsed = json.loads(tool_result)"))
        self.assertNotIn("ELIZA-022", lint_code("try:\n    parsed = json.loads(tool_result)\nexcept Exception:\n    raise"))

    def test_eliza_023_secret_in_logs(self):
        self.assertIn("ELIZA-023", lint_code('logger.info(f"Prompt: {system_prompt}")'))
        self.assertIn("ELIZA-023", lint_code('logger.debug(self.api_key)'))

    def test_eliza_024_llm_in_loop_without_retry(self):
        bad = """
        for prompt in prompts:
            openai.chat.completions.create(model="gpt-4o", messages=[], max_tokens=100, timeout=10)
        """

        self.assertIn("ELIZA-024", lint_code(bad))

    def test_eliza_025_deprecated_imports(self):
        self.assertIn("ELIZA-025", lint_code("import imp"))
        self.assertIn("ELIZA-025", lint_code("from datetime import utcnow"))

    def test_eliza_026_short_and_generic_names(self):
        self.assertIn("ELIZA-026", lint_code("def fn():\n    ab = 1"))
        self.assertIn("ELIZA-026", lint_code("def fn():\n    data = 1"))
        self.assertNotIn("ELIZA-026", lint_code("def fn():\n    user_count = 1"))

    def test_eliza_027_and_028_crypto(self):
        self.assertIn("ELIZA-027", lint_code('tok = random.choice("api_key_chars")'))
        self.assertIn("ELIZA-028", lint_code("digest = hashlib.md5(password.encode()).hexdigest()"))

    def test_eliza_029_030_031_033_034_035_misc(self):
        self.assertIn("ELIZA-029", lint_code("def check(val_x):\n    assert val_x > 0"))
        self.assertIn("ELIZA-030", lint_code("start = time.time()"))
        self.assertIn("ELIZA-031", lint_code("async def fn():\n    asyncio.run(other())"))
        self.assertIn("ELIZA-033", lint_code("now = datetime.utcnow()"))
        self.assertIn("ELIZA-034", lint_code("ok = any([flag for flag in flags])"))
        self.assertIn("ELIZA-035", lint_code("if len(items) > 0:\n    pass"))

class TestElizaAutofixesAndWorkflow(unittest.TestCase):
    def test_inline_ignore_and_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            (root / ".elizaignore").write_text(
        "ELIZA-009 scripts/*.py --- CLI scripts use stdout\n",
        encoding="utf-8",
            )
            (root / ".rules").write_text(
        '{"overrides": {"ELIZA-035": {"enabled": false}}}\n',
        encoding="utf-8",
        )
            script = root / "scripts" / "run.py"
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
            ignore_file = load_elizaignore(root)
            rules_file = load_rules_file(root)
            self.assertEqual(ignore_file.warnings, [])
            self.assertEqual(rules_file.warnings, [])
            import os
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                issues = check_file(
        Path("scripts/run.py"),
        ignored_rules=set(),
        rules_severity={},
        rules_file=rules_file,
        ignore_file=ignore_file,
    )
            finally:
                os.chdir(old_cwd)
                self.assertEqual(issues, [])

    def test_baseline_non_mutating(self):
        from visitor import Issue

        issues = [
            Issue("a.py", 1, "ELIZA-009", "msg", "WARN"),
            Issue("a.py", 2, "ELIZA-009", "msg", "WARN"),
            Issue("b.py", 1, "ELIZA-011", "msg", "ERROR"),
        ]
        baseline = Baseline(version=1, files={"a.py": {"ELIZA-009": 1}})
        remaining, suppressed = filter_by_baseline(issues, baseline)
        self.assertEqual(suppressed, 1)
        self.assertEqual(len(remaining), 2)
        self.assertEqual(baseline.files["a.py"]["ELIZA-009"], 1)

if __name__ == "__main__":
    unittest.main()

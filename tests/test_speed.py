import time
import textwrap
from pathlib import Path
from cli import check_file, load_elizaignore, load_rules_file


def test_performance_benchmark_50_files(tmp_path: Path) -> None:
    sample_code = textwrap.dedent("""
        import asyncio
        import json
        from collections import deque

        class AgentWorker:
            def __init__(self, api_key: str):
                self.client = AsyncOpenAI(timeout=15)
                self.history = deque(maxlen=20)

            async def run_loop(self, items: list[str]) -> list[str]:
                results: list[str] = []
                for batch in items:
                    await asyncio.gather(self._step(batch))
                while len(results) < 5:
                    self.history.append({"role": "user", "content": "ping"})
                    try:
                        raw = '{"ok": true}'
                        parsed = json.loads(raw)
                        results.append(str(parsed))
                    except ValueError:
                        raise
                return results

            async def _step(self, payload: str) -> None:
                await asyncio.sleep(0.01)
    """).lstrip("\n")

    files: list[Path] = []
    for idx in range(50):
        file_path = tmp_path / f"module_{idx}.py"
        file_path.write_text(sample_code, encoding="utf-8")
        files.append(file_path)

    rules_file = load_rules_file(tmp_path)
    ignore_file = load_elizaignore(tmp_path)

    start = time.monotonic()
    for file_path in files:
        check_file(file_path, set(), {}, rules_file, ignore_file)
    elapsed = time.monotonic() - start

    assert elapsed < 1.0, f"Linter too slow: {elapsed:.2f}s for 50 files"

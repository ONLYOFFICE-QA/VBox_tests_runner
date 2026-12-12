import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# Guest logs carry pip progress bars and emoji that the Windows ANSI code page cannot encode.
TEXT = "✅ ━━━ проверка"


def _run(code: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, timeout=120)


def test_redirected_rich_print_after_import_is_utf8():
    """Output piped to a file, as in `inv ... > log`, must not fail on non-ANSI characters."""
    result = _run(f"import frameworks, rich; rich.print({TEXT!r}); print({TEXT!r})")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert result.stdout.decode("utf-8").count(TEXT) == 2

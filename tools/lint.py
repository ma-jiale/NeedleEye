"""Run Ruff and report non-blocking Python file and function length warnings."""

import ast
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("backend", "tests", "tools")


def warn_lengths(path: Path) -> None:
    with tokenize.open(path) as source:
        text = source.read()
    name = path.relative_to(ROOT)
    lines = len(text.splitlines())
    if lines > 300:
        print(f"{name}:1: warning: file has {lines} lines (max 300)")
    for node in ast.walk(ast.parse(text, filename=str(path))):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = node.end_lineno - node.lineno + 1
            if length > 50:
                print(f"{name}:{node.lineno}: warning: {node.name} has {length} lines (max 50)")


def main() -> int:
    result = subprocess.run([sys.executable, "-m", "ruff", "check", *SOURCES], cwd=ROOT)
    if result.returncode:
        return result.returncode
    for directory in SOURCES:
        for path in sorted((ROOT / directory).rglob("*.py")):
            warn_lengths(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Run lint and reject dependencies on removed application modules."""

import ast
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RETIRED_MODULES = {"deyan", "common", "enums"}


def main():
    result = subprocess.run([sys.executable, "-m", "ruff", "check", "."], cwd=ROOT)
    errors = []
    paths = [
        *ROOT.glob("*.py"),
        *(ROOT / "deci").rglob("*.py"),
        *(ROOT / "tools").rglob("*.py"),
        *(ROOT / "tests").rglob("*.py"),
    ]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else ([node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
            )
            for name in names:
                if name.split(".")[0] in RETIRED_MODULES:
                    errors.append(f"{path.relative_to(ROOT)}:{node.lineno}: retired dependency: {name}")
    for error in errors:
        print(error)
    print(f"Retired dependency errors: {len(errors)}")
    return int(bool(result.returncode or errors))


if __name__ == "__main__":
    raise SystemExit(main())

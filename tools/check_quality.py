"""Run the lint gate and enforce application-layer import boundaries."""
import ast
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    result = subprocess.run([sys.executable, "-m", "ruff", "check", "."], cwd=ROOT)
    errors = []
    for layer, forbidden in (("common", {"pages", "views", "sdk", "ext"}), ("sdk", {"pages", "views", "ext"})):
        for path in (ROOT / layer).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else (
                    [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else []
                )
                for name in names:
                    if name.split(".")[0] in forbidden:
                        errors.append(f"{path.relative_to(ROOT)}:{node.lineno}: forbidden {layer} dependency: {name}")
    for error in errors:
        print(error)
    print(f"Architecture boundary errors: {len(errors)}")
    return int(bool(result.returncode or errors))


if __name__ == "__main__":
    raise SystemExit(main())

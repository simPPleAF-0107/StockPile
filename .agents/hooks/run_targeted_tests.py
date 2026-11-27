"""PostToolUse targeted test runner for core domain modules.

Runs only the single mapped pytest file when editing covered engine/validation
modules; skips all unrelated edits immediately. Always outputs {} on stdout.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

MODULE_TEST_MAP = {
    "backend/app/engines/technical/": "tests/test_technical_engine.py",
    "backend/app/engines/fundamental/": "tests/test_fundamental_engine.py",
    "backend/app/portfolio/": "tests/test_risk_and_validation.py",
    "backend/app/data/validation/": "tests/test_risk_and_validation.py",
}


def find_repo_root(start: Path) -> Path | None:
    for parent in [start, *start.parents]:
        if (parent / "pyproject.toml").exists():
            return parent
    return None


def main() -> None:
    try:
        data = json.load(sys.stdin)
        args = (data.get("toolCall") or {}).get("args") or {}
        raw_path = args.get("Path")
        if raw_path:
            edited = Path(raw_path).resolve()
            root = find_repo_root(edited.parent)
            if root is not None:
                try:
                    rel = edited.relative_to(root).as_posix()
                except ValueError:
                    rel = ""

                test_rel = None
                if rel.startswith("tests/test_") and rel.endswith(".py"):
                    test_rel = rel
                else:
                    for prefix, mapped in MODULE_TEST_MAP.items():
                        if rel.startswith(prefix):
                            test_rel = mapped
                            break

                if test_rel and (root / test_rel).exists():
                    proc = subprocess.run(
                        [sys.executable, "-m", "pytest", test_rel, "-q", "--no-header"],
                        cwd=str(root),
                        capture_output=True,
                        text=True,
                        timeout=12,
                    )
                    if proc.returncode != 0:
                        sys.stderr.write(
                            f"[arthnex-targeted-tests] {test_rel} failed:\n"
                            f"{proc.stdout.strip()}\n{proc.stderr.strip()}\n"
                        )
    except Exception as exc:
        sys.stderr.write(f"[arthnex-targeted-tests] Skipped: {exc}\n")
    finally:
        sys.stdout.write("{}")
        sys.exit(0)


if __name__ == "__main__":
    main()

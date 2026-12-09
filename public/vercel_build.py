"""Run the Arugil / ASTER Public acquisition, build, and boundary check pipeline for Vercel."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

STEPS: tuple[list[str], ...] = (
    ["cities/chennai/adapters/acquire_gtfs.py"],
    ["cities/chennai/adapters/acquire_cmrl_official.py"],
    ["cities/chennai/adapters/acquire_wards.py"],
    ["public/build_public.py"],
    ["core/boundary_check.py", "dist-public"],
)


def main() -> None:
    """Execute each build step sequentially using the active Python interpreter."""
    for step in STEPS:
        cmd = [sys.executable, *step]
        print(f"+ {' '.join(cmd)}", flush=True)
        subprocess.run(cmd, cwd=ROOT, check=True)


if __name__ == "__main__":
    main()

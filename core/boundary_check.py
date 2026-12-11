"""Fail closed if a public build leaks Lab-only modules, markers, or files."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]

ALLOWED_PUBLIC_ROOT_FILES = {
    "index.html",
    ".nojekyll",
    "release-validation.json",
    ".vite/manifest.json",
    "sw.js",
}

ALLOWED_PUBLIC_PREFIXES = (
    "assets/",
    "data-public/",
)

FORBIDDEN_LAB_MARKERS = (
    "ASTER_LAB_PRIVATE",
    "VITE_GOOGLE_MAPS_API_KEY",
    "chennai_gtfs_rt_snapshots",
    "lab/duckdb",
)


def check_public_build(dist_root: Path) -> None:
    """Validate that a static public distribution contains only allowlisted content."""
    manifest_path = dist_root / ".vite" / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing Vite manifest in public build: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for key, entry in manifest.items():
        source = entry.get("src", key)
        if source.startswith("lab/"):
            raise ValueError(f"Lab module leaked into public build: {source}")

    for file_path in dist_root.rglob("*"):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(dist_root).as_posix()
        if not (
            rel in ALLOWED_PUBLIC_ROOT_FILES
            or rel.startswith(ALLOWED_PUBLIC_PREFIXES)
        ):
            raise ValueError(f"Non-public file in public distribution: {rel}")

        if file_path.suffix in {".js", ".mjs", ".html", ".json"}:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
            for marker in FORBIDDEN_LAB_MARKERS:
                if marker in content:
                    raise ValueError(f"Lab-only marker '{marker}' found in {rel}")


def check_api_routes(api_root: Path) -> None:
    """Validate that public Vercel serverless routes under api/ contain no Lab markers or imports."""
    if not api_root.is_dir():
        return
    for file_path in api_root.rglob("*"):
        if not file_path.is_file():
            continue
        if file_path.suffix not in {".js", ".mjs", ".ts", ".py", ".json"}:
            continue
        rel = file_path.relative_to(api_root.parent).as_posix()
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        for marker in (*FORBIDDEN_LAB_MARKERS, "lab/"):
            if marker in content:
                raise ValueError(f"Lab-only marker '{marker}' found in API route {rel}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist-public"
    check_public_build(target)
    check_api_routes(ROOT / "api")
    print(f"Public boundary passed for {target}")

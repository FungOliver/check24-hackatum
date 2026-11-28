"""Paths and environment. The team key lives only in .env at the repo root (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("RADAR_DATA", ROOT / "radar-data"))  # facts stores, one SQLite file per repo
WORK_DIR = Path(os.environ.get("RADAR_WORK", ROOT / "work"))  # git clones of analysed repos
CACHE_DIR = ROOT / "cache" / "radar-llm"  # LLM answers (committed so reruns are free and identical)
REPOS_DIR = ROOT / "repos"  # optional per-repo files, e.g. <name>.edges.yaml


def load_env(path: Path = ROOT / ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines); variables already set in the environment win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

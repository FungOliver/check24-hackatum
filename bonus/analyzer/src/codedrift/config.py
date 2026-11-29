"""Per-repo configuration, loaded from bonus/repos/<name>.yaml."""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import yaml
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from .parse import LanguageHook

BONUS_ROOT = Path(__file__).resolve().parents[3]
REPOS_DIR = BONUS_ROOT / "repos"
WORK_DIR = BONUS_ROOT / "work"
OUT_DIR = BONUS_ROOT / "out"
CACHE_DIR = BONUS_ROOT / "cache" / "llm"


class ModuleRule(BaseModel):
    """Regex on the repo-relative path. Group `name` is the module, optional group `sub` the first sub-package."""

    pattern: str
    side: str

    @cached_property
    def regex(self) -> re.Pattern[str]:
        return re.compile(self.pattern)


class BoundaryRule(BaseModel):
    """Which sub-packages of a module other modules may use (e.g. Artemis: api, domain, dto)."""

    public_packages: list[str] = []
    applies_to_side: str | None = None
    require_package: str | None = "api"
    exempt_modules: list[str] = []
    enforced_modules: list[str] = []


class RepoConfig(BaseModel):
    model_config = ConfigDict(ignored_types=(cached_property,))

    name: str
    url: str
    sha: str | None = None
    include: list[str]
    exclude: list[str] = []
    modules: list[ModuleRule]
    layers: list[str] = []
    layers_side: str | None = None
    boundary: BoundaryRule = BoundaryRule()
    foundation: list[str] | None = None
    foundation_threshold: float = 0.9
    tsconfigs: list[str] = ["tsconfig.json"]
    window_months: int = 12
    max_commit_files: int = 50
    min_cochange: int = 5
    min_cochange_confidence: float = 0.5
    bot_patterns: list[str] = ["[bot]", "dependabot", "renovate", "github-actions"]
    bugfix_regex: str = r"\b(fix|fixes|fixed|fixing|bug|bugs|bugfix|hotfix|regression)\b"

    @property
    def clone_dir(self) -> Path:
        return WORK_DIR / self.name

    def resolve_clone_dir(self, repo_dir: Path | None = None) -> Path:
        if repo_dir is not None:
            return repo_dir
        local = WORK_DIR / self.name
        if local.exists():
            return local
        shared = BONUS_ROOT.parent / "work" / self.name
        if shared.exists():
            return shared
        return local

    def in_scope(self, path: str) -> bool:
        p = PurePosixPath(path)
        if not any(p.full_match(g) for g in self.include):
            return False
        return not any(p.full_match(g) for g in self.exclude)

    def language_hooks(self) -> list[LanguageHook]:
        """Languages beyond Java and TypeScript, parsed and resolved by the caller (none for a YAML config)."""
        return []

    def module_of(self, path: str) -> tuple[str, str, str | None]:
        """Return (module id, side, sub-package) for a path."""
        for rule in self.modules:
            m = rule.regex.search(path)
            if m:
                name = m.group("name")
                sub = m.groupdict().get("sub")
                return f"{rule.side}/{name}", rule.side, sub
        return "other/" + path.split("/", 1)[0], "other", None


def load_config(name: str) -> RepoConfig:
    candidate = Path(name)
    path = candidate if candidate.suffix == ".yaml" and candidate.exists() else REPOS_DIR / f"{name}.yaml"
    return RepoConfig.model_validate(yaml.safe_load(path.read_text()))

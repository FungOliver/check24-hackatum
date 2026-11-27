"""Per-repo configuration, loaded from repos/<name>.yaml."""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path, PurePosixPath

import yaml
from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parents[3]
REPOS_DIR = ROOT / "repos"
WORK_DIR = ROOT / "work"
OUT_DIR = ROOT / "out"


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
    require_package: str | None = "api"  # rule applies only to modules that declare this sub-package
    exempt_modules: list[str] = []
    enforced_modules: list[str] = []  # already enforced by the repo's own architecture tests


class RepoConfig(BaseModel):
    model_config = ConfigDict(ignored_types=(cached_property,))

    name: str
    url: str
    sha: str | None = None  # pinned commit; None = current HEAD of the clone
    include: list[str]
    exclude: list[str] = []
    modules: list[ModuleRule]
    layers: list[str] = []  # sub-package names, top layer first (e.g. web, service, repository, domain)
    layers_side: str | None = None  # restrict the layer rule to one side (e.g. server)
    boundary: BoundaryRule = BoundaryRule()
    foundation: list[str] | None = None  # module ids; None = auto (in-degree ratio >= foundation_threshold)
    foundation_threshold: float = 0.9
    tsconfigs: list[str] = ["tsconfig.json"]
    window_months: int = 12
    max_commit_files: int = 50
    min_cochange: int = 5
    min_cochange_confidence: float = 0.5
    bot_patterns: list[str] = ["[bot]", "dependabot", "renovate", "github-actions"]
    bugfix_regex: str = r"\b(fix|fixes|fixed|fixing|bug|bugs|bugfix|hotfix|regression)\b"
    ai_regex: str = r"claude|copilot|cursor|devin|codex|gemini|chatgpt|openai|anthropic|aider"

    @property
    def clone_dir(self) -> Path:
        return WORK_DIR / self.name

    def in_scope(self, path: str) -> bool:
        p = PurePosixPath(path)
        if not any(p.full_match(g) for g in self.include):
            return False
        return not any(p.full_match(g) for g in self.exclude)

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
    path = REPOS_DIR / f"{name}.yaml"
    return RepoConfig.model_validate(yaml.safe_load(path.read_text()))

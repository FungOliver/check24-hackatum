"""Shared data types and path rules. Every pipeline stage and every plugin imports only this module (and the stdlib)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # repository root (where .env, cache/ and work/ live)
CACHE_DIR = ROOT / "cache" / "domains"
OUT_DIR = ROOT / "web" / "public" / "domains-data"

VENDORED = re.compile(r"(^|/)(node_modules|vendor|third_party|bower_components|\.yarn|dist|build|target|out|\.git|\.venv|venv|__pycache__|site-packages)/")
TEST = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|testing|e2e|it|integration-tests?|testsuite|test-framework|testdata|fixtures?|__fixtures__|mocks?|__mocks__|examples?|samples?|docs?)/|"
    r"(_test\.go|_test\.py|(^|/)test_[^/]+\.py|\.(test|spec|stories)\.[jt]sx?|Tests?\.(java|kt)|IT\.java|conftest\.py)$"
)
GENERATED = re.compile(r"(^|/)(generated|__generated__|gen|genproto|codegen|openapi-client)/|\.(generated|gen|min|d)\.[a-z]+$|_pb2\.py$")


API_SURFACE = re.compile(r"(^|/)(api|apis|spi|dto|dtos|contracts?|interfaces?|representations?|public)/|(^|/)index\.[jt]sx?$")


def in_scope(path: str) -> bool:
    """Production source only: no vendored, test, example or generated code."""
    return not (VENDORED.search(path) or TEST.search(path) or GENERATED.search(path))


@dataclass
class FileFacts:
    """What a language plugin read from one file. `raw` holds plugin-specific data for its own resolve step."""

    path: str
    lang: str
    loc: int
    imports: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)  # e.g. "api-surface" (language plugins), "infrastructure", "entity" (frameworks)

    def to_json(self) -> dict:
        return {"path": self.path, "lang": self.lang, "loc": self.loc, "imports": self.imports, "raw": self.raw, "tags": self.tags}

    @staticmethod
    def from_json(d: dict) -> "FileFacts":
        return FileFacts(d["path"], d["lang"], d["loc"], d["imports"], d["raw"], d["tags"])


@dataclass(frozen=True)
class Edge:
    """A static dependency from one in-scope file to another."""

    src: str
    dst: str
    kind: str = "import"  # import | public (via a package's published entry) | type (TS type-only) | ref (same-package name, no import line)
    weight: float = 1.0
    line: int = 0  # line of the import statement in src (0 = no import line)


@dataclass
class Commit:
    sha: str
    date: int
    author: str
    email: str
    subject: str
    files: list[str]


def count_loc(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith(("//", "#", "*", "/*")))

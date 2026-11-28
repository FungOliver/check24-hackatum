"""Plugin interfaces.

A LanguagePlugin turns one file into FileFacts (parse, cached per file content) and the facts of all files of its
language into import edges (resolve, once per run). A FrameworkPlugin tags files with roles that change how the
analysis treats them (e.g. "infrastructure" files are never reported as misplaced) and may add edges that imports
do not show (e.g. dependency injection by name). Plugins import only `domains.core`.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..core import Edge, FileFacts


class LanguagePlugin:
    name: str = ""
    version: int = 1
    extensions: tuple[str, ...] = ()
    aux_names: tuple[str, ...] = ()  # extra non-source files the resolver needs, e.g. package.json, tsconfig.json

    def handles(self, path: str) -> bool:
        return path.endswith(self.extensions)

    def parse(self, path: str, text: str) -> FileFacts:
        raise NotImplementedError

    def resolve(self, files: dict[str, FileFacts], aux: dict[str, str]) -> Iterable[Edge]:
        raise NotImplementedError


class FrameworkPlugin:
    name: str = ""
    version: int = 1
    languages: tuple[str, ...] = ()

    def tags(self, facts: FileFacts, text: str) -> list[str]:
        """Roles for one file; called during parsing, so the result is cached with the file's facts."""
        return []

    def edges(self, files: dict[str, FileFacts]) -> Iterable[Edge]:
        return ()

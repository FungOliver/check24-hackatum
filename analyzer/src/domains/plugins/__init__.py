"""Plugin registry: built-in plugins plus any installed package exposing the `domains.plugins` entry point group
(an entry point resolves to a LanguagePlugin or FrameworkPlugin subclass)."""

from __future__ import annotations

from importlib.metadata import entry_points

from .base import FrameworkPlugin, LanguagePlugin
from .java import JavaPlugin
from .php import PhpPlugin
from .python import PythonPlugin
from .typescript import TypeScriptPlugin
from .frameworks import AngularPlugin, DjangoPlugin, NestPlugin, ReactPlugin, SpringPlugin, SymfonyPlugin

BUILTIN = [JavaPlugin, PhpPlugin, TypeScriptPlugin, PythonPlugin,
           SpringPlugin, SymfonyPlugin, AngularPlugin, NestPlugin, ReactPlugin, DjangoPlugin]


def load(only: list[str] | None = None) -> tuple[list[LanguagePlugin], list[FrameworkPlugin]]:
    classes = list(BUILTIN)
    for ep in sorted(entry_points(group="domains.plugins"), key=lambda e: e.name):
        classes.append(ep.load())
    objs = [c() for c in classes if not only or c.name in only]
    return [p for p in objs if isinstance(p, LanguagePlugin)], [p for p in objs if isinstance(p, FrameworkPlugin)]


def signature(langs: list[LanguagePlugin], fws: list[FrameworkPlugin]) -> str:
    """Changes whenever a plugin is added, removed or bumped, so cached facts are recomputed."""
    return ",".join(f"{p.name}@{p.version}" for p in sorted([*langs, *fws], key=lambda p: p.name))

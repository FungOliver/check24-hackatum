"""Stage 2: run the language plugin for every in-scope source file and the framework plugins on top.

Results are cached in cache/domains/facts.sqlite by (blob id, plugin signature)."""

from __future__ import annotations

import json
import os
import posixpath
import sqlite3
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from .. import git, plugins
from ..core import CACHE_DIR, FileFacts, in_scope

MAX_BYTES = 1_000_000


def _worker(args):
    only, items = args
    langs, fws = plugins.load(only)
    out = []
    for blob, path, data in items:
        lp = next((p for p in langs if p.handles(path)), None)
        text = data.decode("utf-8", "replace")
        try:
            f = lp.parse(path, text)
            f.tags = sorted({*f.tags, *(t for fw in fws if f.lang in fw.languages for t in fw.tags(f, text))})
            out.append((blob, path, f.to_json()))
        except Exception as e:  # one unparsable file must not stop the run
            out.append((blob, path, {"error": f"{type(e).__name__}: {e}"[:200]}))
    return out


def load(repo, tree: dict[str, str], only: list[str] | None, log=print, tag: str = "parse") -> tuple[dict[str, FileFacts], dict[str, str], int]:
    """FileFacts of every in-scope source file of a tree (path -> blob), the auxiliary files the resolvers need, and the
    number of files skipped. Parses only blobs not in the cache."""
    langs, fws = plugins.load(only)
    sig = plugins.signature(langs, fws)
    aux_names = {n for p in langs for n in p.aux_names}
    src = {p: b for p, b in tree.items() if in_scope(p) and any(lp.handles(p) for lp in langs)}
    aux_paths = {p: b for p, b in tree.items() if posixpath.basename(p) in aux_names and "node_modules/" not in p}

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(CACHE_DIR / "facts.sqlite")
    con.execute("CREATE TABLE IF NOT EXISTS facts (blob TEXT, sig TEXT, path TEXT, data TEXT, PRIMARY KEY (blob, sig, path))")
    cached: dict[tuple[str, str], dict] = {}
    items = sorted(src.items())
    for i in range(0, len(items), 400):
        chunk = items[i : i + 400]
        q = f"SELECT blob, path, data FROM facts WHERE sig=? AND blob IN ({','.join('?' * len(chunk))})"
        for b, p, d in con.execute(q, (sig, *[b for _, b in chunk])):
            cached[(b, p)] = json.loads(d)
    todo = [(p, b) for p, b in items if (b, p) not in cached]
    if todo:
        log(f"[{tag}] {len(todo)} files to parse ({len(items) - len(todo)} cached)")
        data = git.blobs(repo, sorted({b for _, b in todo}))
        work = [(b, p, data[b]) for p, b in todo if b in data and len(data[b]) <= MAX_BYTES]
        batches = [(only, work[i : i + 40]) for i in range(0, len(work), 40)]
        with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
            for res in ex.map(_worker, batches):
                con.executemany("INSERT OR REPLACE INTO facts VALUES (?,?,?,?)", [(b, sig, p, json.dumps(d)) for b, p, d in res])
                for b, p, d in res:
                    cached[(b, p)] = d
        con.commit()
    con.close()
    facts: dict[str, FileFacts] = {}
    errors = 0
    for p, b in items:
        d = cached.get((b, p))
        if d and "error" not in d:
            facts[p] = FileFacts.from_json(d)
        else:
            errors += 1
    aux_data = git.blobs(repo, sorted(set(aux_paths.values()))) if aux_paths else {}
    aux = {p: aux_data[b].decode("utf-8", "replace") for p, b in aux_paths.items() if b in aux_data}
    return facts, aux, errors


def run(ctx) -> None:
    ctx.facts, ctx.aux, errors = load(ctx.repo, ctx.tree, ctx.plugins, ctx.log)
    ctx.plugin_stats = dict(Counter(f.lang for f in ctx.facts.values()))
    tags = Counter(t for f in ctx.facts.values() for t in f.tags)
    ctx.log(f"[parse] {len(ctx.facts)} source files {ctx.plugin_stats}, tags {dict(tags)}, {errors} skipped")

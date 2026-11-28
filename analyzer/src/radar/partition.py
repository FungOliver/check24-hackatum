"""Partitioning: split a view's scope into units (plan, "Partitioning: finding services and parts").

Step 1  deterministic candidates from build manifests and deployment files (no LLM)
Step 2  optional LLM grouping and naming (folder tree + counts + import summary only), majority of 3 runs
Step 3  validation: every in-scope file in exactly one unit, directory-prefix globs, unit-count bounds
Then    human overrides are applied, units are matched to the previous split by LOC-weighted file overlap
        (same / split / merge / new / retired) so unit ids stay stable, and the result is stored as a new version.

A unit is a named set of path globs, so any split can be applied to any historical snapshot (re-projection).
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from .db import audit, dumps, now
from .extract import FAMILY
from .resolve import Edge, SnapFile

SCOPE_ROLES = ("code", "manifest", "deploy", "contract")
PARTITIONER_VERSION = 4  # part of the structural hash: bump when the splitting logic changes
# human edits that change the graph or the depth, not the split itself: they never trigger a re-split
NON_STRUCTURAL = {"edge", "stop", "deeper"}


@dataclass
class Unit:
    uid: str
    name: str
    globs: list[str]
    kind: str = "service"
    purpose: str = ""
    layer: int | None = None
    deeper: bool | None = None  # LLM judgement: is a further split of this unit meaningful? (None = not judged)
    deeper_reason: str = ""


@dataclass
class Split:
    units: list[Unit]
    style: str = ""
    source: str = "deterministic"
    confidence: float = 1.0
    validation: dict = field(default_factory=dict)
    label: str = ""  # what the units of this level are ("Services", "Feature modules", "Layers", ...)


@dataclass
class Partition:
    id: int
    view: str
    scope: str
    version: int
    source: str
    input_hash: str
    units: list[Unit]
    style: str
    confidence: float
    validation: dict
    active: bool
    label: str = ""

    def assign(self, paths) -> dict[str, str]:
        return assign(self.units, paths)

    def unit(self, uid: str) -> Unit | None:
        return next((u for u in self.units if u.uid == uid), None)


# ---------------------------------------------------------------------------------------------- globs

@lru_cache(maxsize=4096)
def glob_re(g: str) -> re.Pattern:
    out = ""
    i = 0
    while i < len(g):
        if g.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif g.startswith("**", i):
            out += ".*"
            i += 2
        elif g[i] == "*":
            out += "[^/]*"
            i += 1
        elif g[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(g[i])
            i += 1
    return re.compile(out + "$")


def literal_prefix(g: str) -> str:
    m = re.search(r"[*?\[]", g)
    return g[: m.start()] if m else g


def assign(units: list[Unit], paths) -> dict[str, str]:
    """path -> uid; the most specific glob (longest literal prefix) wins; unmatched -> 'unassigned'."""
    pats = sorted(((len(literal_prefix(g)), u.uid, glob_re(g)) for u in units for g in u.globs), key=lambda x: (-x[0], x[1]))
    out = {}
    for p in paths:
        out[p] = next((uid for _, uid, rx in pats if rx.match(p)), "unassigned")
    return out


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "unit"


# ---------------------------------------------------------------------------------------------- step 1: candidates

WEB_DEPS = re.compile(r"^(react|react-dom|@angular/core|vue|svelte|next|nuxt|@remix-run/react|solid-js|preact)$")
GENERIC_DIRS = {"src", "source", "tests", "test", "server", "client", "main", "cmd", "impl"}
CONTAINERS = {"src", "packages", "apps", "services", "libs", "plugins", "modules", "components", "projects", "cmd",
              "internal", "pkg", "lib", "microservices", "backend", "frontends", "tools"}


def scope_files(files: dict[str, SnapFile], root: str = "", paths: set[str] | None = None) -> dict[str, SnapFile]:
    out = {}
    for p, f in files.items():
        if f.role not in SCOPE_ROLES:
            continue
        if paths is not None and p not in paths:
            continue
        if root and not p.startswith(root + "/"):
            continue
        out[p] = f
    return out


def weight(f: SnapFile) -> float:
    return float(f.ncloc) if f.role in ("code", "contract") else 0.0


def candidates(files: dict[str, SnapFile]) -> dict[str, dict]:
    cand: dict[str, dict] = defaultdict(lambda: {"manifests": [], "deploy": [], "workspace": False, "web": False})
    for p, f in files.items():
        if f.role not in ("manifest", "deploy"):
            continue
        d = posixpath.dirname(p)
        c = cand[d]
        if f.role == "manifest":
            m = f.facts.get("manifest", {})
            c["manifests"].append(posixpath.basename(p))
            if m.get("workspaces") or m.get("modules") or m.get("includes"):
                c["workspace"] = True
            if any(WEB_DEPS.match(x) for x in m.get("deps", [])):
                c["web"] = True
        else:
            c["deploy"].append(posixpath.basename(p))
    return {k: v for k, v in sorted(cand.items())}


def _code_loc_under(files: dict[str, SnapFile], d: str) -> float:
    pre = d + "/" if d else ""
    return sum(weight(f) for p, f in files.items() if p.startswith(pre) and f.role == "code")


def deterministic_services(files: dict[str, SnapFile]) -> Split:
    cands = candidates(files)
    # a build file in a generic folder (svc/src/x.csproj, svc/tests/x.csproj, app/server/package.json) marks
    # its parent as the service root
    lifted: dict[str, dict] = {}
    for d, c in cands.items():
        while d and posixpath.basename(d).lower() in GENERIC_DIRS:
            parent = posixpath.dirname(d)
            if not parent or posixpath.basename(parent).lower() in CONTAINERS:
                break  # packages/app, src/server: a real package inside a container folder, not a sub-folder
            d = parent
        if d in lifted:
            for k in ("manifests", "deploy"):
                lifted[d][k] = sorted(set(lifted[d][k] + c[k]))
            lifted[d]["workspace"] |= c["workspace"]
            lifted[d]["web"] |= c["web"]
        else:
            lifted[d] = {k: (list(v) if isinstance(v, list) else v) for k, v in c.items()}
    cands = lifted
    kept: list[str] = []
    for d in sorted(cands, key=lambda x: (x.count("/") if x else -1, x)):
        if d == "":
            continue
        anc = next((k for k in kept if d.startswith(k + "/")), None)
        if anc is not None and not cands[anc]["workspace"]:
            continue  # nested build file inside a service (e.g. src/x/src/x.csproj) belongs to that service
        if _code_loc_under(files, d) == 0:
            continue  # infrastructure only (helm chart, deploy folder): no code to score
        kept.append(d)
    units = []
    names = Counter(posixpath.basename(d) for d in kept)
    for d in sorted(kept):
        base = posixpath.basename(d)
        name = base if names[base] == 1 else d.replace("/", "-")
        c = cands[d]
        kind = "frontend" if c["web"] else ("service" if c["deploy"] else "library")
        units.append(Unit(slug(name), name, [f"{d}/**"], kind, f"{', '.join(sorted(set(c['manifests'] + c['deploy'])))} at {d}"))
    # leftovers: group by top-level folder (two levels below a generic container such as src/ or packages/)
    covered = assign(units, files)
    groups: dict[str, float] = defaultdict(float)
    for p, uid in covered.items():
        f = files[p]
        if uid != "unassigned" or f.role not in ("code", "contract"):
            continue
        parts = p.split("/")
        if len(parts) == 1:
            continue  # repo-root files stay unassigned
        key = parts[0] if parts[0] not in CONTAINERS or len(parts) < 3 else "/".join(parts[:2])
        groups[key] += weight(f)
    taken = {u.uid for u in units}
    for g in sorted(groups):
        name = g.replace("/", "-")
        uid = slug(name)
        if uid in taken:
            uid = slug("shared-" + name)
        taken.add(uid)
        units.append(Unit(uid, name, [f"{g}/**"], "library", f"shared folder {g}/ (no build manifest of its own)"))
    units = split_oversized(units, files)
    a = assign(units, files)
    with_source = {a[p] for p, f in files.items() if f.role == "code" and f.kind == "source" and a.get(p) != "unassigned"}
    if len(with_source) < 2:  # a single library or app: split it by its folder structure, whatever its size
        units = split_oversized(units, files, share=0.34, min_lines=0)
    return Split(units, style="services (build manifests + deployment files; oversized folders split by structure)", source="deterministic",
                 label="Services and libraries")


def _children(files: dict[str, SnapFile], d: str) -> tuple[str, list[str], bool]:
    """Collapse single-child chains below d; return (base, child dirs with code, has direct code files)."""
    base = d
    while True:
        pre = base + "/" if base else ""
        subs = sorted({p[len(pre):].split("/")[0] for p, f in files.items() if p.startswith(pre) and "/" in p[len(pre):] and f.role in ("code", "contract")})
        direct = any(p.startswith(pre) and "/" not in p[len(pre):] and f.role == "code" for p, f in files.items())
        if len(subs) == 1 and not direct:
            base = pre + subs[0]
            continue
        return base, [pre + x for x in subs], direct


def split_oversized(units: list[Unit], files: dict[str, SnapFile], share: float = 0.2, max_units: int = 150,
                    min_lines: int = 20_000) -> list[Unit]:
    """A modular monolith or a big app has no inner build files: split any unit above `share` of all lines along its
    folder structure (single-child chains such as src/main/java/com/acme are skipped), repeatedly."""
    total = sum(weight(f) for f in files.values() if f.role == "code") or 1.0
    units = list(units)
    for _ in range(8):
        a = assign(units, files)
        loc: Counter = Counter()
        for p, uid in a.items():
            if files[p].role == "code":
                loc[uid] += weight(files[p])
        big = [u for u in units if loc[u.uid] / total > share and loc[u.uid] >= min_lines and len(u.globs) == 1 and u.globs[0].endswith("/**")]
        if not big or len(units) >= max_units:
            break
        changed = False
        for u in big:
            root = u.globs[0][:-3]
            base, kids, direct = _children(files, root)
            kids = [k for k in kids if _code_loc_under(files, k) > 0]
            if len(kids) + int(direct) < 2:
                continue
            units.remove(u)
            for k in kids:
                units.append(Unit("", posixpath.basename(k), [f"{k}/**"], u.kind, f"part of {u.name}: {k}/"))
            if direct:
                units.append(Unit("", f"{posixpath.basename(base) or u.name} (top level)", [f"{base}/*"], u.kind, f"files directly in {base}/"))
            changed = True
        if not changed:
            break
    # unique, readable names: disambiguate equal folder names by language family, then by parent folder
    fam = {}
    for u in units:
        c: Counter = Counter()
        pre = literal_prefix(u.globs[0]).rstrip("/") + "/" if u.globs else ""
        for p, f in files.items():
            if f.role == "code" and p.startswith(pre):
                c[FAMILY.get(f.lang, f.lang)] += f.ncloc
        fam[id(u)] = c.most_common(1)[0][0] if c else ""
        if fam[id(u)] == "ts/js" and u.kind in ("library", "service") and re.search(r"(^|/)(webapp|web|frontend|client|ui|public|app)(/|$)", pre):
            u.kind = "frontend"
    counts = Counter(u.name for u in units)
    for u in units:
        if counts[u.name] > 1:
            u.name = f"{u.name} ({fam[id(u)] or 'other'})"
    counts = Counter(u.name for u in units)
    for u in units:
        if counts[u.name] > 1:
            parent = posixpath.basename(posixpath.dirname(literal_prefix(u.globs[0]).rstrip("/")))
            u.name = f"{u.name} [{parent}]"
    taken: set[str] = set()
    for u in sorted(units, key=lambda x: x.globs[0]):
        if not u.uid:
            uid = slug(u.name)
            while uid in taken:
                uid += "-x"
            u.uid = uid
        taken.add(u.uid)
    return sorted(units, key=lambda x: x.uid)


LAYER_WORDS = [
    (0, r"api|web|rest|http|grpc|controllers?|handlers?|routes?|endpoints?|resources?|ui|views?|pages?|components?|cli|cmd|server|templates|static"),
    (1, r"services?|application|app|usecases?|use-?cases|core|logic|features?|commands?|jobs?|workers?"),
    (2, r"repositor(y|ies)|persistence|dao|store|stores|storage|db|database|data|infra|infrastructure|adapters?|clients?|integrations?|cartstore|money|util|utils|helpers?|common|shared|lib"),
    (3, r"domain|models?|entit(y|ies)|dto|types?|schemas?|genproto|proto|protos"),
]


def layer_of(name: str) -> int | None:
    n = name.lower().split("/")[-1]
    for layer, words in LAYER_WORDS:
        if re.fullmatch(words, n):
            return layer
    return None


def common_root(globs: list[str]) -> str:
    prefixes = [literal_prefix(g).rstrip("/") for g in globs]
    if not prefixes:
        return ""
    root = posixpath.commonpath(prefixes) if all(prefixes) else ""
    return root


def deterministic_parts(files: dict[str, SnapFile], root: str, bounds: tuple[int, int] = (3, 12)) -> Split:
    """Split one service into parts by directory, skipping single-child chains (src/main/java/com/acme/...)."""
    lo, hi = bounds
    full = files
    src_dirs = [posixpath.dirname(p) for p, f in files.items() if f.role == "code" and f.kind == "source"]
    if src_dirs:  # split along the production code (e.g. src/main/java/.../module), not main-vs-test
        sroot = posixpath.commonpath(src_dirs) if len(src_dirs) > 1 else src_dirs[0]
        if sroot and (not root or sroot.startswith(root)) and sroot != root:
            root = sroot
            files = {p: f for p, f in files.items() if p.startswith(root + "/")}
    rel = {p[len(root) + 1:] if root else p: f for p, f in files.items()}
    base = ""
    while True:  # collapse chains: a directory with no files and exactly one subdirectory
        pre = base + "/" if base else ""
        under = [r[len(pre):] for r in rel if r.startswith(pre)]
        direct_files = [u for u in under if "/" not in u and rel[pre + u].role == "code"]
        subdirs = sorted({u.split("/")[0] for u in under if "/" in u})
        if not direct_files and len(subdirs) == 1:
            base = pre + subdirs[0]
            continue
        break
    groups = [base]  # list of directories (relative) to expand
    def children(d):
        pre = d + "/" if d else ""
        under = [r[len(pre):] for r in rel if r.startswith(pre)]
        subs = sorted({u.split("/")[0] for u in under if "/" in u})
        has_files = any("/" not in u and rel[pre + u].role in ("code", "contract") for u in under)
        return [pre + s for s in subs], has_files

    def loc(d, direct=False):
        pre = d + "/" if d else ""
        return sum(weight(f) for r, f in rel.items() if r.startswith(pre) and (not direct or "/" not in r[len(pre):]))

    def expand(d):  # children of d, skipping single-child chains (de/tum/cit/aet/artemis)
        while True:
            subs, has_files = children(d)
            subs = [x for x in subs if loc(x) > 0]
            if len(subs) == 1 and not has_files:
                d = subs[0]
                continue
            return d, subs, has_files

    total = loc(base) or 1.0
    base2, subs, has_files = expand(base)
    parts: list[tuple[str, bool]] = [(s_, False) for s_ in subs] + ([(base2, True)] if has_files else [])
    for _ in range(12):  # expand the biggest part while there are too few parts or one part dominates
        big = max((p for p in parts if not p[1]), key=lambda p: loc(p[0]), default=None)
        if big is None or (len(parts) >= lo and loc(big[0]) / total < 0.5):
            break
        d2, subs, has_files = expand(big[0])
        new = [(s_, False) for s_ in subs] + ([(d2, True)] if has_files else [])
        if len(new) <= 1 or len(parts) - 1 + len(new) > 80:
            break
        parts.remove(big)
        parts += new
    parts.sort(key=lambda p: -(loc(p[0], p[1])))
    keep, rest = parts[: hi - 1] if len(parts) > hi else parts, parts[hi - 1:] if len(parts) > hi else []
    units = []
    absd = lambda d: (root + "/" + d if d else root) if root else d  # noqa: E731
    for d, direct in sorted(keep):
        if direct:
            name = (posixpath.basename(d) or posixpath.basename(root) or "root") + " (top level)"
            glob = f"{absd(d)}/*" if absd(d) else "*"
        else:
            short = posixpath.basename(d)
            name = short if sum(posixpath.basename(x) == short for x, _ in keep) == 1 else (d[len(base) + 1:] if base and d.startswith(base + "/") else d)
            glob = f"{absd(d)}/**"
        units.append(Unit(slug(name), name, [glob], "component", "", None if direct else layer_of(d)))
    if rest:
        units.append(Unit("other", "other", [f"{absd(d)}/*" if direct else f"{absd(d)}/**" for d, direct in rest],
                          "component", "smaller folders, merged to stay within the unit-count bound"))
    # files outside the production-code root (tests, scripts): one more unit; part globs are more specific
    leftover = [p for p, uid in assign(units, full).items() if uid == "unassigned" and full[p].role in ("code", "contract")]
    if leftover:
        lroot = posixpath.commonpath([posixpath.dirname(p) for p in leftover]) if len(leftover) > 1 else posixpath.dirname(leftover[0])
        tests = all(full[p].kind == "test" for p in leftover)
        units.append(Unit("tests" if tests else "other-files", "tests" if tests else "other files",
                          [f"{lroot}/**" if lroot else "**"], "tests" if tests else "component",
                          "test code of this unit (scored separately)" if tests else "files outside the main source folder"))
    style = "layers" if sum(u.layer is not None for u in units) >= max(2, len(units) // 2) else "folders"
    return Split(units, style=style + " (directory structure)", source="deterministic", label="Layers" if style == "layers" else "Folders")


# ---------------------------------------------------------------------------------------------- step 2: LLM

class LlmUnit(BaseModel):
    name: str = Field(description="short unit name, kebab-case; keep previous names when the unit is unchanged")
    purpose: str = Field(description="one line: what this unit does")
    kind: Literal["service", "frontend", "library", "tooling", "component"]
    layer: int | None = Field(None, description="Service view only: 0 = entry/API, 1 = application, 2 = infrastructure/persistence, 3 = domain/model; null if not layered")
    globs: list[str] = Field(description="path globs relative to the repo root, preferably 'dir/**'")
    deeper: bool = Field(description="true if splitting this unit further would give meaningful parts (it is large and has internal structure worth judging separately); false if it is small, cohesive or a leaf")
    deeper_reason: str = Field(description="one short reason for the deeper decision")


class LlmSplit(BaseModel):
    level_label: str = Field(description="short plural noun phrase naming what the units of this level are, e.g. 'Services', 'Feature modules', 'Layers', 'Components'")
    style: str = Field(description="which split style was chosen (services, layers, feature modules, ports/adapters) and why, one sentence")
    units: list[LlmUnit]
    shared_folders: list[str] = Field(default_factory=list)


SYSTEM_CTO = """You split a monorepo into its deployable services, frontends and shared libraries.
You get the folder tree (file counts, lines of code, languages), deterministic service candidates found from build
manifests and deployment files, a summary of the import graph between folders, the previous split and human edits.
Rules:
- Every in-scope file must belong to exactly one unit. Use directory globs of the form 'path/to/dir/**'.
- Prefer the candidates; group or rename them only for a clear reason. Shared code folders become 'library' units.
- Test folders belong to the service or library they test; never make a unit of tests alone.
- Only folders with code become units; deployment-only folders (helm charts, k8s manifests, docs) are not units.
- A large modular monolith without inner build files should be split into its feature modules (server and client
  side of a feature may be separate units).
- Keep the names and boundaries of the previous split unless the structure changed.
- Human edits are binding: never undo them.
- Return between {lo} and {hi} units.
- Name the level (level_label) and, for each unit, decide whether a further split is meaningful (deeper)."""

SYSTEM_SERVICE = """You split ONE unit of a monorepo (a service, a module, or a part of one; see "scope") into its meaningful internal parts.
Choose the most meaningful style for this codebase: layers (API, application, domain, persistence), feature
modules, or hexagonal ports/adapters, and say which style you chose.
Rules:
- Every in-scope file must belong to exactly one unit. Use directory globs 'path/to/dir/**' (or 'dir/*' for the
  files directly inside a folder). Globs are relative to the repository root.
- Set 'layer' when the split is layered (0 = entry/API, 1 = application, 2 = infrastructure/persistence, 3 = domain).
- Keep the names and boundaries of the previous split unless the structure changed. Human edits are binding.
- Return between {lo} and {hi} units.
- Name the level (level_label, e.g. "Feature modules", "Layers", "Components") and, for each unit, decide whether a
  further split is meaningful (deeper): yes for large parts with their own internal structure, no for small or
  cohesive ones."""


def structure_summary(files: dict[str, SnapFile], root: str, edges: list[Edge], max_dirs: int = 300) -> dict:
    """Folder tree with file counts, lines and languages. Folders are included by size at any depth (so deep Java
    package paths are visible), single-child chains are skipped, and the list is bounded for the prompt."""
    pre = root + "/" if root else ""
    tree: dict[str, dict] = defaultdict(lambda: {"files": 0, "loc": 0, "langs": Counter(), "kids": set()})
    total = 0
    for p, f in files.items():
        rel = p[len(pre):]
        parts = rel.split("/")[:-1]
        w = int(weight(f))
        total += w
        for k in range(0, len(parts) + 1):
            d = "/".join(parts[:k]) or "."
            t = tree[d]
            t["files"] += 1
            t["loc"] += w
            if f.role == "code":
                t["langs"][f.lang] += f.ncloc
            if k < len(parts):
                t["kids"].add(parts[k])
    keep = []
    for d, t in tree.items():
        # a folder whose only content is one sub-folder adds nothing (src/main/java/com/...)
        only_child = (d + "/" if d != "." else "") + next(iter(t["kids"])) if len(t["kids"]) == 1 else None
        chain = only_child is not None and tree[only_child]["files"] == t["files"]
        if chain or (t["loc"] < 0.002 * total and d != "."):
            continue
        keep.append({"dir": d, "files": t["files"], "loc": t["loc"], "langs": [l for l, _ in t["langs"].most_common(3)]})
    keep = sorted(keep, key=lambda x: (-x["loc"], x["dir"]))[:max_dirs]
    keep.sort(key=lambda x: x["dir"])
    tops = {x["dir"] for x in keep}

    def top(p):
        parts = p[len(pre):].split("/")[:-1]
        for k in range(len(parts), 0, -1):  # deepest kept folder
            d = "/".join(parts[:k])
            if d in tops:
                return d
        return "."

    agg: Counter = Counter()
    for e in edges:
        if e.src in files and e.dst in files:
            a, b = top(e.src), top(e.dst)
            if a != b:
                agg[(a, b, e.type)] += e.weight
    deps = [{"from": a, "to": b, "type": t, "weight": round(w, 1)} for (a, b, t), w in agg.most_common(150)]
    deps.sort(key=lambda x: (x["from"], x["to"], x["type"]))
    return {"root": root or ".", "total_loc": total, "folders": keep, "dependencies": deps}


def llm_split(llm, top: bool, files: dict[str, SnapFile], root: str, edges: list[Edge], bounds, previous: Partition | None,
              overrides: list[dict], cands: dict | None = None, note: str = "", context: dict | None = None) -> Split | None:
    if llm is None:  # without an API client, cached answers are still served by llm.ask()
        return None
    lo, hi = bounds
    system = (SYSTEM_CTO if top else SYSTEM_SERVICE).format(lo=lo, hi=hi) + (f"\n{note}" if note else "")
    payload = structure_summary(files, root, edges)
    if context:
        payload["scope"] = context
    if cands is not None:
        payload["candidates"] = [{"dir": d, **{k: v for k, v in c.items() if v}} for d, c in sorted(cands.items()) if d]
    if previous is not None:
        payload["previous_split"] = [{"name": u.name, "globs": u.globs, "kind": u.kind} for u in previous.units]
    edits = [o for o in overrides if o["kind"] not in NON_STRUCTURAL]
    if edits:
        payload["human_edits"] = edits
    user = json.dumps(payload, sort_keys=True, indent=0)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(3) as ex:  # three independent runs for the majority vote
        runs = list(ex.map(lambda r: llm.ask(system, user, LlmSplit, run=r), range(3)))
    if any(r is None for r in runs):
        return None
    paths = sorted(files)
    weights = {p: weight(files[p]) or 1.0 for p in paths}
    splits = [Split([Unit(slug(u.name), u.name, u.globs, u.kind, u.purpose, u.layer, u.deeper, u.deeper_reason) for u in r.units],
                    r.style, "llm", label=r.level_label.strip()) for r in runs]
    assigns = [assign(s.units, paths) for s in splits]
    agree = [[agreement(assigns[i], assigns[j], weights) if i != j else 1.0 for j in range(3)] for i in range(3)]
    best = max(range(3), key=lambda i: (sum(agree[i]), -i))
    s = splits[best]
    s.confidence = round((sum(agree[best]) - 1) / 2, 3)
    loc = Counter()
    for p, uid in assigns[best].items():
        loc[uid] += weight(files[p]) if files[p].role in ("code", "contract") else 0
    s.units = [u for u in s.units if loc[u.uid] > 0]  # a unit without code (e.g. a helm chart) is not scored
    # the depth decision is a majority of the three runs too: match each unit to the most-overlapping unit of every run
    for u in s.units:
        votes = []
        for k in range(3):
            ov: Counter = Counter()
            for p, uid in assigns[best].items():
                if uid == u.uid:
                    ov[assigns[k][p]] += weights[p]
            match = next((x for x in splits[k].units if ov and x.uid == ov.most_common(1)[0][0]), None)
            if match is not None and match.deeper is not None:
                votes.append(match.deeper)
        if votes:
            u.deeper = sum(votes) * 2 > len(votes)
    return s


def agreement(a: dict[str, str], b: dict[str, str], w: dict[str, float]) -> float:
    """LOC-weighted share of files whose unit in `a` maps to their unit in `b` under the best one-way matching."""
    ov: dict[str, Counter] = defaultdict(Counter)
    for p, ua in a.items():
        ov[ua][b.get(p, "unassigned")] += w.get(p, 1.0)
    total = sum(w.get(p, 1.0) for p in a) or 1.0
    return sum(c.most_common(1)[0][1] for c in ov.values()) / total


# ---------------------------------------------------------------------------------------------- step 3: validation

def validate(split: Split, files: dict[str, SnapFile], bounds: tuple[int, int]) -> dict:
    paths = sorted(files)
    a = assign(split.units, paths)
    total = sum(weight(files[p]) for p in paths) or 1.0
    unassigned = [p for p in paths if a[p] == "unassigned" and files[p].role in ("code", "contract")]
    loc_by_unit = Counter()
    for p, uid in a.items():
        loc_by_unit[uid] += weight(files[p])
    # files matched by globs of more than one unit at the same specificity
    ambiguous = 0
    for p in paths:
        hits = [(len(literal_prefix(g)), u.uid) for u in split.units for g in u.globs if glob_re(g).match(p)]
        if hits:
            m = max(h[0] for h in hits)
            if len({uid for l, uid in hits if l == m}) > 1:
                ambiguous += 1
    non_prefix = sorted(g for u in split.units for g in u.globs if not re.fullmatch(r"[^*?\[]*(/\*\*|/\*)?", g))
    empty = sorted(u.uid for u in split.units if loc_by_unit[u.uid] == 0)
    n = len(split.units)
    return {
        "units": n,
        "within_bounds": bounds[0] <= n <= bounds[1],
        "bounds": list(bounds),
        "unassigned_files": len(unassigned),
        "unassigned_share": round(loc_by_unit["unassigned"] / total, 4),
        "unassigned_sample": unassigned[:10],
        "ambiguous_files": ambiguous,
        "non_prefix_globs": non_prefix[:20],
        "empty_units": empty,
    }


# ---------------------------------------------------------------------------------------------- overrides

def apply_overrides(split: Split, overrides: list[dict]) -> Split:
    """Human edits on top of any split. Kinds: rename, move, add_unit, merge, set_kind, set_layer, set_purpose."""
    units = {u.uid: Unit(**asdict(u)) for u in split.units}
    for o in overrides:
        k, p = o["kind"], o["payload"]
        if k == "rename" and p.get("uid") in units:
            units[p["uid"]].name = p["name"]
        elif k == "set_kind" and p.get("uid") in units:
            units[p["uid"]].kind = p["kind"]
        elif k == "set_layer" and p.get("uid") in units:
            units[p["uid"]].layer = p.get("layer")
        elif k == "set_purpose" and p.get("uid") in units:
            units[p["uid"]].purpose = p["purpose"]
        elif k == "move":  # move a folder (glob) into a unit; the more specific glob wins in assign()
            target = p.get("to")
            if target not in units and p.get("name"):
                units[target] = Unit(target, p["name"], [], p.get("unit_kind", "component"))
            if target in units:
                for u in units.values():
                    u.globs = [g for g in u.globs if g != p["glob"]]
                units[target].globs.append(p["glob"])
        elif k == "add_unit":
            uid = p.get("uid") or slug(p["name"])
            units[uid] = Unit(uid, p["name"], list(p["globs"]), p.get("unit_kind", "component"), p.get("purpose", ""))
        elif k == "merge":
            into = p["into"]
            for uid in p["uids"]:
                if uid in units and uid != into and into in units:
                    units[into].globs += units.pop(uid).globs
    split.units = sorted(units.values(), key=lambda u: u.uid)
    return split


# ---------------------------------------------------------------------------------------------- lineage

def lineage(old: dict[str, str], new: dict[str, str], w: dict[str, float], same_threshold: float = 0.7) -> tuple[list[dict], dict[str, str]]:
    """Match units of two splits by LOC-weighted file overlap. Returns (relations, new_uid -> old_uid for 'same')."""
    paths = set(old) & set(new)
    ov: Counter = Counter()
    so: Counter = Counter()
    sn: Counter = Counter()
    for p in paths:
        x = w.get(p, 0.0) or 0.0
        if x <= 0:
            continue
        ov[(old[p], new[p])] += x
        so[old[p]] += x
        sn[new[p]] += x
    rel = []
    same: dict[str, str] = {}
    sig = lambda o, n: ov[(o, n)] / so[o] >= 0.2 or ov[(o, n)] / sn[n] >= 0.2  # noqa: E731
    outs: dict[str, list[str]] = defaultdict(list)
    ins: dict[str, list[str]] = defaultdict(list)
    for (o, n), x in ov.items():
        if sig(o, n):
            outs[o].append(n)
            ins[n].append(o)
    for (o, n), x in sorted(ov.items()):
        if not sig(o, n):
            continue
        share_o, share_n = x / so[o], x / sn[n]
        if share_o > same_threshold and share_n > same_threshold:
            r = "same"
            same[n] = o
        elif len(outs[o]) > 1:
            r = "split"
        elif len(ins[n]) > 1:
            r = "merge"
        else:
            r = "partial"
        rel.append({"old": o, "new": n, "overlap": round(min(share_o, share_n), 3), "relation": r})
    for o in sorted(so):
        if not outs[o]:
            rel.append({"old": o, "new": None, "overlap": 0.0, "relation": "retired"})
    for n in sorted(sn):
        if not ins[n]:
            rel.append({"old": None, "new": n, "overlap": 0.0, "relation": "new"})
    return rel, same


# ---------------------------------------------------------------------------------------------- storage

def structure_dirs(files: dict[str, SnapFile]) -> list[str]:
    """Folders that define the structure of a scope: build/deploy roots and top-two-level folders with code."""
    dirs = {d for d in candidates(files) if d}
    dirs |= {"/".join(p.split("/")[:2]) for p, f in files.items() if f.role == "code" and p.count("/") >= 2}
    return sorted(dirs)


def fits(units: list[Unit], files: dict[str, SnapFile], top: bool, previous_structure: list[str] | None) -> bool:
    """Does an existing (LLM) split still describe these files? Then a structural trigger needs no new LLM call:
    at most 5% of lines unassigned and, at the repository level, no sizeable new build/deploy root or top folder.
    Units without files are fine (they did not exist yet, or were removed)."""
    if validate(Split(units), files, (0, 10**6))["unassigned_share"] > 0.05:
        return False
    if top and previous_structure is not None:
        total = sum(weight(f) for f in files.values() if f.role == "code") or 1.0
        for d in set(structure_dirs(files)) - set(previous_structure):
            if _code_loc_under(files, d) >= 0.02 * total:
                return False
    return True


def same_split(split: Split, part: Partition) -> bool:
    key = lambda units: sorted((tuple(sorted(u.globs)), u.name, u.kind, u.layer, u.deeper) for u in units)  # noqa: E731
    return key(split.units) == key(part.units) and split.source == part.source and split.label == part.label


def structural_hash(files: dict[str, SnapFile], root: str, overrides: list[dict]) -> str:
    """Changes only on a structural trigger: a build manifest or deployment file added/removed, a new folder at
    the top two levels of the scope, or a human edit. New files in existing folders never change it."""
    pre = root + "/" if root else ""
    manifests = sorted(p for p, f in files.items() if f.role in ("manifest", "deploy"))
    tops = sorted({"/".join(p[len(pre):].split("/")[:2]) for p, f in files.items() if f.role == "code" and p.count("/") - pre.count("/") >= 2})
    raw = json.dumps([PARTITIONER_VERSION, root, manifests, tops, [o["id"] for o in overrides if o["kind"] not in NON_STRUCTURAL]])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def load_partition(con: sqlite3.Connection, pid: int) -> Partition:
    r = con.execute("SELECT * FROM partition WHERE id=?", (pid,)).fetchone()
    units = [Unit(u["uid"], u["name"], json.loads(u["globs"]), u["kind"], u["purpose"] or "", u["layer"],
                  None if u["deeper"] is None else bool(u["deeper"]), u["deeper_reason"] or "")
             for u in con.execute("SELECT * FROM unit WHERE partition=? ORDER BY uid", (pid,))]
    return Partition(r["id"], r["view"], r["scope"], r["version"], r["source"], r["input_hash"], units, r["style"] or "",
                     r["confidence"] or 0.0, json.loads(r["validation"] or "{}"), bool(r["active"]), r["label"] or "")


def active_partition(con: sqlite3.Connection, view: str, scope: str) -> Partition | None:
    r = con.execute("SELECT id FROM partition WHERE view=? AND scope=? AND active=1 ORDER BY version DESC LIMIT 1", (view, scope)).fetchone()
    return load_partition(con, r[0]) if r else None


def partition_by_hash(con: sqlite3.Connection, view: str, scope: str, h: str) -> Partition | None:
    r = con.execute("SELECT id FROM partition WHERE view=? AND scope=? AND input_hash=? ORDER BY active DESC, version DESC LIMIT 1", (view, scope, h)).fetchone()
    return load_partition(con, r[0]) if r else None


def active_overrides(con: sqlite3.Connection, view: str, scope: str) -> list[dict]:
    return [{"id": r["id"], "kind": r["kind"], "payload": json.loads(r["payload"]), "author": r["author"], "reason": r["reason"]}
            for r in con.execute("SELECT * FROM override WHERE view=? AND scope=? AND reverted IS NULL ORDER BY id", (view, scope))]


def save_partition(con: sqlite3.Connection, view: str, scope: str, split: Split, input_hash: str, snapshot: int | None,
                   previous: Partition | None, files: dict[str, SnapFile], make_active: bool, author: str | None = None,
                   reason: str | None = None, historic: bool = False) -> Partition:
    # stable ids: units that match a previous unit (>70% overlap both ways) keep its uid, so chart lines continue
    rows = []
    if previous is not None:
        paths = sorted(files)
        w = {p: weight(files[p]) for p in paths}
        prev_a = previous.assign(paths)
        _, same = lineage(prev_a, assign(split.units, paths), w)  # same: this uid -> previous uid
        rename: dict[str, str] = {}
        used = {u.uid for u in split.units} | {"unassigned"}
        for u in split.units:
            o = same.get(u.uid)
            if o and o != u.uid and o not in used and u.uid != "unassigned":
                rename[u.uid] = o
                used.add(o)
        for u in split.units:
            u.uid = rename.get(u.uid, u.uid)
        this_a = assign(split.units, paths)
        if historic:  # older split -> newer split, measured on the older snapshot's files
            rel, _ = lineage(this_a, prev_a, w)
            rows = [("self", r["old"], previous.id, r["new"], r["overlap"], r["relation"]) for r in rel]
        else:
            rel, _ = lineage(prev_a, this_a, w)
            rows = [(previous.id, r["old"], "self", r["new"], r["overlap"], r["relation"]) for r in rel]
    version = (con.execute("SELECT MAX(version) FROM partition WHERE view=? AND scope=?", (view, scope)).fetchone()[0] or 0) + 1
    if make_active:
        con.execute("UPDATE partition SET active=0 WHERE view=? AND scope=?", (view, scope))
    cur = con.execute(
        "INSERT INTO partition (view, scope, version, source, input_hash, snapshot, created, style, confidence, validation, active, author, reason, label) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (view, scope, version, split.source, input_hash, snapshot, now(), split.style, split.confidence,
         dumps(split.validation), int(make_active), author, reason, split.label),
    )
    pid = cur.lastrowid
    con.executemany(
        "INSERT INTO unit (partition, uid, name, purpose, kind, layer, globs, deeper, deeper_reason) VALUES (?,?,?,?,?,?,?,?,?)",
        [(pid, u.uid, u.name, u.purpose, u.kind, u.layer, dumps(u.globs), None if u.deeper is None else int(u.deeper), u.deeper_reason)
         for u in split.units],
    )
    con.executemany(
        "INSERT INTO unit_lineage (old_partition, old_uid, new_partition, new_uid, overlap, relation) VALUES (?,?,?,?,?,?)",
        [(pid if a == "self" else a, b, pid if c == "self" else c, d, e, f) for a, b, c, d, e, f in rows],
    )
    return load_partition(con, pid)


def compute_split(top: bool, files: dict[str, SnapFile], root: str, edges: list[Edge], bounds, llm, previous, overrides,
                  context: dict | None = None) -> Split:
    cands = candidates(files) if top else None
    view = "top" if top else "child"
    split = None
    try:
        split = llm_split(llm, top, files, root, edges, bounds, previous, overrides, cands, context=context)
    except Exception as e:  # LLM trouble must never block the pipeline
        print(f"[partition] LLM split failed for {view}:{root or '.'}: {e}")
    if split is not None and not validate(split, files, bounds)["within_bounds"]:
        n = len(split.units)
        note = (f"A previous answer had {n} units, outside the allowed {bounds[0]}-{bounds[1]}. "
                + ("If the code base is a single library or application, split it into its main modules (sub-packages, "
                   "or groups of related top-level modules)." if n < bounds[0] else "Merge closely related units."))
        try:
            split = llm_split(llm, top, files, root, edges, bounds, previous, overrides, cands, note=note, context=context) or split
        except Exception as e:
            print(f"[partition] LLM re-ask failed for {view}:{root or '.'}: {e}")
    if split is not None:
        v = validate(split, files, bounds)
        if not v["within_bounds"] or v["unassigned_share"] > 0.10 or v["ambiguous_files"] > 0:
            print(f"[partition] LLM split for {view}:{root or '.'} rejected by validation: {v}")
            split = None
    if split is None:
        split = deterministic_services(files) if top else deterministic_parts(files, root, bounds)
    split = apply_overrides(split, overrides)
    split.validation = validate(split, files, bounds)
    if top:
        split.validation["structure"] = structure_dirs(files)
    return split


def ensure_partition(con: sqlite3.Connection, view: str, scope: str, root: str, files: dict[str, SnapFile],
                     edges: list[Edge], bounds: tuple[int, int], llm, snapshot: int, as_current: bool,
                     force: bool = False, newer: Partition | None = None, context: dict | None = None) -> Partition:
    """The partition for this view scope as of `snapshot`.

    as_current=True (newest snapshot): reuse the active partition unless a structural trigger fired, otherwise
    create a new active version (previous split as hint, lineage to it).
    as_current=False (older snapshot, lineage mode): reuse any partition with the same structural input; else create
    a historic, inactive version linked to the active one.
    """
    overrides = active_overrides(con, view, scope)
    h = structural_hash(files, root, overrides)
    current = active_partition(con, view, scope)
    if as_current and not force and llm is None and current is not None and current.source == "llm" and current.input_hash != h:
        return current  # the caller queues an LLM refine for the changed structure; never downgrade silently
    top = scope.count("/") == 0
    if not force:
        if as_current and current is not None and current.input_hash == h:
            share = validate(Split(current.units), files, bounds)["unassigned_share"]
            if share <= 0.10:
                return current
        # a split from before levels existed (no level label) is asked once more, for its label and depth judgements
        if as_current and current is not None and current.source == "llm" and current.label and fits(current.units, files, top, current.validation.get("structure")):
            con.execute("UPDATE partition SET input_hash=? WHERE id=?", (h, current.id))  # trigger fired, split still fits
            current.input_hash = h
            return current
        if not as_current:
            hit = partition_by_hash(con, view, scope, h)
            if hit is not None:
                return hit
            base = newer or current
            if base is not None and base.source == "llm" and base.label and fits(base.units, files, top, base.validation.get("structure")):
                return base  # the structure back then is still described by the newer split
    previous = current if as_current or newer is None else newer
    con.commit()  # an LLM call can take a minute: release the write lock first
    split = compute_split(top, files, root, edges, bounds, llm, previous, overrides, context)
    if split.source != "llm" and previous is not None and previous.source == "llm":
        # the LLM was not asked or failed (budget, refusal, validation): never downgrade an LLM split to folders;
        # keep it and apply the current human edits on top
        split = apply_overrides(Split([Unit(**asdict(u)) for u in previous.units], previous.style, "llm", previous.confidence,
                                      {}, previous.label), overrides)
        split.validation = validate(split, files, bounds)
        if top:
            split.validation["structure"] = previous.validation.get("structure") or structure_dirs(files)
    if previous is not None and same_split(split, previous) and (as_current or previous is current):
        if as_current and previous is current and current.input_hash != h:
            con.execute("UPDATE partition SET input_hash=? WHERE id=?", (h, current.id))
            current.input_hash = h
        return previous
    p = save_partition(con, view, scope, split, h, snapshot, previous, files, make_active=as_current or current is None,
                       historic=not as_current and current is not None)
    audit(con, "partition", {"view": view, "scope": scope, "partition": p.id, "version": p.version, "source": p.source,
                             "units": len(p.units)}, author="pipeline", reason="structural trigger" if current else "first split")
    return p

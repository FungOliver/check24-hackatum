"""Teams View (Three-Reality X-Ray): deterministic socio-technical analysis engine.

Exposes the gap between three realities of a monorepo over the same set of modules:
  1. Folders (Intended)  — directory / workspace layout on disk
  2. Imports (Physical)  — Louvain communities on the weighted static import graph
  3. Teams   (Social)    — Implicit Teams inferred from time-decayed Git collaboration

Privacy-by-design (GDPR / Works Council safe):
  All developer identities are normalized and hashed internally (`dev_<8hex>`).
  No individual developer names, emails, or commit rankings are ever emitted.
"""

from __future__ import annotations

import hashlib
import math
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx
from pydantic import BaseModel, Field

from .llm import Llm

# ---------------------------------------------------------------------------------------------- constants & hygiene

DEFAULT_WINDOW_DAYS = 365
HALF_LIFE_DAYS = 90.0
MEGA_COMMIT_LIMIT = 40
MIN_ACTIVE_COMMITS = 3
COSINE_THRESHOLD = 0.30
SHARED_FILE_THRESHOLD = 3
HIDDEN_CONTRACT_MIN_COCHANGES = 5
HIDDEN_CONTRACT_MIN_RATIO = 0.40
MISPLACED_THRESHOLD = 0.70
SILO_FANIN_TOP_FRACTION = 0.15
SILO_DOMINANCE_THRESHOLD = 0.75
ABANDONED_DAYS = 180
LOUVAIN_SEED = 42

TEAM_PALETTE = [
    "#2563EB",  # Blue
    "#10B981",  # Emerald
    "#F59E0B",  # Amber
    "#8B5CF6",  # Violet
    "#EC4899",  # Pink
    "#06B6D4",  # Cyan
    "#EF4444",  # Red
    "#84CC16",  # Lime
    "#F97316",  # Orange
    "#14B8A6",  # Teal
    "#6366F1",  # Indigo
    "#D946EF",  # Fuchsia
]

BOT_RE = re.compile(
    r"(?:\[bot\]|\bbot\b|\bci\b|jenkins|github-actions|renovate|dependabot|\bmerge\b|\brelease\b|greenkeeper|snyk|codecov|mergify|semantic-release)",
    re.I,
)

LOCKFILES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "composer.lock",
    "cargo.lock",
    "uv.lock",
    "poetry.lock",
    "gemfile.lock",
    "pipfile.lock",
    "go.sum",
    "flake.lock",
    "bun.lockb",
    "bun.lock",
}

NON_SOURCE_EXTS = {
    ".snap",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".svg",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".tgz",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".otf",
    ".mp3",
    ".mp4",
    ".mov",
    ".wav",
    ".bin",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".class",
    ".jar",
    ".pyc",
    ".pyo",
    ".map",
}

GENERATED_PATH_RE = re.compile(
    r"(?:\.pb\.go$|\.generated\.|\.gen\.|\.min\.js$|\.min\.css$|/__snapshots__/|/generated/|/genproto/)",
    re.I,
)

STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "when", "where",
    "fix", "add", "update", "remove", "refactor", "chore", "feat", "docs", "test",
    "tests", "style", "build", "bump", "merge", "branch", "pull", "request", "use",
    "make", "change", "changes", "new", "old", "more", "less", "only", "also",
    "not", "all", "some", "after", "before", "code", "file", "files", "issue",
}


# ---------------------------------------------------------------------------------------------- data structures

@dataclass(frozen=True)
class RawCommit:
    sha: str
    timestamp: int
    author_name: str
    author_email: str
    subject: str
    files: tuple[str, ...]


@dataclass(frozen=True)
class CleanCommit:
    sha: str
    timestamp: int
    dev_id: str  # GDPR-safe hashed developer id, e.g. dev_8f3a1c2b
    subject: str
    weight: float
    files: tuple[str, ...]


# ---------------------------------------------------------------------------------------------- 1. Git Extraction & Hygiene

def is_bot_author(name: str, email: str) -> bool:
    return bool(BOT_RE.search(name or "") or BOT_RE.search(email or ""))


def is_non_source_path(path: str) -> bool:
    p = path.strip()
    if not p:
        return True
    low = p.lower()
    base = low.rsplit("/", 1)[-1]
    if base in LOCKFILES:
        return True
    if GENERATED_PATH_RE.search(low):
        return True
    dot = base.rfind(".")
    if dot != -1 and base[dot:] in NON_SOURCE_EXTS:
        return True
    return False


def _parse_mailmap(repo: Path | None) -> dict[str, str]:
    """Parse .mailmap if present in repo root: maps alias email -> canonical email."""
    if repo is None:
        return {}
    mm = repo / ".mailmap"
    if not mm.exists() or not mm.is_file():
        return {}
    mapping: dict[str, str] = {}
    email_re = re.compile(r"<([^>]+)>")
    try:
        for line in mm.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            emails = [e.strip().lower() for e in email_re.findall(line)]
            if len(emails) >= 2:
                mapping[emails[-1]] = emails[0]
    except OSError:
        pass
    return mapping


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _norm_email_local(email: str) -> str:
    em = (email or "").strip().lower()
    if "@" in em:
        local = em.split("@", 1)[0]
        local = local.split("+", 1)[0]  # strip +tag
        return re.sub(r"[^a-z0-9]+", "", local)
    return re.sub(r"[^a-z0-9]+", "", em)


def normalize_authors(commits: list[RawCommit], mailmap: dict[str, str] | None = None) -> dict[str, str]:
    """Map each raw (author_name, author_email) pair to a GDPR-safe hashed dev_id (`dev_<8hex>`).

    Collapses duplicate identities via .mailmap, normalized author_name, and normalized email local-part.
    """
    mm = mailmap or {}
    # Union-find over identity keys so name/email aliases collapse transitively
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    name_to_key: dict[str, str] = {}
    local_to_key: dict[str, str] = {}
    raw_to_key: dict[tuple[str, str], str] = {}

    for c in commits:
        raw_pair = (c.author_name, c.author_email)
        email = (c.author_email or "").strip().lower()
        email = mm.get(email, email)
        n_name = _norm_name(c.author_name)
        n_local = _norm_email_local(email)

        key = f"email:{email}" if email else f"name:{n_name}"
        parent.setdefault(key, key)

        if n_name and len(n_name) >= 3:
            if n_name in name_to_key:
                union(key, name_to_key[n_name])
            else:
                name_to_key[n_name] = key

        if n_local and len(n_local) >= 4:
            if n_local in local_to_key:
                union(key, local_to_key[n_local])
            else:
                local_to_key[n_local] = key

        raw_to_key[raw_pair] = key

    out: dict[str, str] = {}
    for raw_pair, key in raw_to_key.items():
        root = find(key)
        digest = hashlib.sha256(f"radar-gdpr-v1:{root}".encode("utf-8")).hexdigest()[:8]
        out[f"{raw_pair[0]}\x1f{raw_pair[1]}"] = f"dev_{digest}"
    return out


def time_decay_weight(age_days: float, half_life: float = HALF_LIFE_DAYS) -> float:
    return math.pow(2.0, -max(0.0, age_days) / half_life)


def extract_git_commits(
    repo: Path,
    rev: str = "HEAD",
    window_days: int = DEFAULT_WINDOW_DAYS,
    ref_timestamp: int | None = None,
) -> tuple[list[RawCommit], int]:
    """Fast single-pass git log extraction with numstat + mailmap support.

    Returns (commits, ref_timestamp).
    """
    if ref_timestamp is None:
        ts_out = subprocess.run(
            ["git", "-C", str(repo), "show", "-s", "--format=%at", rev],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        ref_timestamp = int(ts_out) if ts_out.isdigit() else 0

    since_ts = max(0, ref_timestamp - window_days * 86400)
    cmd = [
        "git", "-C", str(repo),
        "log",
        f"--since={since_ts}",
        "--no-merges",
        "--use-mailmap",
        "--numstat",
        "--format=COMMIT|%H|%at|%aN|%aE|%s",
        rev,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        return [], ref_timestamp

    commits: list[RawCommit] = []
    cur_header: tuple[str, int, str, str, str] | None = None
    cur_files: list[str] = []

    def flush() -> None:
        if cur_header is not None:
            sha, ts, aname, aemail, subj = cur_header
            if ts <= ref_timestamp:
                commits.append(RawCommit(sha, ts, aname, aemail, subj[:200], tuple(cur_files)))

    for line in proc.stdout.splitlines():
        if line.startswith("COMMIT|"):
            flush()
            parts = line.split("|", 5)
            if len(parts) >= 5:
                sha = parts[1]
                ts = int(parts[2]) if parts[2].isdigit() else 0
                aname = parts[3]
                aemail = parts[4]
                subj = parts[5] if len(parts) > 5 else ""
                cur_header = (sha, ts, aname, aemail, subj)
                cur_files = []
            else:
                cur_header = None
                cur_files = []
        elif cur_header is not None and "\t" in line:
            parts = line.split("\t", 2)
            if len(parts) == 3:
                added, deleted, fpath = parts
                # Binary files report "-" in numstat
                if added == "-" and deleted == "-":
                    continue
                # Handle rename syntax like "dir/{old => new}/file.ts" or "old => new"
                if " => " in fpath:
                    fpath = _resolve_numstat_rename(fpath)
                cur_files.append(fpath)
    flush()
    return commits, ref_timestamp


def _resolve_numstat_rename(path: str) -> str:
    if "{" in path and "}" in path and " => " in path:
        m = re.match(r"^(.*)\{[^}]* => ([^}]*)\}(.*)$", path)
        if m:
            return (m.group(1) + m.group(2) + m.group(3)).replace("//", "/")
    if " => " in path:
        return path.split(" => ", 1)[1].strip()
    return path


def extract_db_commits(
    con: sqlite3.Connection,
    ref_timestamp: int,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> list[RawCommit]:
    """Fallback commit loader from SQLite git_commit / git_change when git checkout is unavailable."""
    since_ts = max(0, ref_timestamp - window_days * 86400)
    rows = con.execute(
        "SELECT sha, date, author, message FROM git_commit WHERE date >= ? AND date <= ? ORDER BY date DESC",
        (since_ts, ref_timestamp),
    ).fetchall()
    if not rows:
        return []
    files_by_sha: dict[str, list[str]] = defaultdict(list)
    for sha, path in con.execute(
        "SELECT sha, path FROM git_change WHERE date >= ? AND date <= ?",
        (since_ts, ref_timestamp),
    ):
        files_by_sha[sha].append(path)
    out = []
    for r in rows:
        sha = r[0]
        author = r[2] or ""
        out.append(RawCommit(sha, int(r[1]), author, "", (r[3] or "")[:200], tuple(files_by_sha.get(sha, ()))))
    return out


def filter_and_clean_commits(
    raw_commits: list[RawCommit],
    ref_timestamp: int,
    repo: Path | None = None,
    mega_limit: int = MEGA_COMMIT_LIMIT,
) -> tuple[list[CleanCommit], dict[str, int]]:
    """Apply the Five Mandatory Noise Filters and hash developer identities."""
    if not raw_commits:
        return [], {"total_raw": 0, "filtered_mega_commits": 0, "filtered_bots": 0, "analyzed_commits": 0}

    # Pre-compute 99th percentile commit size across non-empty commits
    sizes = sorted(len(c.files) for c in raw_commits if c.files)
    p99 = sizes[min(len(sizes) - 1, int(0.99 * len(sizes)))] if len(sizes) >= 20 else mega_limit
    effective_limit = min(mega_limit, max(10, p99))

    mailmap = _parse_mailmap(repo)
    dev_map = normalize_authors(raw_commits, mailmap)

    clean: list[CleanCommit] = []
    filtered_mega = 0
    filtered_bots = 0

    for c in raw_commits:
        # 1. Merger / Formatting Kill-Switch
        if len(c.files) > effective_limit:
            filtered_mega += 1
            continue
        # 2. Bot Exclusion
        if is_bot_author(c.author_name, c.author_email):
            filtered_bots += 1
            continue
        # 3. Non-Source Exclusion
        src_files = tuple(dict.fromkeys(f for f in c.files if not is_non_source_path(f)))
        if not src_files:
            continue
        # 4. Normalized & GDPR-hashed author id
        dev_id = dev_map.get(f"{c.author_name}\x1f{c.author_email}", "dev_00000000")
        # 5. Exponential Time Decay (90-day half-life)
        age_days = max(0.0, (ref_timestamp - c.timestamp) / 86400.0)
        w = time_decay_weight(age_days)
        clean.append(CleanCommit(c.sha, c.timestamp, dev_id, c.subject, w, src_files))

    stats = {
        "total_raw": len(raw_commits),
        "filtered_mega_commits": filtered_mega,
        "filtered_bots": filtered_bots,
        "analyzed_commits": len(clean),
    }
    return clean, stats


# ---------------------------------------------------------------------------------------------- CODEOWNERS bonus overlay

def parse_codeowners(repo: Path | None, file_to_module: dict[str, str]) -> dict[str, list[str]]:
    """Parse CODEOWNERS if present and map module_id -> list of declared owner handles."""
    if repo is None:
        return {}
    co_file = None
    for candidate in (repo / ".github" / "CODEOWNERS", repo / "CODEOWNERS", repo / "docs" / "CODEOWNERS"):
        if candidate.exists() and candidate.is_file():
            co_file = candidate
            break
    if co_file is None:
        return {}

    rules: list[tuple[re.Pattern[str], list[str]]] = []
    try:
        for raw in co_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            pat, owners = parts[0], parts[1:]
            rx = _codeowners_pattern_to_re(pat)
            if rx is not None:
                rules.append((rx, owners))
    except OSError:
        return {}

    if not rules:
        return {}

    mod_owners: dict[str, Counter[str]] = defaultdict(Counter)
    for path, mod in file_to_module.items():
        matched: list[str] = []
        for rx, owners in rules:
            if rx.search(path):
                matched = owners  # last match wins in CODEOWNERS
        for o in matched:
            mod_owners[mod][o] += 1

    return {m: [o for o, _ in cnt.most_common(3)] for m, cnt in mod_owners.items() if cnt}


def _codeowners_pattern_to_re(pat: str) -> re.Pattern[str] | None:
    p = pat.lstrip("/")
    if p.endswith("/"):
        p = p + "**"
    out = []
    i = 0
    while i < len(p):
        if p[i : i + 2] == "**":
            out.append(".*")
            i += 2
            if i < len(p) and p[i] == "/":
                i += 1
        elif p[i] == "*":
            out.append("[^/]*")
            i += 1
        elif p[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(p[i]))
            i += 1
    anchor = "^" if pat.startswith("/") or "/" in pat.rstrip("/") else "(?:^|/)"
    try:
        return re.compile(anchor + "".join(out) + "$")
    except re.error:
        return None


# ---------------------------------------------------------------------------------------------- 2. Deterministic Math (Teams & ARI)

def adjusted_rand_index(labels_a: dict[str, str], labels_b: dict[str, str]) -> float:
    """Compute Adjusted Rand Index (ARI) between two partitions over their common keys, clamped to [0, 1]."""
    common = sorted(set(labels_a) & set(labels_b))
    n = len(common)
    if n < 2:
        return 1.0

    def comb2(k: int) -> int:
        return k * (k - 1) // 2

    contingency: Counter[tuple[str, str]] = Counter()
    row_sums: Counter[str] = Counter()
    col_sums: Counter[str] = Counter()
    for node in common:
        ca, cb = labels_a[node], labels_b[node]
        contingency[(ca, cb)] += 1
        row_sums[ca] += 1
        col_sums[cb] += 1

    sum_comb_c = sum(comb2(v) for v in contingency.values())
    sum_comb_a = sum(comb2(v) for v in row_sums.values())
    sum_comb_b = sum(comb2(v) for v in col_sums.values())
    total_comb = comb2(n)
    if total_comb == 0:
        return 1.0

    expected = (sum_comb_a * sum_comb_b) / total_comb
    max_idx = 0.5 * (sum_comb_a + sum_comb_b)
    denom = max_idx - expected
    if abs(denom) < 1e-12:
        return 1.0 if sum_comb_c == max_idx else 0.0
    ari = (sum_comb_c - expected) / denom
    return round(max(0.0, min(1.0, ari)), 4)


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    dot = sum(v * vec_b[k] for k, v in vec_a.items() if k in vec_b)
    if dot <= 0.0:
        return 0.0
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _shannon_effective_teams(shares: list[float]) -> float:
    h = 0.0
    for p in shares:
        if p > 1e-12:
            h -= p * math.log2(p)
    return math.pow(2.0, h) if shares else 0.0


def _folder_group_of(module_id: str, globs: list[str] | None = None, file_paths: list[str] | None = None) -> str:
    """Derive the Intended Folder group for a module (e.g., packages/*, verticals/*, top-level folder)."""
    candidates: list[str] = []
    if globs:
        for g in globs:
            clean = g.replace("**", "").replace("*", "").strip("/")
            if clean:
                candidates.append(clean)
    if not candidates and file_paths:
        candidates = file_paths[:50]
    if not candidates:
        parts = module_id.strip("/").split("/")
        return parts[0] if parts else "root"

    first_dirs: Counter[str] = Counter()
    containers = {"src", "app", "apps", "packages", "verticals", "services", "libs", "modules", "plugins", "workspaces"}
    for p in candidates:
        segs = [s for s in p.split("/") if s]
        if not segs:
            continue
        # If first segment is a workspace container (verticals/*, packages/*, src/*, etc.), group by 2 segments
        if segs[0].lower() in containers and len(segs) >= 2:
            first_dirs[f"{segs[0]}/{segs[1]}"] += 1
        else:
            first_dirs[segs[0]] += 1
    return first_dirs.most_common(1)[0][0] if first_dirs else module_id.split("/")[0]


def _default_squad_label(primary_modules: list[str], module_names: dict[str, str], idx: int) -> str:
    if not primary_modules:
        return f"Squad {idx}"
    names = [module_names.get(m, m.rsplit("/", 1)[-1]) for m in primary_modules[:2]]
    clean_names = [n.replace("_", " ").replace("-", " ").strip().title() for n in names if n]
    if not clean_names:
        return f"Squad {idx}"
    if len(clean_names) == 1:
        return f"{clean_names[0]} Squad"
    return f"{clean_names[0]} & {clean_names[1]} Squad"


# ---------------------------------------------------------------------------------------------- 4. Deterministic 3-Reality Layouts

def _pack_groups_grid(
    group_to_nodes: dict[str, list[str]],
    canvas_w: float = 1000.0,
    canvas_h: float = 640.0,
    center_ring_nodes: list[str] | None = None,
) -> tuple[dict[str, dict[str, float]], list[dict[str, Any]]]:
    """Deterministically pack grouped nodes into rectangular / island clusters without overlap."""
    positions: dict[str, dict[str, float]] = {}
    boxes: list[dict[str, Any]] = []
    ring_set = set(center_ring_nodes or [])

    filtered_groups = {
        g: sorted(ns) for g, ns in sorted(group_to_nodes.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if [n for n in ns if n not in ring_set]
    }

    if center_ring_nodes:
        # Teams mode: place Squad islands in an outer ring, and Contested Gravity Wells in a central Collision Zone ring
        cx, cy = canvas_w / 2.0, canvas_h / 2.0
        n_ring = len(center_ring_nodes)
        ring_r = min(110.0, max(45.0, 26.0 * n_ring / math.pi)) if n_ring > 1 else 0.0
        for i, nid in enumerate(sorted(center_ring_nodes)):
            ang = -math.pi / 2.0 + (2.0 * math.pi * i) / max(1, n_ring)
            positions[nid] = {
                "x": round(cx + ring_r * math.cos(ang), 1),
                "y": round(cy + ring_r * math.sin(ang), 1),
            }
        boxes.append({
            "id": "CONTESTED",
            "label": "Collision Zone",
            "kind": "collision_ring",
            "cx": round(cx, 1),
            "cy": round(cy, 1),
            "r": round(ring_r + 48.0, 1),
        })

        g_items = list(filtered_groups.items())
        n_groups = len(g_items)
        outer_rx = canvas_w * 0.37
        outer_ry = canvas_h * 0.36
        for gi, (gid, members) in enumerate(g_items):
            non_ring = [m for m in members if m not in ring_set]
            if not non_ring:
                continue
            ang = -math.pi / 2.0 + (2.0 * math.pi * gi) / max(1, n_groups)
            gx = cx + outer_rx * math.cos(ang)
            gy = cy + outer_ry * math.sin(ang)
            cols = max(1, math.ceil(math.sqrt(len(non_ring))))
            rows = max(1, math.ceil(len(non_ring) / cols))
            step_x, step_y = 66.0, 56.0
            w = max(96.0, cols * step_x + 28.0)
            h = max(78.0, rows * step_y + 32.0)
            x0 = gx - w / 2.0
            y0 = gy - h / 2.0
            for idx, nid in enumerate(non_ring):
                r, c = divmod(idx, cols)
                row_count = min(cols, len(non_ring) - r * cols)
                rx_off = (cols - row_count) * step_x / 2.0
                positions[nid] = {
                    "x": round(x0 + 14.0 + rx_off + (c + 0.5) * step_x, 1),
                    "y": round(y0 + 22.0 + (r + 0.5) * step_y, 1),
                }
            boxes.append({
                "id": gid,
                "label": gid,
                "kind": "island",
                "x": round(x0, 1),
                "y": round(y0, 1),
                "w": round(w, 1),
                "h": round(h, 1),
            })
        return positions, boxes

    # Folders / Imports mode: pack group boxes cleanly in a responsive grid
    g_items = list(filtered_groups.items())
    if not g_items:
        return positions, boxes

    n_groups = len(g_items)
    grid_cols = max(1, math.ceil(math.sqrt(n_groups * (canvas_w / canvas_h))))
    grid_rows = max(1, math.ceil(n_groups / grid_cols))
    pad = 24.0
    cell_w = (canvas_w - pad * (grid_cols + 1)) / grid_cols
    cell_h = (canvas_h - pad * (grid_rows + 1)) / grid_rows

    for gi, (gid, members) in enumerate(g_items):
        gr, gc = divmod(gi, grid_cols)
        bx = pad + gc * (cell_w + pad)
        by = pad + gr * (cell_h + pad)
        cols = max(1, math.ceil(math.sqrt(len(members) * (cell_w / max(1.0, cell_h)))))
        rows = max(1, math.ceil(len(members) / cols))
        inner_x = bx + 16.0
        inner_y = by + 28.0
        inner_w = max(40.0, cell_w - 32.0)
        inner_h = max(40.0, cell_h - 42.0)
        dx = inner_w / cols
        dy = inner_h / rows
        for idx, nid in enumerate(members):
            r, c = divmod(idx, cols)
            positions[nid] = {
                "x": round(inner_x + (c + 0.5) * dx, 1),
                "y": round(inner_y + (r + 0.5) * dy, 1),
            }
        boxes.append({
            "id": gid,
            "label": gid,
            "kind": "box",
            "x": round(bx, 1),
            "y": round(by, 1),
            "w": round(cell_w, 1),
            "h": round(cell_h, 1),
        })

    return positions, boxes


# ---------------------------------------------------------------------------------------------- 5. Bounded AI Layer

class _TeamNameItem(BaseModel):
    team_id: str
    label: str = Field(description="Short 2-4 word human-readable squad name, e.g. 'Checkout & Billing Squad'")


class _FindingAdviceItem(BaseModel):
    finding_id: str
    explanation: str = Field(description="2-sentence explanation of the organizational bottleneck")
    fix: str = Field(description="Concrete 1-sentence split or ownership fix")


class _TeamsAiSummary(BaseModel):
    teams: list[_TeamNameItem] = Field(default_factory=list)
    findings: list[_FindingAdviceItem] = Field(default_factory=list)


def _apply_bounded_ai_labels(
    llm: Llm | None,
    teams: list[dict[str, Any]],
    team_keywords: dict[str, list[str]],
    team_files: dict[str, list[str]],
    top_findings: list[dict[str, Any]],
) -> bool:
    """Single cached LLM call (~1,500 tokens) strictly for squad labels and 2-sentence finding synthesis."""
    if llm is None or (not teams and not top_findings):
        return False

    team_payload = [
        {
            "team_id": t["team_id"],
            "primary_modules": t["primary_modules"][:5],
            "top_files": team_files.get(t["team_id"], [])[:10],
            "keywords": team_keywords.get(t["team_id"], [])[:5],
        }
        for t in teams[:12]
    ]
    finding_payload = [
        {
            "finding_id": f["id"],
            "kind": f["kind"],
            "title": f["title"],
            "summary": f["summary"],
        }
        for f in top_findings[:5]
    ]

    system = (
        "You name software engineering squads and write concise organizational bottleneck advice "
        "for a monorepo socio-technical X-Ray. Never invent metrics, never mention individuals. "
        "Keep squad names to 2-4 words ending in 'Squad' or 'Team'. Keep explanations to 2 crisp sentences "
        "and fixes to 1 concrete actionable sentence."
    )
    user = (
        f"Implicit Teams (module paths, basenames, anonymized commit keywords):\n{team_payload}\n\n"
        f"Top Socio-Technical Findings:\n{finding_payload}\n\n"
        "Return a readable label for each team_id and an explanation + concrete fix for each finding_id."
    )
    try:
        res = llm.ask(system, user, _TeamsAiSummary, run=0)
    except Exception:
        return False
    if res is None:
        return False

    label_by_id = {item.team_id: item.label.strip() for item in res.teams if item.label.strip()}
    for t in teams:
        if t["team_id"] in label_by_id:
            t["label"] = label_by_id[t["team_id"]]

    advice_by_id = {item.finding_id: item for item in res.findings}
    for f in top_findings:
        adv = advice_by_id.get(f["id"])
        if adv:
            f["explanation"] = adv.explanation.strip()
            f["fix"] = adv.fix.strip()
    return True


# ---------------------------------------------------------------------------------------------- main engine

def compute_teams_xray(
    *,
    modules: list[dict[str, Any]],
    file_to_module: dict[str, str],
    static_edges: list[dict[str, Any]],
    raw_commits: list[RawCommit],
    ref_timestamp: int,
    repo: Path | None = None,
    window_days: int = DEFAULT_WINDOW_DAYS,
    llm: Llm | None = None,
) -> dict[str, Any]:
    """Run the full deterministic Three-Reality X-Ray engine and return the frozen `teams_xray` JSON payload.

    Parameters
    ----------
    modules : list of dicts with keys `uid`, `name`, optional `globs`, `kloc`, `files`
    file_to_module : mapping `repo_relative_path -> module_uid`
    static_edges : list of dicts with keys `from`, `to`, `weight` (module-level static AST/build edges)
    raw_commits : extracted git commits within the analysis window
    ref_timestamp : unix timestamp of HEAD / snapshot
    repo : optional repo root Path (for .mailmap and CODEOWNERS)
    window_days : analysis window in days (default 365)
    llm : optional Llm instance for bounded naming & synthesis
    """
    module_ids = sorted({m["uid"] for m in modules if m["uid"] != "unassigned"})
    module_names = {m["uid"]: m.get("name") or m["uid"] for m in modules}
    module_globs = {m["uid"]: m.get("globs") or [] for m in modules}
    module_kloc = {m["uid"]: float(m.get("kloc") or 0.0) for m in modules}

    files_by_mod: dict[str, list[str]] = defaultdict(list)
    for p, m in file_to_module.items():
        if m in module_names:
            files_by_mod[m].append(p)

    # 1. Noise hygiene & GDPR hashing
    clean_commits, hygiene = filter_and_clean_commits(raw_commits, ref_timestamp, repo=repo)
    codeowners = parse_codeowners(repo, file_to_module)

    # 2. Author–Module Contribution Matrix M_{a,m}
    dev_commit_count: Counter[str] = Counter()
    dev_last_ts: dict[str, int] = {}
    dev_mod_weight: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    dev_files: dict[str, set[str]] = defaultdict(set)

    mod_commits: Counter[str] = Counter()
    mod_weighted_commits: Counter[str] = Counter()
    mod_dev_weight: dict[str, Counter[str]] = defaultdict(Counter)

    file_dev_weight: dict[str, Counter[str]] = defaultdict(Counter)
    file_commits: Counter[str] = Counter()

    # Co-change tracking at module and file levels
    mod_pair_commits: Counter[tuple[str, str]] = Counter()
    file_pair_commits: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for c in clean_commits:
        dev_commit_count[c.dev_id] += 1
        if c.timestamp > dev_last_ts.get(c.dev_id, 0):
            dev_last_ts[c.dev_id] = c.timestamp

        touched_mods: set[str] = set()
        touched_mapped_files: list[tuple[str, str]] = []
        for f in c.files:
            m = file_to_module.get(f)
            if m and m in module_names and m != "unassigned":
                touched_mods.add(m)
                touched_mapped_files.append((f, m))
                dev_files[c.dev_id].add(f)
                file_dev_weight[f][c.dev_id] += c.weight
                file_commits[f] += 1

        if not touched_mods:
            continue

        for m in touched_mods:
            dev_mod_weight[c.dev_id][m] += c.weight
            mod_commits[m] += 1
            mod_weighted_commits[m] += c.weight
            mod_dev_weight[m][c.dev_id] += c.weight

        # Module pair co-changes
        sorted_mods = sorted(touched_mods)
        if 2 <= len(sorted_mods) <= 12:
            for i in range(len(sorted_mods)):
                for j in range(i + 1, len(sorted_mods)):
                    mod_pair_commits[(sorted_mods[i], sorted_mods[j])] += 1

            # File pair evidence across distinct modules (cap per commit to keep memory bounded)
            sample_files = touched_mapped_files[:16]
            commit_ref = {
                "sha": c.sha[:7],
                "date": _fmt_utc_date(c.timestamp),
                "subject": c.subject[:120],
            }
            for i in range(len(sample_files)):
                fa, ma = sample_files[i]
                for j in range(i + 1, len(sample_files)):
                    fb, mb = sample_files[j]
                    if ma == mb:
                        continue
                    pair_key = (fa, fb) if fa < fb else (fb, fa)
                    lst = file_pair_commits[pair_key]
                    if len(lst) < 50:
                        lst.append(commit_ref)

    # Filter out drive-by contributors (< 3 commits in window); fallback to >= 1 if repo is tiny
    active_devs = sorted(d for d, cnt in dev_commit_count.items() if cnt >= MIN_ACTIVE_COMMITS and dev_mod_weight.get(d))
    if len(active_devs) < 2:
        active_devs = sorted(d for d, cnt in dev_commit_count.items() if cnt >= 1 and dev_mod_weight.get(d))

    # Build Developer Collaboration Graph (cosine >= 0.30 OR shared-file co-edit >= 3)
    dev_graph = nx.Graph()
    for d in active_devs:
        dev_graph.add_node(d)

    for i in range(len(active_devs)):
        da = active_devs[i]
        va = dev_mod_weight[da]
        fa = dev_files[da]
        for j in range(i + 1, len(active_devs)):
            db = active_devs[j]
            sim = _cosine_similarity(va, dev_mod_weight[db])
            shared = len(fa & dev_files[db])
            if sim >= COSINE_THRESHOLD or shared >= SHARED_FILE_THRESHOLD:
                weight = max(sim, min(1.0, shared / 10.0))
                dev_graph.add_edge(da, db, weight=round(weight, 6))

    # Deterministic Louvain community detection on sorted graph
    if dev_graph.number_of_nodes() > 0:
        raw_comms = nx.community.louvain_communities(dev_graph, weight="weight", seed=LOUVAIN_SEED)
    else:
        raw_comms = []

    # Sort communities deterministically by total weighted commits descending, then smallest member id
    comm_list: list[tuple[float, list[str]]] = []
    for comm in raw_comms:
        members = sorted(comm)
        tot = sum(sum(dev_mod_weight[d].values()) for d in members)
        comm_list.append((tot, members))
    comm_list.sort(key=lambda x: (-x[0], x[1][0]))

    # Build Implicit Teams
    dev_to_team: dict[str, str] = {}
    implicit_teams: list[dict[str, Any]] = []
    team_mod_weight: dict[str, Counter[str]] = defaultdict(Counter)
    team_keywords: dict[str, list[str]] = {}
    team_top_files: dict[str, list[str]] = {}

    for idx, (_, members) in enumerate(comm_list, start=1):
        tid = f"team_{idx:02d}"
        color = TEAM_PALETTE[(idx - 1) % len(TEAM_PALETTE)]
        for d in members:
            dev_to_team[d] = tid
            for m, w in dev_mod_weight[d].items():
                team_mod_weight[tid][m] += w

        primary_mods = [m for m, _ in team_mod_weight[tid].most_common(5)]
        label = _default_squad_label(primary_mods, module_names, idx)
        implicit_teams.append({
            "team_id": tid,
            "label": label,
            "color": color,
            "active_contributors_count": len(members),
            "primary_modules": primary_mods[:3],
        })

    # Collect anonymized commit-message keywords & top file basenames per team (for bounded AI naming)
    team_word_counts: dict[str, Counter[str]] = defaultdict(Counter)
    team_file_counts: dict[str, Counter[str]] = defaultdict(Counter)
    word_re = re.compile(r"[a-z]{3,18}")
    for c in clean_commits:
        tid = dev_to_team.get(c.dev_id)
        if not tid:
            continue
        for w in word_re.findall(c.subject.lower()):
            if w not in STOP_WORDS:
                team_word_counts[tid][w] += 1
        for f in c.files:
            if file_to_module.get(f) in module_names:
                team_file_counts[tid][f.rsplit("/", 1)[-1]] += 1
    for t in implicit_teams:
        tid = t["team_id"]
        team_keywords[tid] = [w for w, _ in team_word_counts[tid].most_common(5)]
        team_top_files[tid] = [fn for fn, _ in team_file_counts[tid].most_common(10)]

    # 3. Three Parallel Code Partitions over exact same module_ids
    # Reality 1: Folders (Intended)
    p_folders: dict[str, str] = {
        m: _folder_group_of(m, module_globs.get(m), files_by_mod.get(m))
        for m in module_ids
    }

    # Reality 2: Imports (Physical) — Louvain on weighted undirected static import graph
    imp_graph = nx.Graph()
    for m in module_ids:
        imp_graph.add_node(m)
    static_pair_weight: Counter[tuple[str, str]] = Counter()
    fan_in: Counter[str] = Counter()
    fan_out: Counter[str] = Counter()
    incoming_by_mod: dict[str, Counter[str]] = defaultdict(Counter)

    for e in static_edges:
        src, dst = e.get("from", ""), e.get("to", "")
        w = float(e.get("weight", 1.0))
        if src == dst or src not in module_names or dst not in module_names:
            continue
        if src == "unassigned" or dst == "unassigned":
            continue
        fan_in[dst] += 1
        fan_out[src] += 1
        incoming_by_mod[dst][src] += w
        pk = (src, dst) if src < dst else (dst, src)
        static_pair_weight[pk] += w

    for (u, v), w in sorted(static_pair_weight.items()):
        imp_graph.add_edge(u, v, weight=w)

    p_imports: dict[str, str] = {}
    if imp_graph.number_of_nodes() > 0:
        imp_comms = nx.community.louvain_communities(imp_graph, weight="weight", seed=LOUVAIN_SEED)
        imp_sorted = sorted((sorted(c) for c in imp_comms), key=lambda c: (-len(c), c[0]))
        for ci, members in enumerate(imp_sorted, start=1):
            cid = f"cluster_{ci:02d}"
            for m in members:
                p_imports[m] = cid

    # Reality 3: Teams (Social) — dominant Implicit Team (> 50%) or CONTESTED
    p_teams: dict[str, str] = {}
    node_team_dist: dict[str, list[dict[str, Any]]] = {}
    node_eff_teams: dict[str, float] = {}
    node_bus_factor: dict[str, int] = {}
    node_collision_score: dict[str, float] = {}

    for m in module_ids:
        t_weights: Counter[str] = Counter()
        for dev_id, w in mod_dev_weight[m].items():
            tid = dev_to_team.get(dev_id)
            if tid:
                t_weights[tid] += w
        tot_t = sum(t_weights.values())
        if tot_t > 0:
            dist = [
                {"team_id": tid, "share": round(w / tot_t, 4)}
                for tid, w in sorted(t_weights.items(), key=lambda kv: (-kv[1], kv[0]))
            ]
            top_share = dist[0]["share"]
            dom = dist[0]["team_id"] if top_share > 0.50 else "CONTESTED"
            neff = round(_shannon_effective_teams([d["share"] for d in dist]), 2)
        else:
            dist = []
            dom = "UNOWNED"
            neff = 0.0

        p_teams[m] = dom
        node_team_dist[m] = dist
        node_eff_teams[m] = neff

        # Bus factor = minimum number of developers accounting for > 50% of weighted commits
        dev_ws = sorted(mod_dev_weight[m].values(), reverse=True)
        tot_dev = sum(dev_ws)
        bf = 0
        acc = 0.0
        for dw in dev_ws:
            acc += dw
            bf += 1
            if tot_dev > 0 and acc / tot_dev > 0.50:
                break
        node_bus_factor[m] = bf

        # Detector 1 score: CollisionScore(m) = N_eff(m) * log(1 + WeightedCommits) * log(1 + FanIn)
        wc = mod_weighted_commits.get(m, 0.0)
        fi = fan_in.get(m, 0)
        cscore = neff * math.log(1.0 + wc) * math.log(1.0 + max(1, fi))
        node_collision_score[m] = round(cscore, 2)

    # Global Alignment Scores (ARI)
    # For ARI with teams, only include modules that have team activity so unowned modules don't skew Conway ARI
    owned_mods = {m for m in module_ids if p_teams.get(m) != "UNOWNED"}
    ari_folder_import = adjusted_rand_index(p_folders, p_imports)
    ari_import_team = adjusted_rand_index(
        {m: p_imports[m] for m in owned_mods},
        {m: p_teams[m] for m in owned_mods},
    ) if len(owned_mods) >= 2 else 0.0
    ari_folder_team = adjusted_rand_index(
        {m: p_folders[m] for m in owned_mods},
        {m: p_teams[m] for m in owned_mods},
    ) if len(owned_mods) >= 2 else 0.0

    # 4. Pre-compute 3 Deterministic Layouts
    folder_groups: dict[str, list[str]] = defaultdict(list)
    import_groups: dict[str, list[str]] = defaultdict(list)
    team_groups: dict[str, list[str]] = defaultdict(list)
    contested_ring: list[str] = []

    for m in module_ids:
        folder_groups[p_folders[m]].append(m)
        import_groups[p_imports.get(m, "cluster_01")].append(m)
        if p_teams[m] == "CONTESTED" or node_eff_teams[m] >= 2.2:
            contested_ring.append(m)
        else:
            team_groups[p_teams[m]].append(m)

    pos_folders, boxes_folders = _pack_groups_grid(folder_groups)
    pos_imports, boxes_imports = _pack_groups_grid(import_groups)
    pos_teams, boxes_teams = _pack_groups_grid(team_groups, center_ring_nodes=contested_ring)

    # Rename team boxes to team labels (updated again after AI naming if used)
    team_label_map = {t["team_id"]: t["label"] for t in implicit_teams}
    team_color_map = {t["team_id"]: t["color"] for t in implicit_teams}
    for b in boxes_teams:
        if b["id"] in team_label_map:
            b["label"] = team_label_map[b["id"]]
            b["color"] = team_color_map[b["id"]]

    # 5. Four Socio-Technical Detectors

    # Detector 1: Hot collision files per module & top collision zones
    hot_files_by_mod: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f, dw in file_dev_weight.items():
        m = file_to_module.get(f)
        if not m or m not in module_names:
            continue
        ftw: Counter[str] = Counter()
        for dev_id, w in dw.items():
            tid = dev_to_team.get(dev_id)
            if tid:
                ftw[tid] += w
        tot_ftw = sum(ftw.values())
        if tot_ftw <= 0:
            continue
        f_neff = round(_shannon_effective_teams([v / tot_ftw for v in ftw.values()]), 2)
        if f_neff >= 1.5 and file_commits[f] >= 2:
            hot_files_by_mod[m].append({
                "path": f,
                "effective_teams": f_neff,
                "commits_12mo": file_commits[f],
            })
    for m in hot_files_by_mod:
        hot_files_by_mod[m].sort(key=lambda x: (-x["effective_teams"], -x["commits_12mo"], x["path"]))
        hot_files_by_mod[m] = hot_files_by_mod[m][:5]

    collision_zones = [
        {
            "module_id": m,
            "module_name": module_names[m],
            "effective_teams": node_eff_teams[m],
            "commits_12mo": mod_commits[m],
            "fan_in": fan_in[m],
            "collision_score": node_collision_score[m],
            "dominant_team_id": p_teams[m],
            "team_distribution": node_team_dist[m],
            "hot_collision_files": hot_files_by_mod.get(m, []),
        }
        for m in module_ids
        if node_eff_teams[m] >= 2.0 and mod_commits[m] >= 3
    ]
    collision_zones.sort(key=lambda x: (-x["collision_score"], -x["effective_teams"], x["module_id"]))

    # Detector 2: Hidden Contracts (temporal coupling with ZERO static imports)
    hidden_contracts: list[dict[str, Any]] = []
    co_change_edges: list[dict[str, Any]] = []
    for (ma, mb), shared_cnt in sorted(mod_pair_commits.items(), key=lambda kv: (-kv[1], kv[0])):
        denom = min(mod_commits[ma], mod_commits[mb])
        ratio = round(shared_cnt / denom, 4) if denom > 0 else 0.0
        static_w = int(static_pair_weight.get((ma, mb), 0))
        if shared_cnt >= 3:
            co_change_edges.append({
                "source": ma,
                "target": mb,
                "co_change_commits": shared_cnt,
                "coupling_ratio": ratio,
                "static_imports": static_w,
            })
        if static_w == 0 and shared_cnt >= HIDDEN_CONTRACT_MIN_COCHANGES and ratio >= HIDDEN_CONTRACT_MIN_RATIO:
            # Collect exact file pairs between ma and mb
            ev_pairs = []
            for (fa, fb), commits_list in file_pair_commits.items():
                fma, fmb = file_to_module.get(fa), file_to_module.get(fb)
                if {fma, fmb} == {ma, mb}:
                    a_file, b_file = (fa, fb) if fma == ma else (fb, fa)
                    ev_pairs.append({
                        "file_a": a_file,
                        "file_b": b_file,
                        "co_changes": len(commits_list),
                        "sample_commits": commits_list[:5],
                    })
            ev_pairs.sort(key=lambda x: (-x["co_changes"], x["file_a"], x["file_b"]))
            hidden_contracts.append({
                "source_module": ma,
                "target_module": mb,
                "static_imports": 0,
                "co_change_commits": shared_cnt,
                "coupling_ratio": ratio,
                "evidence_pairs": ev_pairs[:5],
            })
    hidden_contracts.sort(key=lambda x: (-x["coupling_ratio"], -x["co_change_commits"], x["source_module"]))

    # Detector 3: Misplaced Modules (Cross-Reality Orphans)
    # Determine dominant team per folder group
    folder_team_weight: dict[str, Counter[str]] = defaultdict(Counter)
    for m in module_ids:
        fg = p_folders[m]
        for entry in node_team_dist[m]:
            folder_team_weight[fg][entry["team_id"]] += entry["share"] * mod_weighted_commits[m]
    folder_owner_team: dict[str, str] = {
        fg: cnt.most_common(1)[0][0] for fg, cnt in folder_team_weight.items() if cnt
    }

    misplaced_modules: list[dict[str, Any]] = []
    for m in module_ids:
        home_folder = p_folders[m]
        inc = incoming_by_mod.get(m)
        if not inc:
            continue
        inc_by_folder: Counter[str] = Counter()
        for src_m, w in inc.items():
            inc_by_folder[p_folders.get(src_m, src_m)] += w
        tot_inc = sum(inc_by_folder.values())
        if tot_inc <= 0:
            continue
        top_inc_folder, top_inc_w = inc_by_folder.most_common(1)[0]
        inc_share = top_inc_w / tot_inc
        if top_inc_folder == home_folder or inc_share <= MISPLACED_THRESHOLD:
            continue

        target_team = folder_owner_team.get(top_inc_folder)
        if not target_team:
            continue
        team_share_in_m = next((d["share"] for d in node_team_dist[m] if d["team_id"] == target_team), 0.0)
        if team_share_in_m > MISPLACED_THRESHOLD:
            misplaced_modules.append({
                "module_id": m,
                "module_name": module_names[m],
                "current_folder": home_folder,
                "suggested_folder": top_inc_folder,
                "incoming_import_share": round(inc_share, 4),
                "target_team_id": target_team,
                "target_team_share": round(team_share_in_m, 4),
            })
    misplaced_modules.sort(key=lambda x: (-(x["incoming_import_share"] + x["target_team_share"]), x["module_id"]))

    # Detector 4: Critical Knowledge Silos (Core Bus Factor = 1 / Abandoned Core)
    # Top 15% of Fan-In AND active churn
    fan_in_vals = sorted((fan_in[m] for m in module_ids), reverse=True)
    top_idx = max(0, min(len(fan_in_vals) - 1, math.ceil(len(fan_in_vals) * SILO_FANIN_TOP_FRACTION) - 1)) if fan_in_vals else 0
    fan_in_cutoff = max(1, fan_in_vals[top_idx]) if fan_in_vals else 1

    knowledge_silos: list[dict[str, Any]] = []
    silo_mod_ids: set[str] = set()
    for m in module_ids:
        if fan_in[m] < fan_in_cutoff or mod_commits[m] < 2:
            continue
        dev_ws = mod_dev_weight[m].most_common()
        if not dev_ws:
            continue
        tot_w = sum(w for _, w in dev_ws)
        top_dev, top_w = dev_ws[0]
        top_share = top_w / tot_w if tot_w > 0 else 0.0
        inactive_days = max(0, int((ref_timestamp - dev_last_ts.get(top_dev, 0)) / 86400))
        abandoned = inactive_days >= ABANDONED_DAYS
        is_bf1 = top_share > SILO_DOMINANCE_THRESHOLD

        if is_bf1 or abandoned:
            pct = int(round(top_share * 100))
            if abandoned:
                months = max(1, round(inactive_days / 30))
                report = f"{pct}% of commits authored by 1 contributor (inactive for {months} months)"
            else:
                report = f"{pct}% of weighted commits authored by 1 contributor (Bus Factor = 1)"
            silo_mod_ids.add(m)
            knowledge_silos.append({
                "module_id": m,
                "module_name": module_names[m],
                "fan_in": fan_in[m],
                "commits_12mo": mod_commits[m],
                "bus_factor": node_bus_factor[m],
                "primary_author_share": round(top_share, 4),
                "abandoned_core": abandoned,
                "inactive_days": inactive_days if abandoned else 0,
                "privacy_safe_summary": report,
            })
    knowledge_silos.sort(key=lambda x: (-int(x["abandoned_core"]), -x["fan_in"], -x["primary_author_share"], x["module_id"]))

    # Assemble Top 5 Priority Socio-Technical Findings across all 4 detectors
    top_findings: list[dict[str, Any]] = []
    for cz in collision_zones[:3]:
        top_findings.append({
            "id": f"collision:{cz['module_id']}",
            "kind": "collision_zone",
            "severity": cz["collision_score"],
            "module_id": cz["module_id"],
            "title": f"Conway Collision Zone: {cz['module_name']}",
            "summary": f"{cz['effective_teams']} effective teams colliding ({cz['commits_12mo']} commits, fan-in {cz['fan_in']})",
            "explanation": (
                f"{cz['effective_teams']} distinct squads are simultaneously modifying {cz['module_name']} "
                f"({cz['commits_12mo']} commits in the last {window_days} days), creating merge contention and blurred ownership."
            ),
            "fix": f"Extract vertical-specific logic out of {cz['module_name']} and assign a thin core interface to one owning squad.",
        })
    for hc in hidden_contracts[:2]:
        pct = int(round(hc["coupling_ratio"] * 100))
        top_findings.append({
            "id": f"contract:{hc['source_module']}:{hc['target_module']}",
            "kind": "hidden_contract",
            "severity": round(hc["coupling_ratio"] * hc["co_change_commits"] * 2.0, 2),
            "source_module": hc["source_module"],
            "target_module": hc["target_module"],
            "title": f"Hidden Contract: {module_names.get(hc['source_module'], hc['source_module'])} ↔ {module_names.get(hc['target_module'], hc['target_module'])}",
            "summary": f"{pct}% co-change coupling across {hc['co_change_commits']} commits with 0 static imports",
            "explanation": (
                f"{hc['source_module']} and {hc['target_module']} have zero static imports yet changed together in "
                f"{hc['co_change_commits']} commits ({pct}% coupling), signaling duplicated rules or an implicit wire contract."
            ),
            "fix": "Publish a shared typed contract or schema package owned by the upstream squad to make the dependency explicit.",
        })
    for mm in misplaced_modules[:2]:
        top_findings.append({
            "id": f"misplaced:{mm['module_id']}",
            "kind": "misplaced_module",
            "severity": round((mm["incoming_import_share"] + mm["target_team_share"]) * 10.0, 2),
            "module_id": mm["module_id"],
            "title": f"Misplaced Module: {mm['module_name']}",
            "summary": (
                f"Lives in {mm['current_folder']}/, but {int(round(mm['incoming_import_share']*100))}% of imports & "
                f"{int(round(mm['target_team_share']*100))}% of commits belong to {mm['suggested_folder']}/"
            ),
            "explanation": (
                f"{mm['module_name']} sits inside {mm['current_folder']}/ as a post-merger leftover, even though both its "
                f"runtime consumers and owning engineers live in {mm['suggested_folder']}/."
            ),
            "fix": f"Move {mm['module_name']} from {mm['current_folder']}/ into {mm['suggested_folder']}/ to eliminate cross-vertical leaks.",
        })
    for ks in knowledge_silos[:2]:
        top_findings.append({
            "id": f"silo:{ks['module_id']}",
            "kind": "knowledge_silo",
            "severity": round(ks["fan_in"] * (2.0 if ks["abandoned_core"] else 1.2), 2),
            "module_id": ks["module_id"],
            "title": f"Critical Knowledge Silo: {ks['module_name']}",
            "summary": f"Fan-in {ks['fan_in']} · {ks['privacy_safe_summary']}",
            "explanation": (
                f"{ks['module_name']} is high-blast-radius infrastructure (fan-in {ks['fan_in']}), yet "
                f"{ks['privacy_safe_summary'].lower()}, creating acute delivery risk."
            ),
            "fix": f"Pair a secondary squad reviewer on the next 3 PRs touching {ks['module_name']} and document its public contract.",
        })
    top_findings.sort(key=lambda x: (-x["severity"], x["id"]))
    top_findings = top_findings[:5]

    # Bounded AI naming & synthesis (single cached call, safe fallback if unavailable)
    ai_used = _apply_bounded_ai_labels(llm, implicit_teams, team_keywords, team_top_files, top_findings)
    if ai_used:
        updated_labels = {t["team_id"]: t["label"] for t in implicit_teams}
        for b in boxes_teams:
            if b["id"] in updated_labels:
                b["label"] = updated_labels[b["id"]]

    # Assemble frozen `nodes` list
    nodes: list[dict[str, Any]] = []
    for m in module_ids:
        nodes.append({
            "module_id": m,
            "name": module_names[m],
            "kloc": round(module_kloc.get(m, 0.0), 2),
            "fan_in": fan_in[m],
            "fan_out": fan_out[m],
            "commits_12mo": mod_commits[m],
            "folder_group": p_folders[m],
            "import_cluster": p_imports.get(m, "cluster_01"),
            "dominant_team_id": p_teams[m],
            "effective_teams": node_eff_teams[m],
            "bus_factor": node_bus_factor[m],
            "is_knowledge_silo": m in silo_mod_ids,
            "is_misplaced": any(mm["module_id"] == m for mm in misplaced_modules),
            "collision_score": node_collision_score[m],
            "codeowners": codeowners.get(m, []),
            "team_distribution": node_team_dist[m],
            "layouts": {
                "folders": pos_folders.get(m, {"x": 500.0, "y": 320.0}),
                "imports": pos_imports.get(m, {"x": 500.0, "y": 320.0}),
                "teams": pos_teams.get(m, {"x": 500.0, "y": 320.0}),
            },
            "hot_collision_files": hot_files_by_mod.get(m, []),
        })

    # Module-level static edges (for rendering in Folders/Imports/Teams modes)
    norm_static_edges = [
        {"source": e["from"], "target": e["to"], "weight": round(float(e.get("weight", 1.0)), 2)}
        for e in static_edges
        if e.get("from") in module_names
        and e.get("to") in module_names
        and e.get("from") != e.get("to")
        and e.get("from") != "unassigned"
        and e.get("to") != "unassigned"
    ]

    return {
        "alignment_metrics": {
            "folder_vs_import_ari": ari_folder_import,
            "import_vs_team_ari": ari_import_team,
            "folder_vs_team_ari": ari_folder_team,
            "analyzed_commits": hygiene["analyzed_commits"],
            "filtered_mega_commits": hygiene["filtered_mega_commits"],
            "filtered_bots": hygiene["filtered_bots"],
            "window_days": window_days,
            "ai_labeled": ai_used,
            "privacy_mode": "gdpr_hashed_squad_aggregated",
        },
        "implicit_teams": implicit_teams,
        "nodes": nodes,
        "static_edges": norm_static_edges,
        "co_change_edges": co_change_edges[:250],
        "hidden_contracts": hidden_contracts,
        "collision_zones": collision_zones[:15],
        "misplaced_modules": misplaced_modules[:15],
        "knowledge_silos": knowledge_silos[:15],
        "top_findings": top_findings,
        "groups": {
            "folders": boxes_folders,
            "imports": boxes_imports,
            "teams": boxes_teams,
        },
    }


def _fmt_utc_date(ts: int) -> str:
    import datetime as dt

    return dt.datetime.fromtimestamp(ts, dt.UTC).strftime("%Y-%m-%d")

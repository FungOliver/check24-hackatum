"""Unit & integration tests for the Teams View (Three-Reality X-Ray) engine."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from radar.teams_xray import (
    RawCommit,
    adjusted_rand_index,
    compute_teams_xray,
    extract_git_commits,
    filter_and_clean_commits,
    is_bot_author,
    is_non_source_path,
    normalize_authors,
    time_decay_weight,
)

NOW = 1_760_000_000  # deterministic reference timestamp


def test_five_noise_filters_and_gdpr_hashing(tmp_path: Path):
    # .mailmap collapses alias@old.de -> m.mueller@check24.de
    (tmp_path / ".mailmap").write_text("Max Mueller <m.mueller@check24.de> <alias@old.de>\n")

    raw = [
        # Mega-commit (>40 files) -> must be dropped
        RawCommit("mega1", NOW - 86400, "Max Mueller", "m.mueller@check24.de", "prettier sweep", tuple(f"src/f{i}.ts" for i in range(45))),
        # Bot commits -> must be dropped
        RawCommit("bot1", NOW - 86400, "renovate[bot]", "renovate@bots.io", "bump deps", ("src/a.ts",)),
        RawCommit("bot2", NOW - 86400, "Jenkins CI", "ci@check24.de", "release", ("src/a.ts",)),
        # Non-source only commit -> must be dropped
        RawCommit("lock1", NOW - 86400, "Max Mueller", "m.mueller@check24.de", "lockfile", ("package-lock.json", "img/logo.png", "foo.snap")),
        # Valid commits with duplicate identities (same person across 3 emails/mailmap)
        RawCommit("c1", NOW, "Max Mueller", "m.mueller@check24.de", "feat checkout", ("src/a.ts", "yarn.lock")),
        RawCommit("c2", NOW - 90 * 86400, "Max Mueller", "max.mueller@gmail.com", "fix checkout", ("src/a.ts",)),
        RawCommit("c3", NOW - 180 * 86400, "M. Mueller", "alias@old.de", "refactor checkout", ("src/b.ts",)),
    ]

    clean, stats = filter_and_clean_commits(raw, NOW, repo=tmp_path)
    assert stats["filtered_mega_commits"] == 1
    assert stats["filtered_bots"] == 2
    assert stats["analyzed_commits"] == 3
    assert len(clean) == 3

    # Lockfile stripped from c1
    assert clean[0].files == ("src/a.ts",)

    # All 3 valid commits collapse to the exact same GDPR-hashed dev_id
    dev_ids = {c.dev_id for c in clean}
    assert len(dev_ids) == 1
    did = next(iter(dev_ids))
    assert did.startswith("dev_") and len(did) == 12
    assert "mueller" not in did.lower()

    # Exponential 90-day half-life decay: 0d -> 1.0, 90d -> 0.5, 180d -> 0.25
    assert abs(clean[0].weight - 1.0) < 1e-6
    assert abs(clean[1].weight - 0.5) < 1e-6
    assert abs(clean[2].weight - 0.25) < 1e-6

    assert is_bot_author("dependabot[bot]", "x@y.com")
    assert not is_bot_author("Robert Schmidt", "r.schmidt@check24.de")
    assert is_non_source_path("apps/web/package-lock.json")
    assert is_non_source_path("proto/api.pb.go")
    assert not is_non_source_path("verticals/flights/src/tax/vatCalc.ts")
    assert abs(time_decay_weight(90.0) - 0.5) < 1e-9


def test_adjusted_rand_index():
    p1 = {"a": "1", "b": "1", "c": "2", "d": "2"}
    p2 = {"a": "x", "b": "x", "c": "y", "d": "y"}
    assert adjusted_rand_index(p1, p2) == 1.0

    p3 = {"a": "1", "b": "2", "c": "1", "d": "2"}
    assert adjusted_rand_index(p1, p3) == 0.0


def test_full_three_reality_engine_and_all_four_detectors():
    modules = [
        {"uid": "flights", "name": "Flights", "globs": ["verticals/flights/**"], "kloc": 15.0},
        {"uid": "hotels", "name": "Hotels", "globs": ["verticals/hotels/**"], "kloc": 12.0},
        {"uid": "billing", "name": "Billing", "globs": ["verticals/billing/**"], "kloc": 14.0},
        {"uid": "orphan", "name": "Billing Orphan", "globs": ["verticals/flights/legacy-bill/**"], "kloc": 4.0},
        {"uid": "shared_checkout", "name": "Shared Checkout", "globs": ["packages/shared-checkout/**"], "kloc": 10.0},
        {"uid": "core_auth", "name": "Core Auth", "globs": ["packages/core-auth/**"], "kloc": 8.0},
    ]
    file_to_module = {
        "verticals/flights/src/tax/vatCalc.ts": "flights",
        "verticals/hotels/src/pricing/taxHelper.ts": "hotels",
        "verticals/billing/src/invoice.ts": "billing",
        "verticals/flights/legacy-bill/sepa.ts": "orphan",
        "packages/shared-checkout/src/validators/price.ts": "shared_checkout",
        "packages/core-auth/src/token.ts": "core_auth",
    }
    # Static edges:
    # - flights <-> hotels has ZERO static imports (so co-changes become a Hidden Contract!)
    # - billing imports orphan heavily (>70% incoming imports to orphan come from billing's folder)
    # - core_auth has highest fan-in (top 15%)
    static_edges = [
        {"from": "billing", "to": "orphan", "weight": 20},
        {"from": "flights", "to": "core_auth", "weight": 15},
        {"from": "hotels", "to": "core_auth", "weight": 12},
        {"from": "billing", "to": "core_auth", "weight": 18},
        {"from": "shared_checkout", "to": "core_auth", "weight": 10},
        {"from": "flights", "to": "shared_checkout", "weight": 5},
        {"from": "hotels", "to": "shared_checkout", "weight": 5},
        {"from": "billing", "to": "shared_checkout", "weight": 5},
    ]

    raw_commits: list[RawCommit] = []
    cid = 0

    def add_c(days_ago: int, name: str, email: str, subj: str, files: tuple[str, ...]):
        nonlocal cid
        cid += 1
        raw_commits.append(RawCommit(f"sha{cid:04d}abcdef", NOW - days_ago * 86400, name, email, subj, files))

    # Squad 1: Travel (Alice & Bob) working on flights + hotels (with 6 co-change commits -> Hidden Contract!)
    for i in range(6):
        add_c(i * 5, "Alice Travel", "alice@check24.de", f"Fix DE VAT rounding #{i}", (
            "verticals/flights/src/tax/vatCalc.ts",
            "verticals/hotels/src/pricing/taxHelper.ts",
        ))
    for i in range(4):
        add_c(i * 6 + 2, "Bob Travel", "bob@check24.de", "Update flight pricing", ("verticals/flights/src/tax/vatCalc.ts",))
        add_c(i * 6 + 3, "Bob Travel", "bob@check24.de", "Update hotel tax", ("verticals/hotels/src/pricing/taxHelper.ts",))

    # Squad 2: Billing (Clara & David) working on billing + orphan (making orphan a Misplaced Module!)
    for i in range(6):
        add_c(i * 4, "Clara Billing", "clara@check24.de", "SEPA invoice flow", (
            "verticals/billing/src/invoice.ts",
            "verticals/flights/legacy-bill/sepa.ts",
        ))
        add_c(i * 4 + 1, "David Billing", "david@check24.de", "SEPA validator", (
            "verticals/billing/src/invoice.ts",
            "verticals/flights/legacy-bill/sepa.ts",
        ))

    # Squad 3: Platform (Eva & Frank) working on shared_checkout + all 3 squads collide in shared_checkout!
    for i in range(5):
        add_c(i * 5, "Eva Platform", "eva@check24.de", "Shared price validator", ("packages/shared-checkout/src/validators/price.ts",))
        add_c(i * 5 + 1, "Frank Platform", "frank@check24.de", "Shared checkout config", ("packages/shared-checkout/src/validators/price.ts",))
        add_c(i * 5 + 2, "Alice Travel", "alice@check24.de", "Travel checkout hook", ("packages/shared-checkout/src/validators/price.ts",))
        add_c(i * 5 + 3, "Clara Billing", "clara@check24.de", "Billing checkout hook", ("packages/shared-checkout/src/validators/price.ts",))

    # Departed sole author (210 days inactive) on core_auth -> Critical Knowledge Silo (Abandoned Core + BF=1)
    for i in range(5):
        add_c(210 + i * 3, "Legacy Guru", "guru@check24.de", "Core auth token signing", ("packages/core-auth/src/token.ts",))

    res1 = compute_teams_xray(
        modules=modules,
        file_to_module=file_to_module,
        static_edges=static_edges,
        raw_commits=raw_commits,
        ref_timestamp=NOW,
    )
    res2 = compute_teams_xray(
        modules=modules,
        file_to_module=file_to_module,
        static_edges=static_edges,
        raw_commits=raw_commits,
        ref_timestamp=NOW,
    )

    # 100% deterministic across runs
    assert res1 == res2

    # GDPR Privacy guarantee: no raw developer names or emails anywhere in serialized JSON
    blob = json.dumps(res1).lower()
    for forbidden in ("alice", "bob", "clara", "david", "eva", "frank", "guru", "@check24.de"):
        assert forbidden not in blob

    # Schema contract checks
    assert "alignment_metrics" in res1
    assert 0.0 <= res1["alignment_metrics"]["folder_vs_import_ari"] <= 1.0
    assert 0.0 <= res1["alignment_metrics"]["import_vs_team_ari"] <= 1.0
    assert len(res1["implicit_teams"]) >= 3
    assert len(res1["nodes"]) == len(modules)
    for n in res1["nodes"]:
        assert set(n["layouts"].keys()) == {"folders", "imports", "teams"}

    # Detector 1: Collision Zone on shared_checkout
    cz_ids = [c["module_id"] for c in res1["collision_zones"]]
    assert "shared_checkout" in cz_ids
    sc_node = next(n for n in res1["nodes"] if n["module_id"] == "shared_checkout")
    assert sc_node["effective_teams"] >= 2.5
    assert len(sc_node["hot_collision_files"]) >= 1

    # Detector 2: Hidden Contract between flights and hotels
    hc_pairs = {(h["source_module"], h["target_module"]) for h in res1["hidden_contracts"]}
    assert ("flights", "hotels") in hc_pairs
    fh = next(h for h in res1["hidden_contracts"] if h["source_module"] == "flights" and h["target_module"] == "hotels")
    assert fh["static_imports"] == 0
    assert fh["co_change_commits"] == 6
    assert fh["coupling_ratio"] >= 0.40
    assert len(fh["evidence_pairs"]) >= 1
    assert len(fh["evidence_pairs"][0]["sample_commits"]) >= 1

    # Detector 3: Misplaced Module on orphan (lives in verticals/flights, imported & edited by Billing Squad)
    mm_ids = [m["module_id"] for m in res1["misplaced_modules"]]
    assert "orphan" in mm_ids
    mm = next(m for m in res1["misplaced_modules"] if m["module_id"] == "orphan")
    assert mm["current_folder"] == "verticals/flights"
    assert mm["suggested_folder"] == "verticals/billing"

    # Detector 4: Knowledge Silo (Abandoned Core) on core_auth
    silo_ids = [s["module_id"] for s in res1["knowledge_silos"]]
    assert "core_auth" in silo_ids
    ca_silo = next(s for s in res1["knowledge_silos"] if s["module_id"] == "core_auth")
    assert ca_silo["abandoned_core"] is True
    assert "inactive for" in ca_silo["privacy_safe_summary"]


def test_real_git_extraction(tmp_path: Path):
    """End-to-end check of single-pass git log extraction on a real temporary git repository."""
    repo = tmp_path / "demo"
    repo.mkdir()

    def run_git(*args: str, env=None):
        subprocess.run(
            ["git", "-C", str(repo), "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
            check=True,
            capture_output=True,
            env=env,
        )

    run_git("init", "-q")
    run_git("config", "user.name", "Engineer One")
    run_git("config", "user.email", "eng1@example.com")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x = 1\n")
    run_git("add", ".")
    run_git("commit", "-q", "-m", "Initial commit")

    (repo / "src" / "a.py").write_text("x = 2\n")
    (repo / "src" / "b.py").write_text("y = 3\n")
    run_git("add", ".")
    run_git("commit", "-q", "-m", "Add b.py")

    commits, ref_ts = extract_git_commits(repo, rev="HEAD", window_days=365)
    assert ref_ts > 0
    assert len(commits) == 2
    assert set(commits[0].files) == {"src/a.py", "src/b.py"}
    assert commits[0].subject == "Add b.py"


def test_llm_model_selection():
    from radar.llm import AVAILABLE_MODELS, Llm

    llm = Llm(offline=True)
    assert [m["label"] for m in AVAILABLE_MODELS] == ["Haiku", "Sonnet", "Opus"]
    assert llm.set_model("haiku") == "claude-haiku-5-5"
    assert llm.stats()["model"] == "claude-haiku-5-5"
    assert llm.set_model("claude-sonnet-5-5") == "claude-sonnet-5-5"
    assert llm.set_model("opus") == "claude-opus-5-5"
    try:
        llm.set_model("unknown-model")
        assert False, "expected ValueError"
    except ValueError:
        pass

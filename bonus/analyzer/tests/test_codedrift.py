"""Offline unit and end-to-end synthetic repository tests for codedrift."""

from __future__ import annotations

import filecmp
import math
import os
import subprocess
from pathlib import Path

from codedrift.config import BoundaryRule, ModuleRule, RepoConfig
from codedrift.hotspots import _hypergeom_p_ge
from codedrift.judge import (
    SYSTEM_DRIFT,
    SYSTEM_VERDICT,
    Claim,
    SnapshotExcerpt,
    verify_claim,
    verify_commits,
)
from codedrift.pipeline import run_bonus_analysis
from codedrift.report import write_outputs
from codedrift.snapshot import detect_ai


def _git(repo: Path, *args: str, date: str | None = None, author_name: str = "Alice", author_email: str = "alice@example.com") -> str:
    env = os.environ.copy()
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    env["GIT_AUTHOR_NAME"] = author_name
    env["GIT_AUTHOR_EMAIL"] = author_email
    env["GIT_COMMITTER_NAME"] = author_name
    env["GIT_COMMITTER_EMAIL"] = author_email
    res = subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def _write_files(repo: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)


def _complex_java(pkg: str, cls: str, imports: list[str], branches: int, extra_field: str = "") -> str:
    imp_lines = "\n".join(f"import {i};" for i in imports)
    ifs = "\n        ".join(f"if (x == {k}) {{ total += {k}; }}" for k in range(branches))
    return (
        f"package {pkg};\n\n"
        f"{imp_lines}\n\n"
        f"public class {cls} {{\n"
        f"    {extra_field}\n"
        f"    public int compute(int x) {{\n"
        f"        int total = 0;\n"
        f"        {ifs}\n"
        f"        return total;\n"
        f"    }}\n"
        f"}}\n"
    )


def _build_synthetic_repo(root: Path) -> tuple[Path, RepoConfig]:
    repo = root / "synth"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], capture_output=True, check=True)

    # Initial pre-March-2025 architecture (2024-06-01):
    # - core: foundation module
    # - alpha <-> beta: mutual cycle + alpha reaches into beta.service (boundary violation!)
    # - gamma: has RefactorTarget.java (complex hotspot before cutoff)
    # - delta: has LegacyHotspot.java (will be renamed after cutoff -> persisting, NOT emerging!)
    _write_files(
        repo,
        {
            "src/main/java/app/core/api/CoreApi.java": "package app.core.api;\npublic class CoreApi { public int ok() { return 1; } }\n",
            "src/main/java/app/alpha/api/AlphaApi.java": "package app.alpha.api;\nimport app.core.api.CoreApi;\npublic class AlphaApi { CoreApi c; }\n",
            "src/main/java/app/alpha/service/AlphaSvc.java": _complex_java(
                "app.alpha.service",
                "AlphaSvc",
                ["app.core.api.CoreApi", "app.beta.api.BetaApi", "app.beta.service.BetaInternal", "app.beta.service.BetaHelper"],
                2,
                "CoreApi c; BetaApi b; BetaInternal bi; BetaHelper bh;",
            ),
            "src/main/java/app/beta/api/BetaApi.java": "package app.beta.api;\nimport app.core.api.CoreApi;\npublic class BetaApi { CoreApi c; }\n",
            "src/main/java/app/beta/service/BetaInternal.java": _complex_java(
                "app.beta.service",
                "BetaInternal",
                ["app.core.api.CoreApi", "app.alpha.api.AlphaApi"],
                2,
                "CoreApi c; AlphaApi a;",
            ),
            "src/main/java/app/beta/service/BetaHelper.java": "package app.beta.service;\nimport app.core.api.CoreApi;\npublic class BetaHelper { CoreApi c; }\n",
            "src/main/java/app/gamma/api/GammaApi.java": "package app.gamma.api;\nimport app.core.api.CoreApi;\npublic class GammaApi { CoreApi c; }\n",
            "src/main/java/app/gamma/service/RefactorTarget.java": _complex_java(
                "app.gamma.service", "RefactorTarget", ["app.core.api.CoreApi"], 14, "CoreApi c;"
            ),
            "src/main/java/app/delta/api/DeltaApi.java": "package app.delta.api;\nimport app.core.api.CoreApi;\npublic class DeltaApi { CoreApi c; }\n",
            "src/main/java/app/delta/service/LegacyHotspot.java": _complex_java(
                "app.delta.service", "LegacyHotspot", ["app.core.api.CoreApi"], 12, "CoreApi c;"
            ),
            "src/main/webapp/app/ui/view.ts": "export function render(x: boolean) { return x ? 1 : 0; }\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: initial architecture", date="2024-06-01T10:00:00Z")

    # Pre-March-2025 churn & bugfixes on RefactorTarget and LegacyHotspot (for hotspot ranking + back-test)
    for idx, day in enumerate(["2024-07-05", "2024-08-10", "2024-09-12", "2024-10-15", "2024-11-20", "2025-01-18"], 1):
        _write_files(
            repo,
            {
                "src/main/java/app/gamma/service/RefactorTarget.java": _complex_java(
                    "app.gamma.service", "RefactorTarget", ["app.core.api.CoreApi"], 14 + idx, "CoreApi c;"
                ),
                "src/main/java/app/delta/service/LegacyHotspot.java": _complex_java(
                    "app.delta.service", "LegacyHotspot", ["app.core.api.CoreApi"], 12 + idx, "CoreApi c;"
                ),
            },
        )
        msg = "fix: edge case in hotspot" if idx % 2 == 0 else "feat: extend hotspot rules"
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", msg, date=f"{day}T12:00:00Z")

    # ---------------- Post-March-2025 commits ----------------
    # 1. Healthy drift (2025-04-05): Break alpha <-> beta cycle and remove boundary violations into beta.service
    _write_files(
        repo,
        {
            "src/main/java/app/alpha/service/AlphaSvc.java": _complex_java(
                "app.alpha.service",
                "AlphaSvc",
                ["app.core.api.CoreApi", "app.beta.api.BetaApi"],
                2,
                "CoreApi c; BetaApi b;",
            ),
            "src/main/java/app/beta/service/BetaInternal.java": _complex_java(
                "app.beta.service",
                "BetaInternal",
                ["app.core.api.CoreApi"],
                2,
                "CoreApi c;",
            ),
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "refactor: break alpha-beta cycle and enforce boundary", date="2025-04-05T10:00:00Z")

    # 2. Risky drift (2025-05-10): New cycle gamma <-> delta + upward dependency core -> gamma
    _write_files(
        repo,
        {
            "src/main/java/app/gamma/service/GammaBridge.java": "package app.gamma.service;\nimport app.delta.api.DeltaApi;\npublic class GammaBridge { DeltaApi d; }\n",
            "src/main/java/app/delta/service/DeltaBridge.java": "package app.delta.service;\nimport app.gamma.api.GammaApi;\npublic class DeltaBridge { GammaApi g; }\n",
            "src/main/java/app/core/api/CoreApi.java": "package app.core.api;\nimport app.gamma.api.GammaApi;\npublic class CoreApi { GammaApi leak; public int ok() { return 1; } }\n",
        },
    )
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "-m",
        "feat: wire gamma and delta sync\n\nCo-authored-by: Claude <noreply@anthropic.com>",
        date="2025-05-10T10:00:00Z",
    )

    # 3. Neutral growth (2025-06-01): Clean new module epsilon depending only on core
    _write_files(
        repo,
        {
            "src/main/java/app/epsilon/api/EpsilonApi.java": "package app.epsilon.api;\nimport app.core.api.CoreApi;\npublic class EpsilonApi { CoreApi c; }\n",
            "src/main/java/app/epsilon/service/EpsilonSvc.java": "package app.epsilon.service;\nimport app.core.api.CoreApi;\npublic class EpsilonSvc { CoreApi c; }\n",
            "src/main/java/app/epsilon/domain/EpsilonModel.java": "package app.epsilon.domain;\npublic class EpsilonModel { int id; }\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat(epsilon): add clean reporting module", date="2025-06-01T10:00:00Z")

    # 4. Refactor RefactorTarget (2025-07-01): extract branching logic -> straight-line delegator (0 decision points)
    _write_files(
        repo,
        {
            "src/main/java/app/gamma/service/RefactorTarget.java": _complex_java(
                "app.gamma.service", "RefactorTarget", ["app.core.api.CoreApi"], 0, "CoreApi c;"
            ),
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "refactor: simplify RefactorTarget", date="2025-07-01T10:00:00Z")

    # 5. Rename LegacyHotspot -> RenamedHotspot and keep churning (with bugfixes -> back-test hit!)
    _git(
        repo,
        "mv",
        "src/main/java/app/delta/service/LegacyHotspot.java",
        "src/main/java/app/delta/service/RenamedHotspot.java",
    )
    _git(repo, "commit", "-m", "refactor: rename LegacyHotspot", date="2025-07-15T10:00:00Z")

    for idx, day in enumerate(["2025-08-01", "2025-08-12", "2025-09-02", "2025-09-20"], 1):
        _write_files(
            repo,
            {
                "src/main/java/app/delta/service/RenamedHotspot.java": _complex_java(
                    "app.delta.service", "RenamedHotspot", ["app.core.api.CoreApi"], 18 + idx, "CoreApi c;"
                ),
            },
        )
        _git(repo, "add", ".")
        _git(
            repo,
            "commit",
            "-m",
            "fix: handle renamed hotspot null input" if idx % 2 == 0 else "feat: update renamed hotspot",
            date=f"{day}T10:00:00Z",
        )

    # 6. Create brand-new emerging hotspot (2025-10-01 -> 2025-11-15) with AI-marked commits + 30d bugfix rework
    #    Plus a shared-file unmarked commit that also gets 30d rework check, and a decoy AI-feature commit.
    _write_files(
        repo,
        {
            "src/main/java/app/epsilon/service/AiEngine.java": _complex_java(
                "app.epsilon.service", "AiEngine", ["app.core.api.CoreApi"], 20, "CoreApi c;"
            ),
            "src/test/java/app/epsilon/AiEngineTest.java": "class AiEngineTest {}\n",
        },
    )
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "-m",
        "feat(epsilon): generate AiEngine",
        date="2025-10-01T10:00:00Z",
        author_name="copilot-swe-agent[bot]",
        author_email="copilot@github.com",
    )

    # Unmarked bugfix within 10 days by Bob -> triggers 30d bugfix rework & cross-author bugfix rework on the AI commit!
    _write_files(
        repo,
        {
            "src/main/java/app/epsilon/service/AiEngine.java": _complex_java(
                "app.epsilon.service", "AiEngine", ["app.core.api.CoreApi"], 21, "CoreApi c;"
            ),
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fix: patch AiEngine overflow", date="2025-10-10T10:00:00Z", author_name="Bob", author_email="bob@example.com")

    # Another AI commit on AiEngine (🤖 body marker) followed by clean unmarked feat
    _write_files(
        repo,
        {
            "src/main/java/app/epsilon/service/AiEngine.java": _complex_java(
                "app.epsilon.service", "AiEngine", ["app.core.api.CoreApi"], 22, "CoreApi c;"
            ),
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: extend AiEngine rules\n\n🤖 Generated with Claude Code", date="2025-11-01T10:00:00Z")

    # Decoy human commit mentioning "openai" and "gemini" in subject (must NOT be flagged as AI!)
    _write_files(
        repo,
        {
            "src/main/webapp/app/ui/view.ts": "export function render(x: boolean) { if (x) { return 2; } return 0; }\n",
        },
    )
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "-m",
        "feat(iris): upgrade openai and gemini client config",
        date="2025-11-20T10:00:00Z",
    )

    # Right-censored AI commit (only 10 days before HEAD=2026-01-15 -> must NOT be rework-eligible)
    _write_files(
        repo,
        {
            "src/main/java/app/epsilon/service/AiEngine.java": _complex_java(
                "app.epsilon.service", "AiEngine", ["app.core.api.CoreApi"], 23, "CoreApi c;"
            ),
        },
    )
    _git(repo, "add", ".")
    _git(
        repo,
        "commit",
        "-m",
        "feat: recent AiEngine update\n\nCo-authored-by: Cursor <cursoragent@cursor.sh>",
        date="2026-01-05T10:00:00Z",
    )

    # Final HEAD commit on 2026-01-15
    _write_files(
        repo,
        {
            "src/main/java/app/epsilon/service/AiEngine.java": _complex_java(
                "app.epsilon.service", "AiEngine", ["app.core.api.CoreApi"], 24, "CoreApi c;"
            ),
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fix: final AiEngine boundary check", date="2026-01-15T10:00:00Z", author_name="Bob", author_email="bob@example.com")

    cfg = RepoConfig(
        name="synth",
        url="https://github.com/example/synth",
        include=["src/main/java/**/*.java", "src/main/webapp/app/**/*.ts"],
        modules=[
            ModuleRule(side="server", pattern=r"^src/main/java/app/(?P<name>[^/]+)/(?:(?P<sub>[^/]+)/)?"),
            ModuleRule(side="client", pattern=r"^src/main/webapp/app/(?P<name>[^/]+)/(?:(?P<sub>[^/]+)/)?"),
        ],
        layers=["web", "service", "repository", "domain"],
        layers_side="server",
        boundary=BoundaryRule(
            public_packages=["api", "domain", "dto"],
            applies_to_side="server",
            require_package="api",
            exempt_modules=["core"],
        ),
        foundation=["server/core"],
    )
    return repo, cfg


def test_detect_ai_avoids_ai_feature_false_positives():
    assert detect_ai("Alice", "a@x.com", "Co-authored-by: Claude <noreply@anthropic.com>") == (True, "Claude", "trailer")
    assert detect_ai("copilot-swe-agent[bot]", "copilot@github.com", "") == (True, "Copilot", "author")
    assert detect_ai("Alice", "a@x.com", "🤖 Generated with Claude Code") == (True, "Claude", "body")
    # Decoy commit implementing AI features should NOT match
    assert detect_ai("Alice", "a@x.com", "Updated openai and gemini SDK models in iris module") == (False, None, None)


def test_end_to_end_synthetic_repo_and_determinism(tmp_path: Path):
    repo, cfg = _build_synthetic_repo(tmp_path)
    res = run_bonus_analysis(cfg, cutoff="2025-03-01", repo_dir=repo, log=lambda *_: None)

    kinds = {(e.polarity, e.kind, tuple(e.modules)) for e in res.drift_events}
    # Healthy drift: cycle broken + boundary violation removed + clean new module
    assert ("healthy", "cycle_broken", ("server/alpha", "server/beta")) in kinds
    assert ("healthy", "boundary_improved", ("server/alpha", "server/beta")) in kinds
    assert ("healthy", "clean_new_module", ("server/epsilon",)) in kinds
    # Risky drift: net-new cycle + net-new upward dependency
    assert ("risky", "cycle_introduced", ("server/delta", "server/gamma")) in kinds
    assert any(e.polarity == "risky" and e.kind == "upward_introduced" and "server/gamma" in e.modules for e in res.drift_events)
    # Stories group module pairs without duplicate cards
    story_pairs = [tuple(s["modules"]) for s in res.drift_stories]
    assert len(story_pairs) == len(set(story_pairs))

    # Hotspot lifecycle: RenamedHotspot tracked as persisting (via forward rename!), AiEngine emerging, RefactorTarget resolved
    persisting_paths = {h["path"]: h for h in res.hotspots["persisting"]}
    emerging_paths = {h["path"]: h for h in res.hotspots["emerging"]}
    resolved_paths = {h["before_path"]: h for h in res.hotspots["resolved"]}

    assert "src/main/java/app/delta/service/RenamedHotspot.java" in persisting_paths
    assert persisting_paths["src/main/java/app/delta/service/RenamedHotspot.java"]["before_path"] == (
        "src/main/java/app/delta/service/LegacyHotspot.java"
    )
    assert "src/main/java/app/epsilon/service/AiEngine.java" in emerging_paths
    assert emerging_paths["src/main/java/app/epsilon/service/AiEngine.java"]["reason"] == "new_file"
    assert "src/main/java/app/gamma/service/RefactorTarget.java" in resolved_paths
    assert resolved_paths["src/main/java/app/gamma/service/RefactorTarget.java"]["resolution"] == "refactored"

    # Back-test tracks LegacyHotspot -> RenamedHotspot bugfixes accurately
    audit_by_before = {r["before_path"]: r for r in res.backtest["audit_table"]}
    legacy_row = audit_by_before["src/main/java/app/delta/service/LegacyHotspot.java"]
    assert legacy_row["status"] == "renamed"
    assert legacy_row["post_bugfixes_12m"] == 2
    assert res.backtest["at_10"]["bugfix_lift"] is not None

    # AI risk: 4 AI commits, time-matched unmarked excludes early pre-2025-05-10 post-cutoff commits
    assert res.ai_risk["time_matched_window"]["active"] is True
    assert res.ai_risk["time_matched_window"]["since"] == "2025-05-10"
    assert res.ai_risk["unmarked"]["commits"] < res.ai_risk["unmarked_all_post"]["commits"]
    assert res.ai_risk["ai"]["commits"] == 4
    assert res.ai_risk["ai"]["rework_eligible_commits"] == 3
    assert res.ai_risk["ai"]["bugfix_rework_30d"]["count"] >= 1
    assert res.ai_risk["ai"]["cross_author_bugfix_rework_30d"]["count"] >= 1
    assert res.ai_risk["same_file_controlled"]["shared_files"] >= 1

    # Monthly timeline spans before and after March 2025 without partial 0-day edge months
    periods = {m["period"] for m in res.transition.monthly}
    assert periods == {"before", "after"}

    # Byte-identical output check
    out1 = tmp_path / "out1" / "synth"
    out2 = tmp_path / "out2" / "synth"
    write_outputs(res, out1)
    write_outputs(res, out2)

    def _assert_same_dir(a: Path, b: Path) -> None:
        dc = filecmp.dircmp(a, b)
        assert not dc.left_only and not dc.right_only and not dc.diff_files
        for sub in dc.common_dirs:
            _assert_same_dir(a / sub, b / sub)

    _assert_same_dir(out1, out2)
    assert (out1 / "drift.json").exists()
    assert (out1 / "drift_report.md").exists()
    assert (out1.parent / "index.json").exists()


def test_monolith_split_classified_as_restructuring(tmp_path: Path):
    """Extracting files out of an existing module with pre-existing internal coupling must be `restructuring`, not `risky`."""
    repo = tmp_path / "splitrepo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], capture_output=True, check=True)
    _write_files(
        repo,
        {
            "src/main/java/app/core/api/CoreApi.java": "package app.core.api;\npublic class CoreApi {}\n",
            "src/main/java/app/mono/api/MonoApi.java": "package app.mono.api;\nimport app.mono.service.PartSvc;\npublic class MonoApi { PartSvc p; }\n",
            "src/main/java/app/mono/service/MonoSvc.java": "package app.mono.service;\nimport app.mono.api.PartApi;\npublic class MonoSvc { PartApi p; }\n",
            "src/main/java/app/mono/api/PartApi.java": "package app.mono.api;\nimport app.mono.service.MonoSvc;\npublic class PartApi { MonoSvc m; }\n",
            "src/main/java/app/mono/service/PartSvc.java": "package app.mono.service;\nimport app.mono.api.MonoApi;\npublic class PartSvc { MonoApi m; }\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: monolith before split", date="2025-01-10T10:00:00Z")

    # After March 2025: split Part* files into new `part` module -> mutual cycle was pre-existing internal coupling!
    (repo / "src/main/java/app/part/api").mkdir(parents=True, exist_ok=True)
    (repo / "src/main/java/app/part/service").mkdir(parents=True, exist_ok=True)
    _git(repo, "mv", "src/main/java/app/mono/api/PartApi.java", "src/main/java/app/part/api/PartApi.java")
    _git(repo, "mv", "src/main/java/app/mono/service/PartSvc.java", "src/main/java/app/part/service/PartSvc.java")
    _write_files(
        repo,
        {
            "src/main/java/app/mono/api/MonoApi.java": "package app.mono.api;\nimport app.part.service.PartSvc;\npublic class MonoApi { PartSvc p; }\n",
            "src/main/java/app/mono/service/MonoSvc.java": "package app.mono.service;\nimport app.part.api.PartApi;\npublic class MonoSvc { PartApi p; }\n",
            "src/main/java/app/part/api/PartApi.java": "package app.part.api;\nimport app.mono.service.MonoSvc;\npublic class PartApi { MonoSvc m; }\n",
            "src/main/java/app/part/service/PartSvc.java": "package app.part.service;\nimport app.mono.api.MonoApi;\npublic class PartSvc { MonoApi m; }\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "refactor: extract part module from mono", date="2025-06-10T10:00:00Z")

    cfg = RepoConfig(
        name="splitrepo",
        url="https://github.com/example/splitrepo",
        include=["src/main/java/**/*.java"],
        modules=[ModuleRule(side="server", pattern=r"^src/main/java/app/(?P<name>[^/]+)/(?:(?P<sub>[^/]+)/)?")],
        boundary=BoundaryRule(public_packages=["api"], applies_to_side="server", require_package="api"),
    )
    res = run_bonus_analysis(cfg, cutoff="2025-03-01", repo_dir=repo, log=lambda *_: None)
    assert res.drift_summary["risky_stories"] == 0
    assert res.drift_summary["restructuring_stories"] >= 1
    assert any(s["polarity"] == "restructuring" and "mono" in s["title"] and "part" in s["title"] for s in res.drift_stories)


def test_hypergeometric_p_value():
    # Drawing 3 positives out of 10 from N=100, M=10: exact upper-tail sum
    expected = sum(math.comb(10, j) * math.comb(90, 10 - j) for j in range(3, 11)) / math.comb(100, 10)
    assert abs(_hypergeom_p_ge(3, 100, 10, 10) - expected) < 1e-6


def test_llm_claim_and_commit_grounding():
    sources = {
        "before": {"a/Old.java": ["line 1", "class Old { BadRef x; }", "line 3"]},
        "after": {"a/New.java": ["line 1", "class New { CleanApi ok; }", "line 3"]},
    }
    excerpts = [SnapshotExcerpt("before", "a/Old.java", 1, 2), SnapshotExcerpt("after", "a/New.java", 2, 3)]

    good = Claim(claim="Uses CleanApi", snapshot="after", file="a/New.java", start=2, end=2, quote="CleanApi ok")
    wrong_snap = good.model_copy(update={"snapshot": "before"})
    wrong_quote = good.model_copy(update={"quote": "BadRef x"})
    out_of_range = good.model_copy(update={"start": 1, "end": 2})

    assert verify_claim(good, excerpts, sources)
    assert not verify_claim(wrong_snap, excerpts, sources)
    assert not verify_claim(wrong_quote, excerpts, sources)
    assert not verify_claim(out_of_range, excerpts, sources)

    allowed = ["abc1234567890fedcba", "def9876543210abcdef"]
    assert verify_commits(["abc1234", "deadbeef", "short", "DEF98765"], allowed) == ["abc1234567", "def9876543"]


def test_llm_prompts_require_ste():
    for prompt in (SYSTEM_DRIFT, SYSTEM_VERDICT):
        assert "ASD-STE100 Simplified Technical English" in prompt
        assert "active voice" in prompt
        assert "max 25 words" in prompt
        assert "max 20 words" in prompt


def test_median_churn_excludes_non_code_commits():
    from codedrift.airisk import _cohort_metrics
    from codedrift.transition import TransitionCommit, _build_monthly_trajectory

    def _tc(idx: int, prod_a: int = 0, test_a: int = 0) -> TransitionCommit:
        return TransitionCommit(
            idx=idx,
            sha=f"{idx:040x}",
            author="Alice",
            email="alice@example.com",
            time=1746057600 + idx * 86400,  # 2025-05-01+
            date=f"2025-05-{idx + 1:02d}",
            month="2025-05",
            subject="change",
            bugfix=False,
            ai=False,
            ai_tool=None,
            ai_signal=None,
            in_post_cutoff=True,
            prod_added=prod_a,
            prod_deleted=0,
            test_added=test_a,
            test_deleted=0,
            touches_prod=prod_a > 0,
            touches_test=test_a > 0,
            after_prod_files=["a.ts"] if prod_a > 0 else [],
            after_modules=["m"] if prod_a > 0 else [],
        )

    # 3 out-of-scope commits (0 churn) + 2 code-touching commits (10 prod lines, 20 test lines)
    commits = [_tc(0), _tc(1), _tc(2), _tc(3, prod_a=10), _tc(4, test_a=20)]
    rows, _summary = _build_monthly_trajectory(commits, "2025-03", 1746057600, 1748649600)
    assert len(rows) == 1
    assert rows[0]["commits"] == 5
    assert rows[0]["median_churn"] == 15.0

    cohort = _cohort_metrics(commits, set(), set())
    assert cohort["commits"] == 5
    assert cohort["median_churn"] == 15.0

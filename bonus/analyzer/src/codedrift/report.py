"""Write deterministic bonus/out/<repo>/ outputs: drift.json, drift_report.md, src/before & src/after, index.json."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from pathlib import Path

from . import __version__, gitio
from .judge import deterministic_verdict
from .pipeline import BonusAnalysis


def _dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def _llm_meta(llm: dict | None) -> dict:
    if not llm:
        return {
            "model": None,
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "refusals": 0,
            "claims_total": 0,
            "claims_verified": 0,
        }
    st = llm["stats"]
    keys = ("model", "calls", "input_tokens", "output_tokens", "cost_usd", "refusals", "claims_total", "claims_verified")
    return {k: st[k] for k in keys}


def build_drift_json(b: BonusAnalysis, llm: dict | None = None) -> dict:
    intents = (llm or {}).get("intents", {})
    verdict = (llm or {}).get("verdict") or deterministic_verdict(b)

    stories_json = []
    for st in b.drift_stories:
        item = dict(st)
        item["llm_intent"] = intents.get(st["id"])
        stories_json.append(item)

    events_json = []
    for ev in b.drift_events:
        d = asdict(ev)
        d["edges"] = [list(e) for e in ev.edges]
        d["llm_intent"] = intents.get(ev.id)
        events_json.append(d)

    return {
        "meta": {
            "repo": b.cfg.name,
            "url": b.cfg.url,
            "cutoff": b.cutoff_iso,
            "generator": f"codedrift {__version__}",
            "before": {
                "sha": b.before.sha,
                "commit_date": b.before.commit_date,
                "window_months": b.cfg.window_months,
                "files": len(b.before.model.files),
                "loc": sum(f.loc for f in b.before.model.files.values()),
                "commits": len(b.before.history.commits),
            },
            "after": {
                "sha": b.after.sha,
                "commit_date": b.after.commit_date,
                "window_months": b.cfg.window_months,
                "files": len(b.after.model.files),
                "loc": sum(f.loc for f in b.after.model.files.values()),
                "commits": len(b.after.history.commits),
            },
            "warnings": b.warnings,
            "llm": _llm_meta(llm),
        },
        "verdict": verdict,
        "scorecard": b.scorecard,
        "graph_diff": b.graph_diff,
        "drift_summary": b.drift_summary,
        "drift_stories": stories_json,
        "drift_events": events_json,
        "hotspots": b.hotspots,
        "backtest": b.backtest,
        "ai_risk": b.ai_risk,
        "timeline": {
            "cutoff_month": b.transition.cutoff_month,
            "months": b.transition.monthly,
            "summary": b.transition.monthly_summary,
        },
    }


def _fmt_metric_val(val: float | int, fmt: str) -> str:
    if fmt == "pct":
        return f"{val * 100:.1f}%"
    if fmt == "count":
        return f"{int(val):,}"
    return f"{val:.2f}"


def build_report_md(data: dict) -> str:
    m = data["meta"]
    v = data["verdict"]
    ds = data["drift_summary"]
    bt10 = data["backtest"]["at_10"]
    ai = data["ai_risk"]["ai"]
    un = data["ai_risk"]["unmarked"]
    sf = data["ai_risk"]["same_file_controlled"]
    tmw = data["ai_risk"]["time_matched_window"]

    lines = [
        f"# {m['repo']}: Better or Worse After AI? (Before vs. After {m['cutoff'][:10]})",
        "",
        f"- **Before snapshot:** [`{m['before']['sha'][:12]}`]({m['url']}/tree/{m['before']['sha']}) ({m['before']['commit_date']}) · "
        f"{m['before']['files']:,} files · {m['before']['loc']:,} LOC · {m['before']['commits']:,} commits (12m)",
        f"- **After snapshot:** [`{m['after']['sha'][:12]}`]({m['url']}/tree/{m['after']['sha']}) ({m['after']['commit_date']}) · "
        f"{m['after']['files']:,} files · {m['after']['loc']:,} LOC · {m['after']['commits']:,} commits (12m)",
        "",
        f"## Verdict: `{v['verdict']}` — {v['headline']}",
        "",
        v["narrative"],
        "",
    ]

    if m["warnings"]:
        lines += ["> **Data-quality notes:** " + " ".join(m["warnings"]), ""]

    lines += [
        "## Normalized Health Scorecard",
        "",
        "| metric | before | after | delta | status |",
        "|---|---:|---:|---:|---|",
    ]
    for row in data["scorecard"]["metrics"]:
        bv = _fmt_metric_val(row["before"], row["format"])
        av = _fmt_metric_val(row["after"], row["format"])
        d = row["delta"]
        dv = f"{d * 100:+.1f} pp" if row["format"] == "pct" else (f"{int(d):+,}" if row["format"] == "count" else f"{d:+.2f}")
        lines.append(f"| {row['label']} | {bv} | {av} | {dv} | {row['direction']} |")

    lines += [
        "",
        "## Architectural Drift (Healthy vs. Modularization vs. Net-New Risk)",
        "",
        f"Grouped into **{len(data['drift_stories'])} module-pair stories**: "
        f"**{ds['healthy_stories']} healthy** cleanups, "
        f"**{ds['restructuring_stories']} restructuring** pairs (pre-existing edges exposed by splits), "
        f"**{ds['risky_stories']} net-new risky** pairs, and "
        f"**{ds['neutral_stories']} clean growth** edges.",
        "",
    ]
    for st in data["drift_stories"][:15]:
        prov_note = (
            f"net-new {st['net_new_refs']}, exposed {st['exposed_refs']}"
            if (st["net_new_refs"] or st["exposed_refs"])
            else f"refs {st['before_refs']} → {st['after_refs']}"
        )
        lines.append(
            f"- **[{st['polarity'].upper()}] {st['title']}** — {st['subtitle']} "
            f"({prov_note}, {st['total_attributing_commits']} post-cutoff commits, {st['ai_attributing_commits']} AI-marked)"
        )
        if st.get("llm_intent"):
            li = st["llm_intent"]
            lines.append(f"  - *Intent ({li['intent']}, {li['drift_assessment']}):* {li['summary']}")
        for e in st["evidence"][:2]:
            lines.append(f"  - [{e['snapshot']}: {e['file']}:{e['start']}]({e['url']}) — {e['note']}")

    hc = data["hotspots"]["counts"]
    lines += [
        "",
        "## Hotspots Lifecycle & Historical Back-Test",
        "",
        f"- **Emerging top-20 hotspots:** {hc['emerging']} ({hc['emerging_new_files']} brand-new files, {hc['emerging_surged']} surged)",
        f"- **Persisting:** {hc['persisting']} · **Resolved:** {hc['resolved']} ({hc['resolved_refactored']} refactored/decomposed, {hc['resolved_cooled']} cooled)",
        f"- **Back-test@10 (pre-{m['cutoff'][:10]} predictions on post-cutoff 12m bugfixes):** "
        f"**{bt10['bugfix_lift']}× bugfix lift** ({bt10['avg_bugfixes_predicted']} vs {bt10['avg_bugfixes_baseline']} avg/file), "
        f"**{bt10['precision_top_decile']:.0%}** top-decile precision (random baseline {bt10['baseline_top_decile']:.1%}, p={bt10['p_value_top_decile']:.2e}), "
        f"capturing **{bt10['bugfix_capture_share']:.1%}** of all post-cutoff bugfixes in 10/{data['backtest']['universe_files']:,} files.",
        "",
        f"| # | pre-{m['cutoff'][:10]} file | status | before pain | post 12m commits | post 12m bugfixes | top-decile hit |",
        "|---:|---|---|---:|---:|---:|---|",
    ]
    for row in data["backtest"]["audit_table"]:
        hit = "yes" if row["hit_top_decile"] else "no"
        lines.append(
            f"| {row['rank']} | [{row['before_path']}]({row['url']}) | {row['status']} | {row['before_pain']} | "
            f"{row['post_commits_12m']} | {row['post_bugfixes_12m']} | {hit} |"
        )

    sf_delta = f"{sf['mean_delta'] * 100:+.1f} pp" if sf["mean_delta"] is not None else "n/a"
    matched_lbl = f"time-matched {tmw['since']} → {tmw['until']}" if tmw["active"] else "post-cutoff"
    lines += [
        "",
        f"## AI-Generated Risk Indicators ({matched_lbl})",
        "",
        f"> {data['ai_risk']['methodology_note']}",
        "",
        "| indicator | AI-marked | unmarked (time-matched) | notes |",
        "|---|---:|---:|---|",
        f"| Commits analyzed | {ai['commits']:,} | {un['commits']:,} | matched share {data['ai_risk']['ai_share_matched']:.1%} |",
        f"| 30-day any rework | {ai['any_rework_30d']['rate']:.1%} (n={ai['any_rework_30d']['eligible']}) | "
        f"{un['any_rework_30d']['rate']:.1%} (n={un['any_rework_30d']['eligible']}) | excludes last 30d |",
        f"| 30-day bugfix rework | {ai['bugfix_rework_30d']['rate']:.1%} "
        f"[{ai['bugfix_rework_30d']['ci_low']:.1%}–{ai['bugfix_rework_30d']['ci_high']:.1%}] | "
        f"{un['bugfix_rework_30d']['rate']:.1%} "
        f"[{un['bugfix_rework_30d']['ci_low']:.1%}–{un['bugfix_rework_30d']['ci_high']:.1%}] | Wilson 95% CI |",
        f"| Same-file controlled bugfix rework Δ | {sf_delta} | — | {sf['shared_files']} shared files |",
        f"| Median churn (lines) | {ai['median_churn']} | {un['median_churn']} | p90: {ai['p90_churn']} vs {un['p90_churn']} |",
        f"| Test co-change rate | {ai['test_touch_rate']['rate']:.1%} | {un['test_touch_rate']['rate']:.1%} | prod commits touching tests |",
        f"| Emerging hotspot touch rate | {ai['emerging_hotspot_touch_rate']['rate']:.1%} | {un['emerging_hotspot_touch_rate']['rate']:.1%} | prod commits |",
        "",
        "## How this report was made",
        "",
        f"Deterministic git history (chronological forward renames, strict agent/trailer/body AI attribution, "
        f"time-matched & file-controlled 30-day rework, provenance-aware monolith split detection) + tree-sitter AST & "
        f"dependency resolution on pinned commits. LLM ({m['llm']['model'] or 'not used'}): {m['llm']['calls']} calls, "
        f"${m['llm']['cost_usd']:.2f}, {m['llm']['claims_verified']}/{m['llm']['claims_total']} claims verified verbatim.",
        "",
    ]
    return "\n".join(lines)


def _collect_wanted_sources(data: dict) -> tuple[set[str], set[str]]:
    before_paths: set[str] = set()
    after_paths: set[str] = set()
    for st in data["drift_stories"]:
        for item in st["evidence"]:
            (before_paths if item["snapshot"] == "before" else after_paths).add(item["file"])
        if st.get("llm_intent"):
            for c in st["llm_intent"].get("claims", []):
                (before_paths if c["snapshot"] == "before" else after_paths).add(c["file"])
    for h in data["hotspots"]["emerging"] + data["hotspots"]["persisting"]:
        after_paths.add(h["path"])
        if h.get("before_path"):
            before_paths.add(h["before_path"])
    for h in data["hotspots"]["resolved"]:
        if h.get("before_path"):
            before_paths.add(h["before_path"])
        if h.get("after"):
            after_paths.add(h["path"])
    for row in data["backtest"]["audit_table"]:
        before_paths.add(row["before_path"])
        if row.get("after_path"):
            after_paths.add(row["after_path"])
    return before_paths, after_paths


def write_outputs(b: BonusAnalysis, out_dir: Path, llm: dict | None = None) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "src" / "before").mkdir(parents=True)
    (out_dir / "src" / "after").mkdir(parents=True)

    data = build_drift_json(b, llm)
    _dump(out_dir / "drift.json", data)
    (out_dir / "drift_report.md").write_text(build_report_md(data))

    before_paths, after_paths = _collect_wanted_sources(data)
    for path, blob in gitio.read_blobs(b.repo, b.before.sha, sorted(before_paths)).items():
        dst = out_dir / "src" / "before" / path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
    for path, blob in gitio.read_blobs(b.repo, b.after.sha, sorted(after_paths)).items():
        dst = out_dir / "src" / "after" / path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)

    write_index(out_dir.parent)


def write_index(root: Path) -> None:
    entries = []
    for drift_path in sorted(root.glob("*/drift.json")):
        d = json.loads(drift_path.read_text())
        m = d["meta"]
        entries.append(
            {
                "repo": m["repo"],
                "dir": drift_path.parent.name,
                "before_sha": m["before"]["sha"],
                "before_date": m["before"]["commit_date"],
                "after_sha": m["after"]["sha"],
                "after_date": m["after"]["commit_date"],
                "loc_after": m["after"]["loc"],
                "verdict": d["verdict"]["verdict"],
                "headline": d["verdict"]["headline"],
                "healthy_drift": d["drift_summary"]["healthy_stories"],
                "restructuring_drift": d["drift_summary"]["restructuring_stories"],
                "risky_drift": d["drift_summary"]["risky_stories"],
                "backtest_lift10": d["backtest"]["at_10"]["bugfix_lift"],
                "ai_commits": d["ai_risk"]["ai"]["commits"],
            }
        )
    _dump(root / "index.json", entries)

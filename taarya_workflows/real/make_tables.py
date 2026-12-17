"""
Results JSON -> LaTeX. Every number in the paper's real-data section comes from here, never from hand-copying.
Writes  numbers.tex (\\newcommand macros for in-text numbers) and one tabular fragment per result.
Figure coordinates: \\expandafter\\addplot\\expandafter coordinates\\expandafter{\\benchPassedCoords}; (standard pgfplots idiom for macro-held data; untested in the build sandbox).
In the paper:  \\input{tables/numbers.tex}  then write "\\toiDeltaAUC{} (95\\% CI \\toiDeltaCI)" in the text.
"""
from __future__ import annotations
import json, re
from pathlib import Path


def esc(s) -> str:
    return re.sub(r"([_&%#$])", r"\\\1", str(s))


def f(x, nd=3): return "--" if x is None else f"{x:.{nd}f}"


def mci(d, nd=3):
    if not d or d.get("mean") is None: return "--"
    lo, hi = d["ci95"]
    if lo is None: return f"{d['mean']:.{nd}f} (n={d.get('n', '?')}, no CI)"
    return f"{d['mean']:.{nd}f} [{lo:.{nd}f}, {hi:.{nd}f}]"


def macro(name, val): return f"\\newcommand{{\\{name}}}{{{val}}}\n"


def tabular(cols, rows, caption, label, fit_width: bool = False):
    body = " \\\\\n".join(" & ".join(r) for r in rows)
    tab = (f"\\begin{{tabular}}{{{'l' + 'r' * (len(cols) - 1)}}}\n\\toprule\n"
           f"{' & '.join(cols)} \\\\\n\\midrule\n{body} \\\\\n\\bottomrule\n\\end{{tabular}}")
    if fit_width:
        tab = f"\\setlength{{\\tabcolsep}}{{4pt}}\n\\resizebox{{\\linewidth}}{{!}}{{\n{tab}\n}}"
    return f"\\begin{{table}}[htbp]\\centering\\small\n\\caption{{{caption}}}\\label{{{label}}}\n{tab}\n\\end{{table}}\n"


def build_tex(results: dict, out_dir) -> list:
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True); nums = ""; made = []
    m = results.get("membership")
    if m and m.get("per_cluster"):
        pc = m["per_cluster"]
        rows = [[esc(c), f"{v['n_cone']:,}", str(v["n_gold_in_cone"]), f"{100 * v['cone_purity']:.1f}\\%", f(v["gold_coverage"], 2), f(v["jaccard_edges_vs_cone"], 3)] for c, v in pc.items()]
        (out / "membership_diag.tex").write_text(tabular(["Cluster", "Cone stars", "Published members in cone", "Cone purity", "Member coverage", "Jaccard(edges, cone)"], rows,
                                                         "Seeding cones versus published membership (Hunt \\& Reffert 2023).", "tab:membership_diag")); made.append("membership_diag.tex")
        a = m["aggregate"]
        rows = [[esc(k), mci(v["precision"]), mci(v["recall"]), mci(v["f1"])] for k, v in a.items()]
        (out / "membership_methods.tex").write_text(tabular(["Method", "Precision", "Recall", "F1"], rows, f"Membership recovery, mean over {m['n_clusters']} clusters (95\\% bootstrap CI).", "tab:membership_methods")); made.append("membership_methods.tex")
        nums += macro("nMembClusters", m["n_clusters"]) + macro("medianJaccardEdgesCone", f(m["median_jaccard_edges_vs_cone"], 3))
        nums += macro("edgesPrecision", f(a["taarya_member_of_edges"]["precision"]["mean"], 3))
    r = results.get("retrieval")
    if r and r.get("aggregate"):
        rows = []
        for k, v in r["aggregate"].items():
            d = v.get("AP_diff_vs_seed_box"); rows.append([esc(k), mci(v["AP"]), mci(v.get("R-precision")), mci(v["nDCG@100"]), (mci(d) + (f" W/L {d['wins']}/{d['losses']}" if "wins" in d else "") + (" (Holm: " + ("sig." if d.get("holm_separated") else "n.s.") + ")" if d.get("holm_separated") is not None else "")) if d else "baseline"])
        (out / "retrieval.tex").write_text(tabular(["Method", "AP", "R-precision", "nDCG@100", "$\\Delta$AP vs seed box"], rows,
                                                   f"Cluster-member retrieval from {r['n_seeds']} seeds, mean over {r['n_clusters']} clusters (95\\% CI).", "tab:retrieval", fit_width=True)); made.append("retrieval.tex")
        nums += macro("nRetrClusters", r["n_clusters"]) + macro("graphCurrentAP", f(r["aggregate"]["current_graph_traversal"]["AP"]["mean"], 3))
        if "seed_box" in r["aggregate"]: nums += macro("seedBoxAP", f(r["aggregate"]["seed_box"]["AP"]["mean"], 3))
        if "seed_mahalanobis" in r["aggregate"]: nums += macro("seedMahalanobisAP", f(r["aggregate"]["seed_mahalanobis"]["AP"]["mean"], 3))
        if "graph_ppr" in r["aggregate"]: nums += macro("graphPPRAP", f(r["aggregate"]["graph_ppr"]["AP"]["mean"], 3))
    t = results.get("toi")
    if t:
        rows = [[esc(k), mci(dict(mean=t[k]["auc"], ci95=t[k]["ci95"]))] for k in ("covariates_only_cv", "neighbour_only_cv", "covariates+neighbour_cv")]
        d = t["delta_auc_with_vs_without_neighbour"]; mo = t.get("matched_operating_point", {})
        rows.append(["$\\Delta$AUC (with minus without neighbour)", mci(d)])
        if d.get("p_perm_gain") is not None:
            rows.append([f"Permutation $p$-value ($n_{{\\mathrm{{perm}}}}={t.get('analysis_spec_frozen', {}).get('n_perm', '?')}$)", f"{d['p_perm_gain']:.3f}"])
        if mo: rows.append(["Planets lost at 80\\% FP rejection: without / with", f"{mo['planet_loss_covariates_only']:.3f} / {mo['planet_loss_with_neighbour']:.3f}"])
        (out / "toi.tex").write_text(tabular(["Model", "AUC (95\\% CI)"], rows, f"TOI vetting: neighbour feature versus TOI-table covariates ({t['n']['stars']} stars). {esc(t['verdict'][:1].upper() + t['verdict'][1:])}.", "tab:toi")); made.append("toi.tex")
        nums += macro("toiDeltaAUC", f(d["mean"], 3)) + macro("toiDeltaCI", f"[{f(d['ci95'][0])}, {f(d['ci95'][1])}]") + macro("toiPPerm", f(d.get("p_perm_gain"), 3) if d.get("p_perm_gain") is not None else "--")
        nums += macro("toiCovOnlyAUC", f(t["covariates_only_cv"]["auc"], 3)) + macro("toiNbOnlyAUC", f(t["neighbour_only_cv"]["auc"], 3)) + macro("toiCombAUC", f(t["covariates+neighbour_cv"]["auc"], 3))
        if mo: nums += macro("toiLossWithout", f(mo["planet_loss_covariates_only"], 3)) + macro("toiLossWith", f(mo["planet_loss_with_neighbour"], 3))
        nums += macro("toiNStars", t["n"]["stars"]) + macro("toiNPlanets", t["n"]["planets"]) + macro("toiNFP", t["n"]["false_positives"])
    if m and m.get("per_cluster"):
        nums += macro("nConeStars", f"{sum(v['n_cone'] for v in m['per_cluster'].values()):,}".replace(",", "{,}")) + macro("nPublishedInCones", f"{sum(v['n_gold_in_cone'] for v in m['per_cluster'].values()):,}".replace(",", "{,}"))
    bm = results.get("benchmark")
    if bm:
        tab = bm["table"]; order = [k for k in ("spatial", "semantic", "discovery", "hybrid") if k in tab] + [k for k in tab if k not in ("spatial", "semantic", "discovery", "hybrid", "__overall__")]
        rows = [[esc(k.capitalize()), str(tab[k]["total"]), str(tab[k]["passed"]), str(tab[k]["partial"]), str(tab[k]["failed"]), f"{tab[k]['pass_rate']:.1f}\\%", "--" if tab[k]["mean_latency"] is None else f"{tab[k]['mean_latency']:.1f}"] for k in order]
        o = tab["__overall__"]; rows.append(["\\textbf{Overall}", str(o["total"]), str(o["passed"]), str(o["partial"]), str(o["failed"]), f"{o['pass_rate']:.1f}\\%", "--"])
        (out / "benchmark.tex").write_text(tabular(["Family", "Total", "Passed", "Partial", "Failed", "Pass rate", "Mean latency (ms)"], rows,
            f"Software regression suite ({o['total']} prompts; project-authored pass/partial/fail checks, run on a corpus that included synthetic fixtures). Recomputed from per-query records (results {bm['inputs']['results_sha256']}).", "tab:benchmark")); made.append("benchmark.tex")
        coords = lambda key: " ".join(f"({k.capitalize()},{tab[k][key]})" for k in order)
        nums += macro("benchPassedCoords", coords("passed")) + macro("benchPartialCoords", coords("partial")) + macro("benchFailedCoords", coords("failed"))
        nums += macro("benchOverallPass", str(o["passed"])) + macro("benchOverallTotal", str(o["total"])) + macro("benchOverallRate", f"{o['pass_rate']:.1f}\\%")
    c = results.get("counts")
    if c:
        g = lambda v: f"{v:,}".replace(",", "{,}")
        nums += macro("nStarsReal", g(c["postgres"]["stars_real"])) + macro("nStarsSynthetic", g(c["postgres"]["stars_synthetic"]))
        if "stars_other" in c["postgres"]: nums += macro("nStarsOther", g(c["postgres"]["stars_other"]))
        nums += macro("nPapersQdrant", g(c["qdrant"]["papers"]))
        nums += macro("nStarNodes", g(c["neo4j"]["nodes_star"])) + macro("nPaperNodes", g(c["neo4j"]["nodes_paper"])) + macro("nClusterNodes", g(c["neo4j"]["nodes_cluster"]))
        nums += macro("nMemberOfEdges", g(c["neo4j"]["edges_member_of"])) + macro("nCoversEdges", g(c["neo4j"]["edges_covers"])) + macro("nMentionedInEdges", g(c["neo4j"]["edges_mentioned_in"]))
        if "regions" in c["postgres"]: nums += macro("nRegions", c["postgres"]["regions"])
        gap_stars = abs(c["neo4j"]["nodes_star"] - c["postgres"].get("stars_total", c["postgres"]["stars_real"] + c["postgres"]["stars_synthetic"]))
        gap_papers = abs(c["neo4j"]["nodes_paper"] - c["qdrant"]["papers"])
        nums += macro("nStoreStarGap", f"{gap_stars:,}".replace(",", "{,}"))
        nums += macro("nStorePaperGap", f"{gap_papers:,}".replace(",", "{,}"))
        if "toi_catalog" in c:
            t = c["toi_catalog"]; nums += macro("nTOICatalog", g(t["total"])) + macro("nTOICatalogPlanets", g(t["planets_cp_kp"])) + macro("nTOICatalogFP", g(t["false_positives"]))
    ra = results.get("regions_audit")
    if ra and ra.get("summary_counts"):
        sc = ra["summary_counts"]
        nums += macro("nPopulatedRegions", sc["populated_gaia"]) + macro("nSynthOnlyRegions", sc["synthetic_only"]) + macro("nEmptyRegions", sc["unpopulated_metadata"])
    ab = results.get("ablation_18regions")
    if ab and ab.get("aggregated_primary_15"):
        ap15 = ab["aggregated_primary_15"]
        fmt_ci = lambda d: f"{d['mean']:.3f} [{d['lower']:.3f}, {d['upper']:.3f}]" if d else "--"
        rows = []
        for cname in ("Spatial-Only (distance)", "Spatial + Discovery", "Semantic-Only", "Hybrid (no graph)", "Full Hybrid"):
            v = ap15.get(cname, {})
            if cname == "Semantic-Only":
                rows.append([esc(cname), "--", "--", "--", f"{v.get('mean_latency_s', 0):.3f}"])
            else:
                rows.append([esc(cname), fmt_ci(v.get("ci_precision@10")), fmt_ci(v.get("ci_mrr")), fmt_ci(v.get("ci_ndcg@10")), f"{v.get('mean_latency_s', 0):.3f}"])
        (out / "ablation_all.tex").write_text(tabular(
            ["Configuration", "P@10 (95\\% CI)", "MRR (95\\% CI)", "nDCG@10 (95\\% CI)", "Lat. (s)"], rows,
            f"Multi-region retrieval ablation across {ab['n_primary_nonoverlapping']} non-overlapping Gaia-populated regions (synthetic rows excluded; 1,000-resample bootstrap CIs). Semantic-Only returns papers rather than stars.",
            "tab:ablation_all", fit_width=True)); made.append("ablation_all.tex")
        nums += macro("nPrimaryRegions", ab["n_primary_nonoverlapping"])
        sd = ap15["Spatial + Discovery"]; hng = ap15["Hybrid (no graph)"]; fh = ap15["Full Hybrid"]; s0 = ap15["Spatial-Only (distance)"]
        nums += macro("ablatDistP", f(s0["ci_precision@10"]["mean"], 3)) + macro("ablatDiscP", f(sd["ci_precision@10"]["mean"], 3))
        nums += macro("ablatDiscMRR", f(sd["ci_mrr"]["mean"], 3)) + macro("ablatDiscNDCG", f(sd["ci_ndcg@10"]["mean"], 3))
        nums += macro("ablatHybNoGraphP", f(hng["ci_precision@10"]["mean"], 3)) + macro("ablatFullHybP", f(fh["ci_precision@10"]["mean"], 3))
        ab_order = [("Spatial-Only (distance)", "Dist."), ("Spatial + Discovery", "Sp.+Disc."), ("Hybrid (no graph)", "{Hyb. (no gr.)}"), ("Full Hybrid", "{Full Hyb.}")]
        ab_coords = lambda mkey: " ".join(f"({lbl},{ap15[cn][mkey]['mean']:.3f})" for cn, lbl in ab_order)
        nums += macro("ablatPCoords", ab_coords("ci_precision@10")) + macro("ablatMRRCoords", ab_coords("ci_mrr")) + macro("ablatNDCGCoords", ab_coords("ci_ndcg@10"))
    rb = results.get("robustness")
    if rb and rb.get("profiles"):
        rows = []
        for prof in ("strict", "balanced", "aggressive"):
            p = rb["profiles"][prof]
            rows.append([esc(prof), f(p["mean_sigma"], 3), f(p["p95_sigma"], 3), f"{p['pct_high_conf_lt1']:.1f}\\%", f(p["mean_spearman_rho"], 4), f(p["top50_jaccard_mean"], 3)])
        (out / "robustness.tex").write_text(tabular(
            ["Profile", "Mean $\\sigma_i$", "$p_{95}(\\sigma_i)$", "High conf. ($\\sigma_i<1$)", "Spearman $\\rho$", "Top-50 Jaccard"], rows,
            f"Monte Carlo discovery-score stability under $M={rb['n_perturbations']}$ Gaussian weight perturbations ($\\sigma=0.05$) across {rb['n_stars']:,} real Gaia DR3 stars (synthetic rows excluded).",
            "tab:robustness", fit_width=True)); made.append("robustness.tex")
        nums += macro("robNStars", f"{rb['n_stars']:,}".replace(",", "{,}")) + macro("robNPert", rb["n_perturbations"])
        nums += macro("robBalancedMeanSig", f(rb["profiles"]["balanced"]["mean_sigma"], 3)) + macro("robBalancedRho", f(rb["profiles"]["balanced"]["mean_spearman_rho"], 4))
    hw = results.get("hardware")
    if hw and hw.get("containers"):
        vols = hw.get("volumes", {})
        vol_map = {"taarya-postgres": "taarya_postgres_data", "taarya-qdrant": "taarya_qdrant_storage", "taarya-neo4j": "taarya_neo4j_data"}
        rows = []
        for cname in ("taarya-postgres", "taarya-qdrant", "taarya-neo4j", "taarya-app"):
            cinfo = hw["containers"][cname]
            vsize = vols.get(vol_map.get(cname, ""), {}).get("size", "--")
            rows.append([esc(cname), esc(cinfo["mem_used"]), esc(cinfo["cpu_pct"]), esc(vsize)])
        rows.append(["\\textbf{Total stack}", esc(f"{hw['total_stack_mem_gib']:.2f}GiB"), "--", "--"])
        (out / "hardware.tex").write_text(tabular(
            ["Container", "Measured RAM", "Idle CPU", "Persisted Volume"], rows,
            f"Measured Docker stack footprint on laptop host ({esc(hw['host']['cpu'])}, {hw['host']['ram_gb']} GB RAM).",
            "tab:hardware")); made.append("hardware.tex")
        nums += macro("hwStackGiB", f"{hw['total_stack_mem_gib']:.2f}") + macro("hwHostRamGB", f"{hw['host']['ram_gb']:.2f}")
    cs = results.get("workflow_case_study")
    if cs and cs.get("taarya_summary") and cs.get("pyvo_workflow"):
        ts, pyv = cs["taarya_summary"], cs["pyvo_workflow"]
        rows = [
            ["TaarYa local stack", f"{ts['median_ms']:.1f}", f"{ts['p95_ms']:.1f}", "Ranked candidates + papers + VOTable + DS9 + MESA"],
            ["PyVO + ESA Gaia TAP", f"{pyv['tap_median_ms']:.1f}", f"{pyv['tap_p95_ms']:.1f}", f"Full-sky ADQL + VOTable (+{pyv['registry_search_ms']:.0f} ms registry)"],
        ]
        (out / "case_study.tex").write_text(tabular(
            ["Workflow", "Median (ms)", "p95 (ms)", "Outputs produced"], rows,
            f"End-to-end case study ({esc(cs['target_region'])}): local integrated pipeline ($n=10$ warm trials) versus remote PyVO TAP + manual filtering ($n=5$ trials).",
            "tab:case_study", fit_width=True)); made.append("case_study.tex")
        nums += macro("caseTaaryaMedianMs", f"{ts['median_ms']:.1f}") + macro("caseTaaryaPninetyFiveMs", f"{ts['p95_ms']:.1f}")
        nums += macro("casePyvoMedianMs", f"{pyv['tap_median_ms']:.1f}") + macro("casePyvoPninetyFiveMs", f"{pyv['tap_p95_ms']:.1f}") + macro("casePyvoRegMs", f"{pyv['registry_search_ms']:.0f}")
    la = results.get("links_audit")
    if la:
        nums += macro("linksSynthEdges", f"{la['by_star_catalog'].get('SYNTHETIC_BENCHMARK', 0):,}".replace(",", "{,}"))
        nums += macro("linksDistinctStars", la["distinct_stars"]) + macro("linksDistinctPapers", la["distinct_papers"])
    hr = results.get("hr_empirical")
    if hr:
        nums += macro("hrNPlotted", f"{hr['n_plotted']:,}".replace(",", "{,}"))
        pc = hr["population_counts"]
        giants = pc.get("Giant / Subgiant", 0) + pc.get("K Giant", 0) + pc.get("M Giant", 0)
        nums += macro("hrNGiants", f"{giants:,}".replace(",", "{,}"))
        nums += macro("hrNOB", pc.get("MS (O-B)", 0)) + macro("hrNAF", pc.get("MS (A-F)", 0))
    (out / "numbers.tex").write_text("% generated by make_tables.py -- do not edit by hand\n" + nums); made.append("numbers.tex")
    return made


if __name__ == "__main__":
    import argparse; ap = argparse.ArgumentParser(); ap.add_argument("--results", default="results"); ap.add_argument("--out", default="TaarYa_Paper/tables"); a = ap.parse_args()
    wanted = ("membership", "retrieval", "toi", "counts", "benchmark", "regions_audit", "ablation_18regions", "robustness", "hardware", "workflow_case_study", "links_audit", "hr_empirical")
    res = {p.stem: json.loads(p.read_text()) for p in Path(a.results).glob("*.json") if p.stem in wanted}
    print(build_tex(res, a.out))

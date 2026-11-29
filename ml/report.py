"""Turn ml/reports/comparison.json into comparison.md (tables for the report) and ml/figures/*.png.

    python -m ml.report          # after ml.compare
"""
from __future__ import annotations

import json
import sys

import numpy as np

from ml.schema import FIG_DIR, REPORT_DIR

# Chart colours: light theme of the validated default palette (dataviz reference palette).
SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
BLUES = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5", "#2a78d6", "#256abf",
         "#1c5cab", "#184f95", "#104281", "#0d366b"]


def pct(v) -> str:
    return "" if v is None else f"{100 * v:.1f}%"


def num(v, d=3) -> str:
    return "" if v is None else f"{v:.{d}f}"


def table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _score_cells(s: dict) -> list[str]:
    return [pct(s.get("accuracy")), num(s.get("macro_f1")), num(s.get("f1_eat")), num(s.get("f1_take_meds")),
            pct(s.get("accuracy_pm10min"))]


def markdown(r: dict) -> str:
    md = [f"# Activity model comparison{' (QUICK RUN, numbers not final)' if r['meta']['quick'] else ''}", "",
          f"Train days 1-40 ({r['meta']['minutes']['train']:,} labelled minutes), validation days 41-47 "
          f"({r['meta']['minutes']['val']:,}), test days 48-62 ({r['meta']['minutes']['test']:,}). "
          f"{r['meta']['features']} features per resident-minute "
          f"({r['meta'].get('model_features', r['meta']['features'])} used by the models). Models and settings are "
          f"chosen on validation; every test number is computed once. Run took "
          f"{r['meta'].get('seconds', 0) / 60:.0f} min.", ""]
    if "features" in r:
        f = r["features"]
        rows = [[k, v["features"], num(v["val"]["macro_f1"]), *_score_cells(v["test"]),
                 pct(v["out_of_range_share"]["val"]), pct(v["out_of_range_share"]["test"])]
                for k, v in f.items() if isinstance(v, dict) and "test" in v]
        md += ["## 1. Feature design: seasonal drift (lecture 6)", "",
               table(["features", "n", "val macro-F1", "test acc", "test macro-F1", "F1 EAT", "F1 TAKE MEDS",
                      "acc ±10 min", "val minutes out of range", "test minutes out of range"], rows), "",
               "Training covers late April to May and the replay plays June: the absolute temperature and "
               "humidity follow the weather and leave the training range, while their 15-minute changes "
               f"(cooking, showering) do not. Rule ({f['rule']}): **{f['chosen']}**"
               + (f", dropped {', '.join(f['dropped'])}." if f["dropped"] else "."), ""]
    m = r["models"]
    rows = []
    for k, v in m.items():
        if not isinstance(v, dict) or "test" not in v or k == "authors":
            continue
        rows.append([v["name"], v["family"], v["features"], num(v["val"]["macro_f1"]), *_score_cells(v["test"]),
                     v.get("fit_seconds", ""), v.get("latency_ms_per_minute", "")])
    if m.get("authors"):
        a = m["authors"]
        rows.append([f"{a['name']} ({pct(a['coverage'])} of test minutes)", a["family"], "", "",
                     *_score_cells(a["test"]), "", ""])
        rows.append([f"{m[m['chosen']]['name']} on the same minutes", "", "", "",
                     *_score_cells(a.get("ours_on_same_minutes") or a.get("lightgbm_on_same_minutes")), "", ""])
    md += ["## 2. Models (one per family, lecture 4)", "",
           table(["model", "family", "features", "val macro-F1", "test acc", "test macro-F1", "F1 EAT",
                  "F1 TAKE MEDS", "acc ±10 min", "fit s", "ms per minute"], rows), "",
           f"Chosen: **{m[m['chosen']]['name']}** ({m.get('rule', 'highest validation macro-F1')}). "
           "The strategy experiments below use LightGBM; validation, drift and failures use the chosen model.", ""]
    rows = [[v["name"], *[f"{pct(v['per_user_test'][u]['accuracy'])} / {num(v['per_user_test'][u]['macro_f1'])}"
                          for u in ("user1", "user2")]]
            for k, v in m.items() if isinstance(v, dict) and "per_user_test" in v]
    md += ["Per resident on the test days (accuracy / macro-F1), fairness (lecture 6):", "",
           table(["model", "user1", "user2"], rows), ""]

    def simple(title: str, res: dict, note: str = "") -> list[str]:
        rows = [[k, v.get("features", ""), num(v["val"]["macro_f1"]) if "val" in v else "",
                 *_score_cells(v["test"])] for k, v in res.items() if isinstance(v, dict) and "test" in v]
        return [title, "", table(["variant", "features", "val macro-F1", "test acc", "test macro-F1", "F1 EAT",
                                  "F1 TAKE MEDS", "acc ±10 min"], rows), "", *([note, ""] if note else [])]

    if "representations" in r:
        md += simple("## 3. Representations (lecture 3)", r["representations"],
                     "Time snapshot = only the state at this minute. Sliding windows = plus counts over the last "
                     "5 and 15 min and time since each sensor fired. Time series = a GRU reads the last 30 snapshots.")
    if "sources" in r:
        md += simple("## 4. Data sources (LightGBM)", r["sources"])
    if "weights" in r:
        md += simple("## 5. Class weights (LightGBM)", r["weights"])
    if "smoothing" in r:
        s = {k: v for k, v in r["smoothing"].items() if isinstance(v, dict) and "test" in v}
        hf = r["smoothing"]["HMM forward filter (causal, live)"]
        md += simple("## 6. Temporal smoothing of LightGBM probabilities (HMM)", s,
                     f"Transitions from the training labels (mean probability of staying in the same activity "
                     f"from one minute to the next: {r['smoothing'].get('self_transition_mean', '')}). Chosen on "
                     f"validation: power {hf['power']}, "
                     f"{'divided by the class prior' if hf.get('divide_by_prior') else 'probabilities used as they are'}. "
                     f"Use the filter live: {'yes' if r['smoothing']['use_filter'] else 'no'} "
                     "(it must beat no smoothing on validation macro-F1).")
    if "per_resident" in r:
        p = r["per_resident"]
        rows = [[u, f"{pct(p['one model for both (used)'][u]['accuracy'])} / {num(p['one model for both (used)'][u]['macro_f1'])}",
                 f"{pct(p['one model per resident'][u]['accuracy'])} / {num(p['one model per resident'][u]['macro_f1'])}"]
                for u in ("user1", "user2")]
        md += ["## 7. One model for both residents or one each (test accuracy / macro-F1)", "",
               table(["resident", "one model for both", "one model each"], rows), ""]
    if "leakage" in r:
        lk = r["leakage"]
        rows = [[k, f"{v['train_minutes']:,}", *_score_cells(v["test"])] for k, v in lk.items() if "test" in v]
        md += ["## 8. Data leakage: random split vs split by day (lecture 3)", "",
               table(["split", "train minutes", "test acc", "test macro-F1", "F1 EAT", "F1 TAKE MEDS", "acc ±10 min"],
                     rows), "",
               f"The random split overestimates accuracy by {100 * lk['overestimate']['accuracy']:.1f} points and "
               f"macro-F1 by {lk['overestimate']['macro_f1']:.3f}: neighbouring minutes share their sliding windows, "
               "so the test minutes are almost copies of training minutes (Tello, Degeler & Lazovik 2024).", ""]
    if "retraining" in r:
        rt = r["retraining"]
        rows = [[k, *_score_cells(v["test"])] for k, v in rt.items() if isinstance(v, dict) and "test" in v]
        md += ["## 9. Static vs periodic retraining (lecture 5), offline what-if", "",
               table(["model", "test acc", "test macro-F1", "F1 EAT", "F1 TAKE MEDS", "acc ±10 min"], rows), "",
               "The retrained model learns from test days before each week it predicts, so it is only a "
               "what-if. The deployed model stays the static one: the rubric asks for training only on data "
               "before the replay.", ""]
    if "validation" in r:
        v = r["validation"]
        g = v["unknown_gate"]
        md += ["## 10. Reporting invalid conditions (lectures 5 and 6)", "",
               f"**UNKNOWN for low confidence.** Below a top probability of {g['tau']:.2f} the validation "
               f"predictions are more often wrong than right, so the twin says UNKNOWN. On the test days that is "
               f"{pct(g['test']['flagged_share'])} of minutes; accuracy on the rest rises from "
               f"{pct(g['test']['accuracy_all'])} to {pct(g['test']['accuracy_not_flagged'])}, and "
               f"{pct(g['test']['errors_caught'])} of all errors are caught.", ""]
        rows = [[c, x["test_minutes"], pct(x["flagged_unknown_share"]), pct(x["flagged_share_other_minutes"]),
                 ", ".join(f"{k} {pct(p)}" for k, p in x["called_instead"].items())]
                for c, x in v["unseen_activity"].items()]
        md += ["**An activity the model never saw** (trained without it):", "",
               table(["left out", "test minutes", "flagged UNKNOWN", "other minutes flagged", "called instead"], rows),
               ""]
        o = v["out_of_range"]
        md += [f"**Out-of-range inputs** (outside the 0.1-99.9 percentile of training, {o['features_checked']} "
               f"continuous features): {pct(o['flagged_share_test'])} of test minutes; accuracy there "
               f"{pct(o['accuracy_test_flagged'])} vs {pct(o['accuracy_test_not_flagged'])} elsewhere. Most flagged: "
               + ", ".join(f"{k} ({pct(p)})" for k, p in o["most_flagged"].items()) + ".", ""]
        rows = [[k, pct(x["agreement"]), pct(x.get("accuracy_when_agree", x.get("lightgbm_accuracy_when_agree"))),
                 pct(x.get("accuracy_when_disagree", x.get("lightgbm_accuracy_when_disagree"))),
                 pct(x.get("errors_in_disagreement", x.get("lightgbm_errors_in_disagreement")))]
                for k, x in v["cross_model"].items()]
        md += ["**Cross-model validation** (the chosen model against a second model, lecture 6):", "",
               table(["second model", "agree", "accuracy when they agree", "when they disagree",
                      "share of errors in disagreements"], rows), ""]
        ab = v["abstraction"]
        md += [f"**Abstraction vs resolution** (lecture 6): 19 activities give accuracy {pct(ab['19 activities']['accuracy'])}"
               f" and macro-F1 {num(ab['19 activities']['macro_f1'])}; the same predictions in 9 coarse groups give "
               f"{pct(ab['9 coarse groups']['accuracy'])} and {num(ab['9 coarse groups']['macro_f1'])}.", ""]
        if "silence" in v:
            sl = v["silence"]
            days_by_sensor: dict[str, list[int]] = {}
            for part in ("val", "test"):
                for sid, ds in sl[part]["sensors"].items():
                    days_by_sensor.setdefault(sid, []).extend(ds)
            found = "; ".join(f"{sid} on days {', '.join(map(str, sorted(ds)))}"
                              for sid, ds in days_by_sensor.items()) or "none"
            md += [f"**Silent sensors** (one sensor silent 1.5x longer than its longest silence in training while "
                   f"the rest of the home reports): on the real validation days {pct(sl['val']['minutes_flagged'])} "
                   f"of minutes, on the real test days {pct(sl['test']['minutes_flagged'])}. Flagged: {found}.", ""]
        bg = v["importance"]["by_group"]
        md += ["**Interpretability**: share of LightGBM gain by feature group: "
               + ", ".join(f"{k} {pct(x)}" for k, x in sorted(bg.items(), key=lambda t: -t[1])) + ". Top features: "
               + ", ".join(f"{k} ({pct(x)})" for k, x in list(v["importance"]["top"].items())[:10]) + ".", ""]
    if "degraded" in r:
        rows = []
        for k, x in r["degraded"].items():
            lg = x.get("lightgbm", {})
            det = (f"{x['target_warning']}: {pct(x['target_share'])} of minutes, first after "
                   f"{x['detected_after_h']} h" if x.get("detected_after_h") is not None else
                   (f"{x['target_warning']}: never" if "target_warning" in x else ""))
            rows.append([k, pct(lg.get("accuracy")), num(lg.get("macro_f1")), num(lg.get("f1_eat")),
                         num(lg.get("f1_take_meds")), pct(x.get("forest", {}).get("accuracy")),
                         pct(x.get("logreg", {}).get("accuracy")), det,
                         ", ".join(f"{w} {pct(sh)}" for w, sh in x["warnings"].items()) or "none"])
        md += ["## 11. Sensors failing during the test days (lecture 6, degraded sensors)", "",
               table(["sensor failure", "LightGBM acc", "macro-F1", "F1 EAT", "F1 TAKE MEDS", "forest acc",
                      "logistic acc", "the warning for it", "all warnings (share of minutes)"], rows), "",
               "The models were trained with every sensor working. Warnings are checked every 15 minutes of "
               "the test days. A wristband that is taken off and a bed sensor that stopped on day 58 also "
               "warn in the run without failures: those are real.", ""]
    if "masked_room" in r:
        mr = r["masked_room"]
        md += ["## 12. Masked sensor: the BLE room estimated from the other sensors (lecture 6)", "",
               f"Test accuracy {pct(mr['test_accuracy'])} (always guessing the most common room: "
               f"{pct(mr['majority_room_baseline'])}). Per room: "
               + ", ".join(f"{k} {pct(x)}" for k, x in mr["per_room_accuracy"].items()) + ".", ""]
    if "drift" in r:
        d = r["drift"]
        rows = [[k, pct(x["accuracy"]), num(x["macro_f1"]), num(d["mean_psi_per_day"].get(k)),
                 pct(d["share_features_psi_over_0.25_per_day"].get(k)), num(d["label_js_per_day"].get(k))]
                for k, x in d["accuracy_per_day"].items()]
        md += ["## 13. Drift per day (lecture 6)", "",
               table(["day", "accuracy", "macro-F1", "mean PSI", "features with PSI > 0.25", "label JS divergence"],
                     rows), "",
               f"Spearman correlation of daily accuracy with mean PSI: {d['spearman_accuracy_vs_mean_psi']['rho']} "
               f"(p = {d['spearman_accuracy_vs_mean_psi']['p']}); with label divergence: "
               f"{d['spearman_accuracy_vs_label_js']['rho']} (p = {d['spearman_accuracy_vs_label_js']['p']}). "
               "Most drifting features on the test days: "
               + ", ".join(f"{k} ({x})" for k, x in d["top_drifting_features_test"].items()) + "."
               + (f" Not used by the model: {', '.join(d['top_drifting_not_used_by_model'])}."
                  if d.get("top_drifting_not_used_by_model") else ""), ""]
    return "\n".join(md)


# --- figures ---------------------------------------------------------------------------------

def _style(plt) -> None:
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "text.color": INK, "xtick.color": MUTED,
        "ytick.color": INK2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False, "font.size": 9,
        "font.family": ["DejaVu Sans"], "axes.titlesize": 10, "axes.titleweight": "bold",
        "axes.titlelocation": "left", "axes.axisbelow": True})


def _hbars(ax, labels, values, colors, fmt) -> None:
    y = np.arange(len(labels))
    ax.barh(y, values, color=colors, height=0.6, edgecolor=SURFACE, linewidth=2)
    ax.set_yticks(y, labels)
    if not ax.yaxis_inverted():          # a shared y axis must be inverted once, not twice
        ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    for i, v in enumerate(values):
        ax.text(v, i, " " + fmt(v), va="center", ha="left", color=INK2, fontsize=8)
    ax.set_xlim(0, max(values) * 1.18 if len(values) else 1)


def figures(r: dict, quick: bool) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _style(plt)
    FIG_DIR.mkdir(exist_ok=True)
    tag = "_quick" if quick else ""
    made = []

    m = r["models"]
    keys = [k for k, v in m.items() if isinstance(v, dict) and "test" in v and k != "authors"]
    keys.sort(key=lambda k: -m[k]["test"]["macro_f1"])
    names = [m[k]["name"] for k in keys]
    colors = [SERIES[0] if k == m["chosen"] else (MUTED if m[k]["family"] == "baseline" else "#86b6ef") for k in keys]
    if m.get("authors"):
        names.append("dataset authors (" + pct(m["authors"]["coverage"]) + " of minutes)")
        keys.append("authors")
        colors.append(MUTED)
    fig, axes = plt.subplots(1, 2, figsize=(9, 0.42 * len(keys) + 1.2), sharey=True)
    for ax, metric, title in ((axes[0], "macro_f1", "Test macro-F1"), (axes[1], "accuracy", "Test accuracy")):
        vals = [m[k]["test"][metric] for k in keys]
        _hbars(ax, names, vals, colors, (lambda v: f"{v:.3f}") if metric == "macro_f1" else (lambda v: f"{100 * v:.1f}%"))
        ax.set_title(title)
    fig.suptitle("Models on the test days (dark blue: chosen on validation)", x=0.01, ha="left", fontsize=11,
                 fontweight="bold")
    fig.tight_layout()
    made.append(_save(fig, plt, f"models{tag}.png"))

    panels = [(t, r[k]) for t, k in (("Data sources (LightGBM)", "sources"), ("Representations", "representations"))
              if k in r]
    if panels:
        fig, axes = plt.subplots(1, len(panels), figsize=(9, 3.2))
        axes = np.atleast_1d(axes)
        for ax, (title, res) in zip(axes, panels):
            items = [(k, v["test"]["macro_f1"]) for k, v in res.items() if isinstance(v, dict) and "test" in v]
            _hbars(ax, [k for k, _ in items], [v for _, v in items], SERIES[0], lambda v: f"{v:.3f}")
            ax.set_title(title + ": test macro-F1")
        fig.tight_layout()
        made.append(_save(fig, plt, f"ablation{tag}.png"))

    if "retraining" in r and "drift" in r:
        rt, d = r["retraining"], r["drift"]
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 5), sharex=True, gridspec_kw={"height_ratios": [2, 1]})
        for i, (k, label) in enumerate((("static (trained on days 1-40)", "static (used)"),
                                        ("retrained weekly on all earlier days", "retrained weekly (what-if)"))):
            days = [int(x) for x in rt[k]["per_day"]]
            acc = [rt[k]["per_day"][x]["accuracy"] for x in rt[k]["per_day"]]
            ax1.plot(days, acc, color=SERIES[i], linewidth=2, marker="o", markersize=4, label=label)
            ax1.text(days[-1] + 0.2, acc[-1], label, color=INK2, fontsize=8, va="center")
        ax1.set_ylabel("accuracy")
        ax1.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
        ax1.legend(frameon=False, loc="lower left", fontsize=8)
        ax1.set_title("Accuracy per test day (error-based drift)")
        days = [int(x) for x in d["mean_psi_per_day"] if int(x) >= 48]
        ax2.bar(days, [d["mean_psi_per_day"][str(x)] for x in days], color=SERIES[0], width=0.6)
        ax2.set_title("Mean PSI of the features vs training (P(X) drift)")
        ax2.set_xlabel("dataset day")
        ax2.set_xticks(days)
        fig.tight_layout()
        made.append(_save(fig, plt, f"drift{tag}.png"))

    if "validation" in r:
        v = r["validation"]
        labels, cm = v["confusion_test"]["labels"], np.array(v["confusion_test"]["matrix"])
        from matplotlib.colors import LinearSegmentedColormap
        cmap = LinearSegmentedColormap.from_list("blues", [SURFACE] + BLUES)
        fig, ax = plt.subplots(figsize=(8, 7))
        ax.imshow(cm, cmap=cmap, vmin=0, vmax=1)
        ax.set_xticks(range(len(labels)), labels, rotation=60, ha="right", fontsize=7)
        ax.set_yticks(range(len(labels)), labels, fontsize=7)
        ax.grid(False)
        for i in range(len(labels)):
            for j in range(len(labels)):
                if cm[i, j] >= 0.1:
                    ax.text(j, i, f"{cm[i, j]:.2f}", ha="center", va="center", fontsize=6,
                            color="#ffffff" if cm[i, j] > 0.55 else INK)
        ax.set_xlabel("predicted")
        ax.set_ylabel("true (rows sum to 1)")
        ax.set_title(f"Confusion matrix, {m[m['chosen']]['name']}, test days")
        fig.tight_layout()
        made.append(_save(fig, plt, f"confusion{tag}.png"))

        g = v["unknown_gate"]
        cal = g["calibration_val"]
        fig, ax = plt.subplots(figsize=(6, 3.4))
        ax.plot(cal["confidence"], cal["p_correct"], color=SERIES[0], linewidth=2, drawstyle="steps-post")
        ax.axvline(g["tau"], color=MUTED, linestyle="--", linewidth=1)
        ax.axhline(0.5, color=AXIS, linewidth=0.8)
        ax.text(g["tau"], 0.03, f"  UNKNOWN below {g['tau']:.2f}", color=INK2, fontsize=8)
        ax.set_xlabel("top class probability (confidence)")
        ax.set_ylabel("share correct (validation)")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1.02)
        ax.set_title("When to say UNKNOWN")
        fig.tight_layout()
        made.append(_save(fig, plt, f"confidence{tag}.png"))
    return made


def _save(fig, plt, name: str) -> str:
    path = FIG_DIR / name
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return str(path)


def write_report(r: dict, quick: bool = False) -> None:
    md_file = REPORT_DIR / ("comparison_quick.md" if quick else "comparison.md")
    md_file.write_text(markdown(r))
    made = figures(r, quick)
    print(f"wrote {md_file} and {len(made)} figures in {FIG_DIR}")


if __name__ == "__main__":
    quick = "--quick" in sys.argv
    res = json.loads((REPORT_DIR / ("comparison_quick.json" if quick else "comparison.json")).read_text())
    write_report(res, quick)

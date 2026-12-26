# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AnalyseIBCPFM latency analysis contributors
"""Reproduce single-hop IBC and daily Axelar statistics from public durations."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.special import xlogy
from scipy.stats import linregress

DATA = Path(__file__).resolve().parent / "data" / "latency"
DAY = "send_day_utc"
STAGES = ["A_s", "B_s", "C_s", "total_s"]


def single_hop():
    sends = pd.read_csv(DATA / "single_hop.csv")
    if (sends.isna().any().any() or not sends[DAY].between("2026-06-30", "2026-07-15").all()
            or not sends.elapsed_s.between(0, 86400, inclusive="right").all()
            or not sends.outcome_24h.isin(["ack_result", "ack_unknown", "timeout"]).all()):
        raise ValueError("Unexpected single-hop observation or follow-up")
    rows = []
    for dest, group in sends.groupby("destination"):
        ack = group.loc[group.outcome_24h.str.startswith("ack_"), "elapsed_s"]
        row = dict(destination=dest, sends=len(group), acks=len(ack),
                   timeouts=int(group.outcome_24h.eq("timeout").sum()),
                   ack_unknown=int(group.outcome_24h.eq("ack_unknown").sum()))
        for p in (50, 95, 99):
            row[f"ack_p{p}_s"] = np.percentile(ack, p)
        for t in (30, 60, 120, 300, 600, 3600, 86400):
            row[f"no_ack_by_{t}s"] = len(group) - ack.le(t).sum()
        rows.append(row)
    return pd.DataFrame(rows)


def axelar():
    full = pd.read_csv(DATA / "axelar.csv", float_precision="round_trip")
    extra = full.cohort.eq("extra")
    if (full.cohort.value_counts().to_dict() != {"matched": 644, "extra": 7}
            or len(full) != 651 or not full[DAY].is_monotonic_increasing
            or not full[DAY].between("2026-06-29", "2026-07-16").all()
            or not full.A_s.isna().equals(extra) or not full.B_s.isna().equals(extra)):
        raise ValueError("Unexpected Axelar sample or receipt availability")
    main = full.loc[~extra]
    for values in (full[["C_s", "total_s", "recorded_total_s"]], main[STAGES]):
        if not (np.isfinite(values) & values.gt(0)).all().all():
            raise ValueError("Invalid duration")
    np.testing.assert_allclose(main.A_s + main.B_s + main.C_s, main.total_s, atol=1e-8, rtol=0)
    np.testing.assert_allclose(full.total_s, full.recorded_total_s, atol=.000500001, rtol=0)
    return main, full


def cohorts():
    main, full = axelar()
    for name, data, stages in [("matched", main, STAGES), ("supplement", full, STAGES[2:])]:
        yield name, data, stages
        yield name + "_omit6", data.loc[data.C_s < 384], stages


def daily_fit(data, stage):
    days = data.groupby(DAY)[stage].agg(["count", "mean", "std"])
    if len(days) != 18 or days["count"].min() < 2:
        raise ValueError("Each UTC day needs at least two transfers")
    # Durations are in seconds; xlogy implements the limiting value at zero.
    days["x_s"] = xlogy(days["std"], days["std"])
    fit = linregress(days.x_s, days["mean"])
    return days, fit


def reassign(data, stages):
    """Reassign complete rows to fixed daily sample sizes, never stages separately."""
    values = data[stages].to_numpy()
    cuts = data.groupby(DAY).size().cumsum().to_numpy()[:-1]

    def correlations(indices):
        groups = np.split(values[indices], cuts, axis=1)
        means = np.stack([g.mean(axis=1) for g in groups], axis=1)
        sd = np.stack([g.std(axis=1, ddof=1) for g in groups], axis=1)
        x = xlogy(sd, sd)
        x -= x.mean(axis=1, keepdims=True)
        means -= means.mean(axis=1, keepdims=True)
        return (x * means).sum(axis=1) / np.sqrt((x*x).sum(axis=1) * (means*means).sum(axis=1))

    idx = np.arange(len(data))
    shifts = correlations((idx[:, None] + idx) % len(data))
    rng = np.random.default_rng(11229575)
    random = np.concatenate([correlations(rng.permuted(np.tile(idx, (250, 1)), axis=1))
                             for _ in range(40)])
    for method, sample in [("rotate", shifts[1:]), ("shuffle", random)]:
        for k, stage in enumerate(stages):
            low, median, high = np.quantile(sample[:, k], [.025, .5, .975])
            yield dict(stage=stage, method=method, reps=len(sample), observed=shifts[0, k],
                       q025=low, median=median, q975=high,
                       share_ge_observed=(sample[:, k] >= shifts[0, k]).mean())


def scatter(out, name, panels, results):
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), layout="constrained")
    for label, ax, key in zip("abcd", axes.flat, panels):
        days, fit = results[key]
        x = days.x_s
        limits = np.array([x.min(), x.max()])
        ax.scatter(x, days["mean"], color="#1f77b4", s=38)
        ax.plot(limits, fit.intercept + fit.slope * limits, "--", color="#c5482b",
                label=f"Corr. Coef.: {fit.rvalue:.3f}")
        stage = "Total" if key[1] == "total_s" else "Interval " + key[1][0]
        ax.set(title=f"({label}) {stage} (n = {days['count'].sum()}, 18 days)",
               xlabel=r"$s \ln(s / 1\,\mathrm{s})$ [s]", ylabel="Daily mean [s]")
        ax.legend(frameon=False)
    for ext in ("pdf", "png"):
        fig.savefig(out / f"{name}.{ext}", dpi=300)
    plt.close(fig)


def run(out, references=False, paper=False):
    out.mkdir(parents=True)
    direct = single_hop()
    direct.to_csv(out / "single_hop_summary.csv", index=False)
    print(direct.to_string(index=False))
    results, fits, daily, reference = {}, [], [], []
    for group, data, stages in cohorts():
        for stage in stages:
            days, fit = results[group, stage] = daily_fit(data, stage)
            daily.append(days.assign(group=group, stage=stage))
            fits.append(dict(group=group, n=len(data), stage=stage, days=len(days),
                             slope=fit.slope, intercept_s=fit.intercept, corr_coef=fit.rvalue))
        if references:
            reference.extend(dict(group=group, n=len(data), **r) for r in reassign(data, stages))
    pd.concat(daily).to_csv(out / "daily.csv")
    table = pd.DataFrame(fits)
    table.to_csv(out / "correlations.csv", index=False)
    print(table.to_string(index=False))
    if references:
        pd.DataFrame(reference).to_csv(out / "reassignment.csv", index=False)
    scatter(out, "daily_correlation", [("matched", k) for k in STAGES], results)
    scatter(out, "sensitivity", [(g, k) for k in STAGES[2:]
                                 for g in ("matched", "matched_omit6")], results)
    if paper:
        # Original Table 6 uses the separately recorded millisecond total.
        from draw_axelar import diagnostics, observed
        main, _ = axelar()
        v = main[["A_s", "B_s", "C_s", "recorded_total_s"]].copy()
        v.columns = ["A", "B", "C", "total"]
        observed(v, out)
        diagnostics(out, v)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--references", action="store_true", help="Run rotations and 10,000 shuffles")
    parser.add_argument("--paper", action="store_true", help="Also reconstruct Figs. 7-9 and Tables 6-7")
    args = parser.parse_args()
    run(args.out, args.references, args.paper)

"""Reconstruct Axelar diagnostics. No identifiers are exported."""

import argparse
from itertools import combinations
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import gumbel_r, ks_1samp, norm

from fit_interval_b import durations, fit

B_FILE = Path(__file__).resolve().parent / "data/interval_b.csv"
C_FILE = B_FILE.with_name("interval_c_counts.csv")


def c_samples():
    # Exact observed durations, not bin centers. The expanded sample contains
    # the 644 primary records once, plus seven with no Axelar receipt time.
    table = pd.read_csv(C_FILE)
    seconds = table["interval_c_s"].to_numpy()
    counts = table[["matched_count", "missing_receipt_count"]].to_numpy()
    if (not np.issubdtype(counts.dtype, np.integer) or (counts < 0).any()
            or counts.sum(axis=0).tolist() != [644, 7]
            or not np.isfinite(seconds).all() or (seconds <= 0).any()
            or not (np.diff(seconds) > 0).all()):
        raise ValueError("Invalid interval C frequency table")
    return (np.repeat(seconds, counts[:, 0]).astype(float),
            np.repeat(seconds, counts.sum(axis=1)).astype(float))


def components(path):
    # Validate both cohort membership and the multiset of measured B durations.
    np.testing.assert_allclose(durations(path), durations(B_FILE), atol=1e-9, rtol=0)
    raw = pd.read_csv(path, dtype=str)
    ok = raw.loc[raw.ibc_match_status == "ok"]
    main_c, expanded_c = c_samples()
    all_c = (pd.to_datetime(raw.contract_call_executed_time, format="ISO8601", utc=True)
             - pd.to_datetime(raw.approval_time, format="ISO8601", utc=True)).dt.total_seconds()
    np.testing.assert_array_equal(np.sort(all_c), expanded_c)
    send, recv, approval, execution = [
        pd.to_datetime(ok[k], format="ISO8601", utc=True) for k in
        ("packet_timestamp", "axelar_recv_time", "approval_time", "contract_call_executed_time")
    ]
    v = pd.DataFrame({k: (end - start).dt.total_seconds() for k, start, end in
                      [("A", send, recv), ("B", recv, approval), ("C", approval, execution),
                       ("total", send, execution)]})
    if not (np.isfinite(v) & (v > 0)).all().all():
        raise ValueError("Invalid transfer durations")
    np.testing.assert_allclose(v.A + v.B + v.C, v.total, atol=1e-8, rtol=0)
    np.testing.assert_array_equal(np.sort(v.C), main_c)
    # Table 6 uses the recorded millisecond end-to-end value, not the
    # subtraction of higher-precision timestamps. Check both before plotting.
    recorded = ok["source_to_cce_seconds"].astype(float)
    diff = (v.total - recorded).abs().max()
    np.testing.assert_allclose(v.total, recorded, rtol=0, atol=.000500001)
    print(f"Median total (timestamp subtraction / recorded): {v.total.median():.9f} / "
          f"{recorded.median():.9f} s; max absolute difference: {diff:.9f} s")
    v["total"] = recorded
    return v


def observed(v, out):
    stats = v.describe(percentiles=[.50, .95, .99]).T
    stats.to_csv(out / "table6.tsv", sep="\t")
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), layout="constrained")
    for ax, k, width, label in zip(axes.flat, v, [.25, 5, 12, 10],
                                   ["(a) A", "(b) B", "(c) C", "(d) End-to-end"]):
        y = v[k].to_numpy()
        edges = np.arange(int(y.max() // width) + 2) * width
        ax.hist(y, bins=edges, color="0.35")
        ax.set(xlabel="Latency [s]", ylabel="Frequency", title=label, xlim=(0, edges[-1]))
        ax.text(.97, .97, f"N = {len(y)}\nMean = {y.mean():.2f} s\nMedian = {np.median(y):.2f} s",
                transform=ax.transAxes, ha="right", va="top")
    fig.savefig(out / "fig7.png", dpi=300)
    plt.close(fig)
    fig, axes = plt.subplots(1, 3, figsize=(12, 4), layout="constrained")
    correlations = []
    for ax, (x, y) in zip(axes, combinations("ABC", 2)):
        ax.scatter(v[x], v[y], color="black", s=10, alpha=.38, linewidths=0)
        ax.set(xlabel=f"Interval {x} [s]", ylabel=f"Interval {y} [s]")
        correlations.append(dict(pair=x + "-" + y, pearson=v[x].corr(v[y]),
                                 spearman=v[x].corr(v[y], method="spearman")))
    pd.DataFrame(correlations).to_csv(out / "table7.tsv", sep="\t", index=False)
    fig.savefig(out / "fig8.png", dpi=300)
    plt.close(fig)


def gaussian(y):
    # Independent reconstruction, not the original optimizer configuration.
    # Initialize two one-dimensional Lloyd clusters at the observed extremes.
    centers = np.array([y.min(), y.max()])
    for _ in range(100):
        labels = abs(y[:, None] - centers).argmin(axis=1)
        update = np.array([y[labels == j].mean() for j in range(2)])
        if np.array_equal(centers, update):
            break
        centers = update
    responsibilities = np.eye(2)[labels]
    previous = -np.inf
    for step in range(1000):
        n = responsibilities.sum(axis=0)
        weights = n / len(y)
        means = y @ responsibilities / n
        sd = np.sqrt((responsibilities * (y[:, None] - means)**2).sum(axis=0) / n + 1e-6)
        parts = np.log(weights) + norm.logpdf(y[:, None], means, sd)
        log_total = np.logaddexp(parts[:, 0], parts[:, 1])
        ll = log_total.sum()
        if abs(ll - previous) < 1e-9:
            break
        responsibilities = np.exp(parts - log_total[:, None])
        previous = ll
    else:
        raise RuntimeError("Gaussian EM did not converge")
    cdf = lambda x: norm.cdf(x[:, None], means, sd) @ weights
    return dict(model="norm", short_weight=weights[0], loc_short=means[0],
                scale_short=sd[0], loc_long=means[1], scale_long=sd[1],
                AIC=10-2*ll, BIC=5*np.log(len(y))-2*ll, KS=ks_1samp(y, cdf).statistic)


def mixture(row, function, x):
    q = row["short_weight"]
    return (q * function(x, row["loc_short"], row["scale_short"]) +
            (1-q) * function(x, row["loc_long"], row["scale_long"]))


def fitted_panel(ax, data, row, family, width, title):
    edges = np.arange(int(data.max() // width) + 2) * width
    ax.hist(data, bins=edges, density=True, color="0.8")
    x = np.linspace(0, edges[-1], 3000)
    ax.plot(x, mixture(row, family.pdf, x), color="black", linewidth=1.5)
    ax.set(xlabel="Latency [s]", ylabel="Probability density [1/s]", xlim=(0, edges[-1]),
           title=title)


def interval_c(out):
    main, expanded = c_samples()
    results = []
    for role, y, filename in [("primary", main, "fig9c"),
                              ("sensitivity", expanded, "supplement_interval_c")]:
        row = gaussian(y)
        stats = dict(role=role, n=len(y), missing_receipt=len(y)-len(main),
                     mean_s=y.mean(), median_s=np.median(y), p99_s=np.percentile(y, 99),
                     **row)
        results.append(stats)
        fig, ax = plt.subplots(figsize=(8, 6), layout="constrained")
        fitted_panel(ax, y, row, norm, 12, "")
        ax.text(.97, .95, f"Interval C: {role} (n = {len(y)})\n"
                f"AIC = {row['AIC']:.1f}\nBIC = {row['BIC']:.1f}\nKS = {row['KS']:.4f}",
                transform=ax.transAxes, ha="right", va="top")
        fig.savefig(out / f"{filename}.png", dpi=300)
        fig.savefig(out / f"{filename}.pdf")
        plt.close(fig)
    table = pd.DataFrame(results)
    table.to_csv(out / "interval_c.tsv", sep="\t", index=False)
    print(table[["role", "n", "missing_receipt", "AIC", "BIC", "KS"]].to_string(index=False))


def diagnostics(out, v=None):
    y = durations(B_FILE)
    panel = [("(a) B", y, fit(y, gumbel_r), gumbel_r, 2)]
    if v is not None:
        for key, values, width in [("(b) B+C", v.B + v.C, 5), ("(c) C", v.C, 12)]:
            x = values.to_numpy()
            panel.append((key, x, gaussian(x), norm, width))
    fig, axes = plt.subplots(2 if v is not None else 1, 2, figsize=(11, 8 if v is not None else 4.4),
                             layout="constrained")
    results = []
    for ax, (name, data, row, family, width) in zip(axes.flat, panel):
        results.append(dict(panel=name, role="primary", n=len(data), **{k: row[k] for k in (
            "model", "short_weight", "loc_short", "scale_short", "loc_long", "scale_long",
            "AIC", "BIC", "KS")}))
        fitted_panel(ax, data, row, family, width, f"{name} (n = {len(data)})")
    p = (np.arange(len(y)) + .5) / len(y)
    q = [brentq(lambda t: mixture(panel[0][2], gumbel_r.cdf, t) - prob, -1000, 2000) for prob in p]
    ax = axes.flat[-1]
    ax.scatter(q, y, s=10, color="black", alpha=.48)
    lim = [min(q[0], y[0]), max(q[-1], y[-1])]
    ax.plot(lim, lim, "--", color="0.35")
    ax.set(xlabel="Fitted quantile [s]", ylabel="Observed quantile [s]", title="(d) B: Q-Q")
    fig.savefig(out / ("fig9.png" if v is not None else "fig9_ad.png"), dpi=300)
    plt.close(fig)
    table = pd.DataFrame(results)
    table.to_csv(out / "fits.tsv", sep="\t", index=False)
    print(table[["panel", "AIC", "BIC", "KS"]].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source", type=Path, help="651-row source; only 644 matched rows enter main analyses")
    mode.add_argument("--interval-c", action="store_true", help="Public C only: primary and sensitivity fits")
    args = parser.parse_args()
    values = components(args.source) if args.source else None
    args.out.mkdir()
    if args.interval_c:
        interval_c(args.out)
    else:
        if values is not None:
            observed(values, args.out)
        diagnostics(args.out, values)

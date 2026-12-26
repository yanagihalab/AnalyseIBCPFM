"""Re-fit two location-scale mixtures to Axelar receipt-to-approval delays."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
from scipy.stats import gumbel_r, ks_1samp, norm


def durations(path):
    data = pd.read_csv(path, dtype=str)
    if list(data.columns) == ["interval_b_s"]:
        seconds = data["interval_b_s"].to_numpy(dtype=float)
    else:
        if (len(data) != 651 or not data.command_id.is_unique or data.command_id.isna().any()
                or data.duplicated(["packet_src_channel", "packet_dst_channel", "packet_sequence"]).any()
                or data.ibc_match_status.value_counts().to_dict() != {"ok": 644, "rpc_error": 7}):
            raise ValueError("Unexpected input cohort or duplicate identifier")
        ok = data.ibc_match_status.eq("ok")
        if not ok.equals(data.axelar_recv_time.notna()):
            raise ValueError("Receipt timestamp availability conflicts with match status")
        receipt = pd.to_datetime(data.loc[ok, "axelar_recv_time"], utc=True, format="ISO8601")
        approval = pd.to_datetime(data.loc[ok, "approval_time"], utc=True, format="ISO8601")
        seconds = (approval - receipt).dt.total_seconds().to_numpy()
    if len(seconds) != 644 or not (np.isfinite(seconds) & (seconds > 0)).all():
        raise ValueError("Expected 644 positive finite delays in seconds")
    return np.sort(seconds)


def fit(y, family):
    def unpack(z):
        return expit(z[0]), z[1], np.exp(z[2]), z[3], np.exp(z[4])

    def loss(z):
        weight, a, s, b, t = unpack(z)
        return -np.logaddexp(np.log(weight) + family.logpdf(y, a, s),
                             np.log1p(-weight) + family.logpdf(y, b, t)).sum()

    solutions = []
    for a, b, scale in [(30, 60, 10), (40, 72, 15), (33, 55, 9), (45, 85, 13),
                        (37, 65, 12), (45, 120, 20), (28, 62, 8), (32, 75, 6)]:
        result = minimize(loss, [0, a, np.log(scale), b, np.log(scale)], method="L-BFGS-B",
                          bounds=[(-8, 8), (0, 180), (-1, 5), (0, 180), (-1, 5)],
                          options={"ftol": 1e-13, "maxiter": 800})
        if result.success and np.isfinite(result.fun):
            solutions.append(result)
    if not solutions:
        raise RuntimeError(f"No converged {family.name} solution")
    best = min(solutions, key=lambda r: r.fun)
    weight, a, s, b, t = unpack(best.x)
    if a > b:
        weight, a, s, b, t = 1 - weight, b, t, a, s
    short = np.log(weight) + family.logpdf(y, a, s)
    long = np.log1p(-weight) + family.logpdf(y, b, t)
    cdf = lambda x: weight * family.cdf(x, a, s) + (1 - weight) * family.cdf(x, b, t)
    return dict(model=family.name, short_weight=weight, loc_short=a, scale_short=s,
                loc_long=b, scale_long=t, AIC=2 * best.fun + 10,
                BIC=2 * best.fun + 5 * np.log(y.size), KS=ks_1samp(y, cdf).statistic,
                short_n=int((short >= long).sum()), long_n=int((short < long).sum()),
                starts_converged=len(solutions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Matched-route CSV or one-column interval_b_s CSV")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    y = durations(args.input)
    families = [gumbel_r, norm]
    results = [fit(y, family) for family in families]
    args.out.mkdir()
    pd.DataFrame({"interval_b_s": y}).to_csv(args.out / "interval_b.csv", index=False,
                                             float_format="%.9f")
    frame = pd.DataFrame(results)
    frame.to_csv(args.out / "mixture.tsv", index=False, sep="\t")
    print(frame[["model", "AIC", "BIC", "KS", "short_n", "long_n"]].to_string(index=False))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 6), layout="constrained")
    ax.hist(y, bins=np.arange(0, y.max() + 2, 2), density=True, color="0.82", label="Observed")
    x = np.linspace(0, y.max(), 1000)
    for family, row, style in zip(families, results, ["-", "--"]):
        q = row["short_weight"]
        pdf = q * family.pdf(x, row["loc_short"], row["scale_short"])
        pdf += (1 - q) * family.pdf(x, row["loc_long"], row["scale_long"])
        ax.plot(x, pdf, style, color="black", label=family.name)
    ax.set(xlabel="Interval B [s]", ylabel="Probability density [1/s]", xlim=(0, None))
    ax.legend(frameon=False)
    fig.savefig(args.out / "interval_b.png", dpi=300)
    plt.close(fig)


if __name__ == "__main__":
    main()

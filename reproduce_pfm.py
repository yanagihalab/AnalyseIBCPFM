"""Check the public Osmosis PFM snapshot and optionally render its distribution."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import scoreatpercentile
from statsmodels.distributions.empirical_distribution import ECDF


DATA = Path(__file__).resolve().parent / "output" / "osmosis_pfm_trace"


def check_snapshot():
    rows = pd.read_csv(DATA / "pfm_terminal_status.csv", keep_default_na=False)
    keys = ["packet_src_port", "packet_src_channel", "packet_sequence"]
    if rows[keys].eq("").any().any() or rows.duplicated(keys).any():
        raise ValueError("Missing or duplicate source packet identifier")
    ack = rows["terminal_event"].eq("acknowledge_packet")
    pending = rows["terminal_event"].eq("") & rows["status"].eq("pending")
    if (len(rows), int(ack.sum()), int(pending.sum())) != (2873, 2868, 5):
        raise ValueError("Unexpected packet counts for the published snapshot")
    times = rows.loc[ack, "delta_seconds"].to_numpy(dtype=float)
    if not np.isfinite(times).all() or (times <= 0).any():
        raise ValueError("Expected positive, finite durations for every ACK")

    # The historical table calls ACK rows 'success'; no payload test is implied.
    reference = pd.read_csv(DATA / "pfm_completion_time_stats.csv").set_index("status")
    values = {
        "count": times.size,
        "delta_seconds_median": np.median(times),
        "delta_seconds_mean": np.mean(times),
        "delta_seconds_p90": np.percentile(times, 90, method="linear"),
        "delta_seconds_p99": np.percentile(times, 99, method="linear"),
    }
    for key, value in values.items():
        expected = reference.at["success", key]
        if not np.isclose(value, expected, rtol=0, atol=1e-8):
            raise ValueError(f"{key}: computed {value}, expected {expected}")
    np.testing.assert_allclose(
        scoreatpercentile(times, [50, 90, 99], interpolation_method="fraction"),
        np.percentile(times, [50, 90, 99], method="linear"),
        rtol=0, atol=1e-8,
    )

    # Evaluate the left limit at each observed duration to retain ties in P(T >= t).
    seconds, frequencies = np.unique(times, return_counts=True)
    at_least = np.cumsum(frequencies[::-1])[::-1]
    survival = 1.0 - ECDF(times, side="left")(seconds)
    np.testing.assert_allclose(survival, at_least / times.size, rtol=0, atol=1e-12)
    print(f"packets={len(rows)} ACK={times.size} pending={pending.sum()}")
    for key, value in values.items():
        print(f"{key}={value:.9f}" if key != "count" else f"{key}={value}")
    print(f"CCDF verified at {seconds.size} unique durations; >=600 s: {(times >= 600).sum()}")
    return times, seconds, survival


def plot(path, times, seconds, survival):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(12, 9), layout="constrained")
    for ax, (lo, hi, bins) in zip(axes.flat, [(0, 150, 40), (0, 600, 60), (1, 1000, 70)]):
        sample = times[(times >= lo) & (times <= hi)]
        ax.hist(sample, bins=bins)
        ax.set_xlim(lo, hi)
        ax.set_ylabel("Frequency")
    axes[1, 0].set_yscale("log")
    tail = axes[1, 1]
    tail.step(seconds, survival * 100, where="pre")
    tail.set(xscale="log", yscale="log", ylabel="Exceedance probability [%]")
    for ax in axes.flat:
        ax.set_xlabel("PFM transfer time [s]")
    with path.open("xb") as target:
        fig.savefig(target, format="png", dpi=300)
    plt.close(fig)
    print(f"Saved {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--figure", type=Path, help="Optional new PNG path (will not overwrite)")
    args = parser.parse_args()
    if args.figure and args.figure.suffix.lower() != ".png":
        parser.error("--figure requires a .png path")
    result = check_snapshot()
    if args.figure:
        plot(args.figure, *result)


if __name__ == "__main__":
    main()

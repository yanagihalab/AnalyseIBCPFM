"""Replot Fig. 5 and a distinct, same-period direct IBC comparison."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from reproduce_pfm import DATA

ROOT = Path(__file__).resolve().parent


def routes(out):
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.4), layout="constrained")
    for ax, kind, caption in zip(axes, ("terminal", "intermediate"),
                                 ("(a) Final destination", "(b) Intermediate chain")):
        counts = pd.read_csv(DATA / "plots_pies" / f"pie_{kind}_counts.csv", index_col=0)["count"]
        if counts.sum() != 2873 or not counts.index.is_unique or (counts < 0).any():
            raise ValueError(f"Unexpected {kind} counts")
        pct = 100 * counts / counts.sum()
        ax.barh(counts.index, pct, color="0.35")
        ax.invert_yaxis()
        ax.set_xlim(0, 60)
        ax.set_xlabel("Share of PFM sends [%]")
        ax.set_title(caption, fontsize=12)
        ax.bar_label(ax.containers[0], fmt="%.1f", padding=3)
        print(kind, "N =", counts.sum(), "largest two named shares:",
              pct.drop("Other").nlargest(2).round(1).to_dict())
    fig.savefig(out / "fig5.png", dpi=300)
    plt.close(fig)


def direct(out):
    data = pd.read_csv(ROOT / "data/direct_ack_bins.csv")
    x = data.left_s.to_numpy()
    if not np.array_equal(x, np.arange(86)):
        raise ValueError("Expected one-second bins from 0 to 86")
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), layout="constrained", sharey=True)
    for ax, name, column, sent, ack in zip(axes, ["Cosmos Hub", "Celestia"],
                                           ["hub", "celestia"], [5806, 1234], [5806, 1233]):
        y = data[column].to_numpy()
        if y.sum() != ack or (y < 0).any() or not np.issubdtype(y.dtype, np.integer):
            raise ValueError(f"Unexpected {column} counts")
        ax.bar(x, y * 100 / ack, width=1, align="edge", color="0.3")
        ax.set(xlim=(0, 86), xlabel="Send-to-ACK time [s]")
        ax.set_title(f"Osmosis to {name}", fontsize=12)
        ax.text(.97, .95, f"ACK within 24 h: {ack:,}/{sent:,}", ha="right",
                va="top", transform=ax.transAxes)
    axes[0].set_ylabel("Share of observed ACKs [%]")
    fig.savefig(out / "direct_comparison.png", dpi=300)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    output = parser.parse_args().out
    output.mkdir()
    routes(output)
    direct(output)

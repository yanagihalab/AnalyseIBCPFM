#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

import numpy as np
import pandas as pd


# -------------------------
# prefix -> chain label
# -------------------------
PREFIX_TO_CHAIN: Dict[str, str] = {
    "celestia1": "Celestia",
    "cosmos1": "Cosmos Hub",
    "osmo1": "Osmosis",
    "stride1": "Stride",
    "neutron1": "Neutron",
    "juno1": "Juno",
    "terra1": "Terra",
    "axelar1": "Axelar",
    "evmos1": "Evmos",
    "secret1": "Secret",
    "inj1": "Injective",
    "core1": "Coreum",
    "bbn1": "Band",
    "kava1": "Kava",
    "mantra1": "Mantrachain",
    "zig1": "Zigzag",
    "noble1": "Noble",
    "nolus1": "Nolus",
    "milk1": "MilkyWay",
    "pb1": "Provenance",
    "orai1": "Oraichain(?)",
    "sunrise1": "Sunrise(?)",
    "dungeon1": "Dungeon(?)",
    "elys1": "Elys",
    "archway1": "Archway",
    "bze1": "BeeZee(?)",
    "umee1": "Umee",
    "stars1": "Stargaze",
    "dydx1": "dYdX",
    "dym1": "Dymension",
    "haqq1": "Haqq",
    "xion1": "Xion",
    "init1": "Initia",
    "swth1": "Switcheo",
    "pryzm1": "Pryzm",
    "penumbra1": "Penumbra",
    "xpla1": "XPLA",
    "wormhole1": "Wormhole",
    "agoric1": "Agoric",
    "sei1": "Sei",
    "nibi1": "Nibiru",
    "canto1": "Canto",
    "comdex1": "Comdex",
    "quick1": "Quicksilver",
    "persistence1": "Persistence",
    "lava@1": "Lava@1",
}

RE_BECH32_PREFIX = re.compile(r"^([a-z0-9]{1,20}1)")

def bech32_prefix(addr: str) -> str:
    a = (addr or "").strip()
    m = RE_BECH32_PREFIX.match(a)
    return m.group(1) if m else ""

def chain_label_by_addr(addr: str) -> str:
    """
    - 既知prefix: チェーン名
    - 未知prefix: Unknown(<prefix>)
    - bech32でない: Unknown(no_bech32)
    - lava@1...: Lava@1
    """
    a = (addr or "").strip()
    if not a:
        return "Unknown"
    if a.startswith("lava@1"):
        return PREFIX_TO_CHAIN.get("lava@1", "Lava@1")
    pfx = bech32_prefix(a)
    if pfx in PREFIX_TO_CHAIN:
        return PREFIX_TO_CHAIN[pfx]
    if pfx:
        return f"Unknown({pfx})"
    return "Unknown(no_bech32)"


# -------------------------
# utilities
# -------------------------
def q(v: np.ndarray, p: float) -> float:
    if v.size == 0:
        return float("nan")
    return float(np.quantile(v, p))

def safe_read_csv(p: Path) -> pd.DataFrame:
    if not p.exists():
        raise SystemExit(f"[ERROR] not found: {p}")
    return pd.read_csv(p)

def find_trace_dir(cli_dir: Optional[str]) -> Path:
    if cli_dir:
        d = Path(cli_dir).expanduser().resolve()
        if not d.exists():
            raise SystemExit(f"[ERROR] trace dir not found: {d}")
        return d

    # 1) current directory
    cwd = Path(".").resolve()
    if (cwd / "pfm_send_packets.csv").exists() and (cwd / "pfm_terminal_status.csv").exists():
        return cwd

    # 2) common layout from Analyse_COSMOS/BC
    # (not used if already in output dir)
    cand = (cwd / "../output/osmosis_pfm_trace").resolve()
    if (cand / "pfm_send_packets.csv").exists() and (cand / "pfm_terminal_status.csv").exists():
        return cand

    raise SystemExit("[ERROR] cannot locate trace dir. Run in trace dir or pass --trace-dir.")


def build_terminal_deltas_filled(df_send: pd.DataFrame, df_term: pd.DataFrame) -> pd.DataFrame:
    """
    JOIN:
      pfm_terminal_status.csv (send_height, send_tx_index, status, terminal_height, delta_seconds, ...)
      + pfm_send_packets.csv  (hop1_receiver_chain, forward_channel, forward_receiver, packet_sequence, ...)
    Key: (send_height, send_tx_index)

    Output:
      terminal_deltas_filled.csv 相当（この後の全集計のベース）
    """
    # normalize key types
    for c in ["send_height", "send_tx_index"]:
        if c not in df_send.columns or c not in df_term.columns:
            raise SystemExit(f"[ERROR] missing join key column: {c}")
        df_send[c] = pd.to_numeric(df_send[c], errors="coerce").astype("Int64")
        df_term[c] = pd.to_numeric(df_term[c], errors="coerce").astype("Int64")

    # pick delta col (compat)
    delta_col = None
    for c in ["delta_seconds", "delta_seconds_calc"]:
        if c in df_term.columns:
            delta_col = c
            break
    if delta_col is None:
        raise SystemExit("[ERROR] delta_seconds column not found in pfm_terminal_status.csv")

    # filter terminal-like with delta_seconds available
    df_term2 = df_term.copy()
    df_term2[delta_col] = pd.to_numeric(df_term2[delta_col], errors="coerce")
    df_term2 = df_term2[df_term2["status"].isin(["success", "timeout", "pending", "no_packet_id"])] if "status" in df_term2.columns else df_term2

    merged = df_term2.merge(df_send, on=["send_height", "send_tx_index"], how="left", suffixes=("_term", ""))

    # build terminal_chain (from forward_receiver)
    if "forward_receiver" in merged.columns:
        merged["terminal_chain"] = merged["forward_receiver"].astype(str).map(chain_label_by_addr)
    else:
        merged["terminal_chain"] = "Unknown"

    # intermediate_chain: prefer hop1_receiver_chain then infer from hop1_receiver
    if "hop1_receiver_chain" in merged.columns:
        merged["intermediate_chain"] = merged["hop1_receiver_chain"].astype(str).replace({"": "Unknown"})
    elif "hop1_receiver" in merged.columns:
        merged["intermediate_chain"] = merged["hop1_receiver"].astype(str).map(chain_label_by_addr)
    else:
        merged["intermediate_chain"] = "Unknown"

    # forward_channel might be missing/empty
    if "forward_channel" not in merged.columns:
        merged["forward_channel"] = ""
    merged["forward_channel"] = merged["forward_channel"].fillna("").astype(str)

    merged["forward_key"] = merged["intermediate_chain"].astype(str) + ":" + merged["forward_channel"].astype(str)
    merged["delta_seconds_used"] = merged[delta_col]

    return merged


def make_delay_by_intermediate_and_terminal(df: pd.DataFrame) -> pd.DataFrame:
    """
    group by (forward_key, intermediate_chain, terminal_chain)
    compute count and quantiles
    """
    x = df.copy()
    x["delta_seconds_used"] = pd.to_numeric(x["delta_seconds_used"], errors="coerce")
    x = x[x["status"].isin(["success", "timeout"])] if "status" in x.columns else x
    x = x.dropna(subset=["delta_seconds_used"])

    keys = ["forward_key", "intermediate_chain", "terminal_chain"]
    g = x.groupby(keys)["delta_seconds_used"]

    out = pd.DataFrame({
        "forward_key": g.size().index.get_level_values(0),
        "intermediate_chain": g.size().index.get_level_values(1),
        "terminal_chain": g.size().index.get_level_values(2),
        "count": g.size().values,
        "p50_seconds": g.apply(lambda s: q(s.to_numpy(), 0.50)).values,
        "p90_seconds": g.apply(lambda s: q(s.to_numpy(), 0.90)).values,
        "p99_seconds": g.apply(lambda s: q(s.to_numpy(), 0.99)).values,
        "max_seconds": g.max().values,
    }).sort_values(["count", "p99_seconds"], ascending=[False, False])

    return out


def make_forward_key_ranking(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    x["delta_seconds_used"] = pd.to_numeric(x["delta_seconds_used"], errors="coerce")
    x = x[x["status"].isin(["success", "timeout"])] if "status" in x.columns else x
    x = x.dropna(subset=["delta_seconds_used"])

    g = x.groupby("forward_key")["delta_seconds_used"]

    out = pd.DataFrame({
        "forward_key": g.size().index,
        "count": g.size().values,
        "p50_seconds": g.apply(lambda s: q(s.to_numpy(), 0.50)).values,
        "p90_seconds": g.apply(lambda s: q(s.to_numpy(), 0.90)).values,
        "p99_seconds": g.apply(lambda s: q(s.to_numpy(), 0.99)).values,
        "max_seconds": g.max().values,
    })
    out["impact_score"] = out["count"] * out["p99_seconds"]

    out["rank_by_count"] = out["count"].rank(ascending=False, method="min").astype(int)
    out["rank_by_p99"] = out["p99_seconds"].rank(ascending=False, method="min").astype(int)
    out["rank_by_impact"] = out["impact_score"].rank(ascending=False, method="min").astype(int)

    out = out.sort_values(["rank_by_impact", "rank_by_p99", "rank_by_count"], ascending=True)
    return out


def make_forward_channel_ranking(df: pd.DataFrame) -> pd.DataFrame:
    """
    参考：forward_channel 単体（別チェーンの channel-N が混ざり得る）
    """
    x = df.copy()
    x["delta_seconds_used"] = pd.to_numeric(x["delta_seconds_used"], errors="coerce")
    x = x[x["status"].isin(["success", "timeout"])] if "status" in x.columns else x
    x = x.dropna(subset=["delta_seconds_used"])
    x = x[x["forward_channel"].astype(str).str.strip() != ""]

    g = x.groupby("forward_channel")["delta_seconds_used"]

    out = pd.DataFrame({
        "forward_channel": g.size().index,
        "count": g.size().values,
        "p50_seconds": g.apply(lambda s: q(s.to_numpy(), 0.50)).values,
        "p90_seconds": g.apply(lambda s: q(s.to_numpy(), 0.90)).values,
        "p99_seconds": g.apply(lambda s: q(s.to_numpy(), 0.99)).values,
        "max_seconds": g.max().values,
    })
    out["impact_score"] = out["count"] * out["p99_seconds"]

    out["rank_by_count"] = out["count"].rank(ascending=False, method="min").astype(int)
    out["rank_by_p99"] = out["p99_seconds"].rank(ascending=False, method="min").astype(int)
    out["rank_by_impact"] = out["impact_score"].rank(ascending=False, method="min").astype(int)

    out = out.sort_values(["rank_by_impact", "rank_by_p99", "rank_by_count"], ascending=True)
    return out


def make_top_long_delays(df: pd.DataFrame, top_n: int) -> pd.DataFrame:
    x = df.copy()
    x["delta_seconds_used"] = pd.to_numeric(x["delta_seconds_used"], errors="coerce")
    x = x[x["status"].isin(["success", "timeout"])] if "status" in x.columns else x
    x = x.dropna(subset=["delta_seconds_used"])

    # build example id
    x["example_id"] = x["send_height"].astype(str) + ":" + x["send_tx_index"].astype(str)
    if "packet_src_channel" in x.columns and "packet_sequence" in x.columns:
        x["packet_id_short"] = x["packet_src_channel"].astype(str) + "/" + x["packet_sequence"].astype(str)
    else:
        x["packet_id_short"] = ""

    cols = [
        "delta_seconds_used", "delta_blocks", "status",
        "send_height", "send_tx_index", "terminal_height",
        "forward_key", "intermediate_chain", "terminal_chain",
        "forward_channel", "forward_receiver",
        "packet_id_short", "example_id",
    ]
    cols = [c for c in cols if c in x.columns]

    out = x.sort_values("delta_seconds_used", ascending=False).head(top_n)[cols].copy()
    out = out.rename(columns={"delta_seconds_used": "delta_seconds"})
    return out


def make_long_delay_breakdown(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    x["delta_seconds_used"] = pd.to_numeric(x["delta_seconds_used"], errors="coerce")
    x = x[x["status"].isin(["success", "timeout"])] if "status" in x.columns else x
    x = x.dropna(subset=["delta_seconds_used"])

    # example id
    x["example_id"] = x["send_height"].astype(str) + ":" + x["send_tx_index"].astype(str)
    if "packet_src_channel" in x.columns and "packet_sequence" in x.columns:
        x["packet_id_short"] = x["packet_src_channel"].astype(str) + "/" + x["packet_sequence"].astype(str)
    else:
        x["packet_id_short"] = ""

    thresholds = [("1h", 3600), ("6h", 21600), ("24h", 86400)]
    out_rows = []

    group_cols = ["intermediate_chain", "terminal_chain", "forward_channel", "terminal_height"]
    for label, sec in thresholds:
        sub = x[x["delta_seconds_used"] >= sec].copy()
        if sub.empty:
            continue

        # group
        g = sub.groupby(group_cols)["delta_seconds_used"]

        agg = pd.DataFrame({
            "threshold": label,
            "intermediate_chain": g.size().index.get_level_values(0),
            "terminal_chain": g.size().index.get_level_values(1),
            "forward_channel": g.size().index.get_level_values(2),
            "terminal_height": g.size().index.get_level_values(3),
            "count": g.size().values,
            "p50_seconds": g.apply(lambda s: q(s.to_numpy(), 0.50)).values,
            "p90_seconds": g.apply(lambda s: q(s.to_numpy(), 0.90)).values,
            "p99_seconds": g.apply(lambda s: q(s.to_numpy(), 0.99)).values,
            "max_seconds": g.max().values,
        })

        # add representative example (max delay row)
        # compute idx of max within each group
        sub["group_key"] = (
            sub["intermediate_chain"].astype(str) + "|" +
            sub["terminal_chain"].astype(str) + "|" +
            sub["forward_channel"].astype(str) + "|" +
            sub["terminal_height"].astype(str)
        )
        idx = sub.sort_values("delta_seconds_used", ascending=False).groupby("group_key").head(1)
        ex = idx[["group_key", "example_id", "packet_id_short"]].copy()

        agg["group_key"] = (
            agg["intermediate_chain"].astype(str) + "|" +
            agg["terminal_chain"].astype(str) + "|" +
            agg["forward_channel"].astype(str) + "|" +
            agg["terminal_height"].astype(str)
        )
        agg = agg.merge(ex, on="group_key", how="left").drop(columns=["group_key"])
        agg = agg.sort_values(["count", "p99_seconds"], ascending=[False, False])

        out_rows.append(agg)

    if not out_rows:
        return pd.DataFrame(columns=[
            "threshold","intermediate_chain","terminal_chain","forward_channel","terminal_height",
            "count","p50_seconds","p90_seconds","p99_seconds","max_seconds","example_id","packet_id_short"
        ])

    return pd.concat(out_rows, ignore_index=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace-dir", default=None, help="trace directory (default: auto-detect)")
    ap.add_argument("--top-n", type=int, default=50, help="top N for top_long_delays.csv")
    args = ap.parse_args()

    trace_dir = find_trace_dir(args.trace_dir)

    p_send = trace_dir / "pfm_send_packets.csv"
    p_term = trace_dir / "pfm_terminal_status.csv"

    df_send = safe_read_csv(p_send)
    df_term = safe_read_csv(p_term)

    # 1) terminal_deltas_filled.csv
    filled = build_terminal_deltas_filled(df_send, df_term)
    out_filled = trace_dir / "terminal_deltas_filled.csv"
    filled.to_csv(out_filled, index=False)
    print(f"[OK] wrote: {out_filled}")

    # 2) delay_by_intermediate_and_terminal.csv
    delay_mat = make_delay_by_intermediate_and_terminal(filled)
    out_mat = trace_dir / "delay_by_intermediate_and_terminal.csv"
    delay_mat.to_csv(out_mat, index=False)
    print(f"[OK] wrote: {out_mat}")

    # 3) forward_key_ranking.csv
    rk = make_forward_key_ranking(filled)
    out_rk = trace_dir / "forward_key_ranking.csv"
    rk.to_csv(out_rk, index=False)
    print(f"[OK] wrote: {out_rk}")

    # 4) forward_channel_ranking.csv（参考）
    rc = make_forward_channel_ranking(filled)
    out_rc = trace_dir / "forward_channel_ranking.csv"
    rc.to_csv(out_rc, index=False)
    print(f"[OK] wrote: {out_rc}")

    # 5) long_delay_breakdown.csv
    lb = make_long_delay_breakdown(filled)
    out_lb = trace_dir / "long_delay_breakdown.csv"
    lb.to_csv(out_lb, index=False)
    print(f"[OK] wrote: {out_lb}")

    # 6) top_long_delays.csv
    tl = make_top_long_delays(filled, args.top_n)
    out_tl = trace_dir / "top_long_delays.csv"
    tl.to_csv(out_tl, index=False)
    print(f"[OK] wrote: {out_tl}")

    # quick print
    print("\n[SUMMARY]")
    print("rows_send:", len(df_send), "rows_term:", len(df_term), "rows_filled:", len(filled))
    if "status" in filled.columns:
        print("status_counts:\n", filled["status"].value_counts().to_string())
    print("ranking(head):\n", rk.head(10).to_string(index=False))


if __name__ == "__main__":
    main()

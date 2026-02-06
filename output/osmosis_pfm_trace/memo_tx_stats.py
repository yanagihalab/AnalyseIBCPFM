#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd


# -------------------------
# chain label by addr (簡易)
# -------------------------
PREFIX_TO_CHAIN = {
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
RE_CHAN = re.compile(r"^channel-\d+$")
RE_DUR = re.compile(r"^(\d+)([smhd])$")  # 例: 10m


def bech32_prefix(addr: str) -> str:
    a = (addr or "").strip()
    m = RE_BECH32_PREFIX.match(a)
    return m.group(1) if m else ""


def chain_label_by_addr(addr: str) -> str:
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
# JSON helpers
# -------------------------
def load_json_maybe(s: Any) -> Dict[str, Any]:
    if s is None:
        return {}
    if isinstance(s, dict):
        return s
    t = str(s).strip()
    if not t:
        return {}
    try:
        return json.loads(t)
    except Exception:
        return {}


def iter_dict_paths(obj: Any, prefix: str = "") -> Iterable[Tuple[str, Any]]:
    """
    再帰的に dict/list を走査して (path, value) を返す。
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            yield p, v
            yield from iter_dict_paths(v, p)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            p = f"{prefix}[{i}]"
            yield p, v
            yield from iter_dict_paths(v, p)


def first_key(d: Any) -> str:
    if isinstance(d, dict) and d:
        return next(iter(d.keys()))
    return ""


def parse_timeout_to_kind(timeout_val: Any) -> Tuple[str, Optional[int]]:
    """
    timeout を分類:
      - "10m" のような duration
      - 数値（ns想定）
      - なし/不明
    戻り: (kind, seconds_estimate)
    """
    if timeout_val is None:
        return ("missing", None)

    # numeric
    if isinstance(timeout_val, (int, float)) and not pd.isna(timeout_val):
        # 多くは ns timestamp の可能性が高いので秒換算だけ置く（絶対時刻かどうかは未判定）
        try:
            v = int(timeout_val)
            if v > 10**12:  # ns
                return ("timestamp_ns", int(v / 1_000_000_000))
            return ("numeric", v)
        except Exception:
            return ("numeric", None)

    s = str(timeout_val).strip()
    if not s:
        return ("missing", None)

    m = RE_DUR.match(s)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return ("duration", n * mult)

    # 数字だけの文字列
    if s.isdigit():
        v = int(s)
        if v > 10**12:
            return ("timestamp_ns_str", int(v / 1_000_000_000))
        return ("numeric_str", v)

    return ("other", None)


def extract_embedded_forward_memos(memo_obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    memo_obj の中にある文字列キー "memo" の値を探し、
    その中身が JSON({"forward":...}) の場合は forward を抽出する。
    """
    out: List[Dict[str, Any]] = []
    for path, v in iter_dict_paths(memo_obj):
        if not path.endswith(".memo"):
            continue
        if not isinstance(v, str):
            continue
        t = v.strip()
        if not t:
            continue
        obj2 = load_json_maybe(t)
        if isinstance(obj2, dict) and "forward" in obj2 and isinstance(obj2["forward"], dict):
            out.append(obj2)
    return out


def classify_memo(memo_obj: Dict[str, Any]) -> Dict[str, Any]:
    """
    memo_json（outer）から forward/next/wasm/msg などを抽出して特徴量化。
    """
    fwd = memo_obj.get("forward", {}) if isinstance(memo_obj, dict) else {}
    if not isinstance(fwd, dict):
        fwd = {}

    forward_receiver = str(fwd.get("receiver", "") or "")
    forward_channel = str(fwd.get("channel", "") or "")
    forward_port = str(fwd.get("port", "") or "transfer")
    retries = fwd.get("retries", None)
    timeout_val = fwd.get("timeout", None)

    timeout_kind, timeout_sec = parse_timeout_to_kind(timeout_val)

    # next
    next_obj = fwd.get("next", None)
    has_next = isinstance(next_obj, dict)
    next_type = ""
    next_wasm_contract = ""
    next_wasm_msg_root = ""

    if isinstance(next_obj, dict):
        # e.g. {"wasm": {...}}
        next_type = first_key(next_obj)
        if "wasm" in next_obj and isinstance(next_obj["wasm"], dict):
            w = next_obj["wasm"]
            next_wasm_contract = str(w.get("contract", "") or "")
            msg = w.get("msg", None)
            if isinstance(msg, dict):
                next_wasm_msg_root = first_key(msg)

    # embedded memos inside other structures
    embedded = extract_embedded_forward_memos(memo_obj)
    embedded_count = len(embedded)

    # embedded forward channels
    embedded_channels = []
    for e in embedded:
        f2 = e.get("forward", {})
        if isinstance(f2, dict):
            embedded_channels.append(str(f2.get("channel", "") or ""))

    return {
        "has_forward": bool(fwd),
        "forward_port": forward_port,
        "forward_channel": forward_channel,
        "forward_channel_valid": bool(forward_channel and RE_CHAN.match(forward_channel)),
        "forward_receiver_prefix": (forward_receiver.split("1", 1)[0] if "1" in forward_receiver else forward_receiver[:10]),
        "forward_receiver_chain": chain_label_by_addr(forward_receiver),
        "retries": retries,
        "timeout_kind": timeout_kind,
        "timeout_seconds_est": timeout_sec,
        "has_next": has_next,
        "next_type": next_type,
        "next_wasm_contract_prefix": (next_wasm_contract.split("1", 1)[0] if "1" in next_wasm_contract else next_wasm_contract[:10]),
        "next_wasm_msg_root": next_wasm_msg_root,
        "embedded_forward_memo_count": embedded_count,
        "embedded_forward_channels": ";".join([c for c in embedded_channels if c]),
    }


def build_feature_df(df: pd.DataFrame, source: str) -> pd.DataFrame:
    rows = []
    for _, r in df.iterrows():
        memo_obj = load_json_maybe(r.get("memo_json"))
        feat = classify_memo(memo_obj)

        rows.append({
            "source": source,
            "send_height": int(r.get("send_height", -1)) if pd.notna(r.get("send_height", None)) else -1,
            "send_tx_index": int(r.get("send_tx_index", -1)) if pd.notna(r.get("send_tx_index", None)) else -1,
            "send_time": str(r.get("send_time", "") or ""),
            "send_time_unix": float(r.get("send_time_unix", float("nan"))),
            **feat,
        })
    return pd.DataFrame(rows)


def write_counts(df: pd.DataFrame, col: str, out_csv: Path, top: int = 50) -> None:
    vc = df[col].fillna("").replace({"": "(empty)"}).value_counts().head(top).reset_index()
    vc.columns = [col, "count"]
    vc.to_csv(out_csv, index=False)
    print(f"[OK] wrote: {out_csv}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace-dir", default=".", help="trace dir (default: .)")
    ap.add_argument("--include-unmatched", action="store_true", help="also include pfm_unmatched_memo.csv")
    ap.add_argument("--top", type=int, default=50, help="top N for count tables")
    args = ap.parse_args()

    d = Path(args.trace_dir).expanduser().resolve()
    p_send = d / "pfm_send_packets.csv"
    p_un = d / "pfm_unmatched_memo.csv"

    if not p_send.exists():
        raise SystemExit(f"[ERROR] not found: {p_send}")

    df_send = pd.read_csv(p_send)
    feat_send = build_feature_df(df_send, "matched")

    feat_all = [feat_send]

    if args.include_unmatched and p_un.exists():
        df_un = pd.read_csv(p_un)
        feat_un = build_feature_df(df_un, "unmatched")
        feat_all.append(feat_un)

    feat = pd.concat(feat_all, ignore_index=True)

    out_feat = d / "memo_tx_features.csv"
    feat.to_csv(out_feat, index=False)
    print(f"[OK] wrote: {out_feat}")

    # Overview
    ov = (feat.groupby("source", as_index=False)
            .agg(
                rows=("source", "size"),
                has_next=("has_next", "sum"),
                embedded_memo_rows=("embedded_forward_memo_count", lambda s: int((s > 0).sum())),
                embedded_memo_total=("embedded_forward_memo_count", "sum"),
            ))
    out_ov = d / "memo_tx_overview.csv"
    ov.to_csv(out_ov, index=False)
    print(f"[OK] wrote: {out_ov}")

    # Key count tables
    write_counts(feat, "next_wasm_msg_root", d / "memo_next_wasm_msg_root_counts.csv", top=args.top)
    write_counts(feat, "next_type", d / "memo_next_type_counts.csv", top=args.top)
    write_counts(feat, "forward_channel", d / "memo_forward_channel_counts.csv", top=args.top)
    write_counts(feat, "forward_receiver_chain", d / "memo_forward_receiver_chain_counts.csv", top=args.top)
    write_counts(feat, "timeout_kind", d / "memo_timeout_kind_counts.csv", top=args.top)

    # retries distribution
    r2 = feat.copy()
    r2["retries_num"] = pd.to_numeric(r2["retries"], errors="coerce")
    retries = (r2["retries_num"].value_counts(dropna=False)
                 .reset_index())
    retries.columns = ["retries", "count"]
    out_ret = d / "memo_retries_counts.csv"
    retries.to_csv(out_ret, index=False)
    print(f"[OK] wrote: {out_ret}")

    # embedded forward channels
    emb = feat[feat["embedded_forward_memo_count"] > 0].copy()
    if not emb.empty:
        # explode ; separated channels
        emc = (emb["embedded_forward_channels"]
                 .fillna("")
                 .str.split(";")
                 .explode()
                 .replace({"": pd.NA})
                 .dropna()
                 .value_counts()
                 .head(args.top)
                 .reset_index())
        emc.columns = ["embedded_forward_channel", "count"]
    else:
        emc = pd.DataFrame(columns=["embedded_forward_channel", "count"])
    out_emc = d / "memo_embedded_forward_channel_counts.csv"
    emc.to_csv(out_emc, index=False)
    print(f"[OK] wrote: {out_emc}")

    # 便利なクロス集計（上位だけ）
    cross = (feat.groupby(["source", "forward_receiver_chain", "forward_channel", "next_wasm_msg_root"], as_index=False)
               .size()
               .sort_values("size", ascending=False)
               .head(200))
    out_cross = d / "memo_cross_top200.csv"
    cross.to_csv(out_cross, index=False)
    print(f"[OK] wrote: {out_cross}")

    # print quick summary
    print("\n[SUMMARY]")
    print(ov.to_string(index=False))
    print("\nTop next_wasm_msg_root:")
    print(feat["next_wasm_msg_root"].fillna("").replace({"": "(empty)"}).value_counts().head(15).to_string())


if __name__ == "__main__":
    main()

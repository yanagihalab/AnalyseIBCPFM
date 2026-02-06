#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import pandas as pd


RE_DUR = re.compile(r"^(\d+)([smhd])$")   # 例: 10m
RE_INT = re.compile(r"^\d+$")

JST = timezone(timedelta(hours=9))


def load_csv(path: str, source: str) -> Optional[pd.DataFrame]:
    p = Path(path)
    if not p.exists():
        return None
    df = pd.read_csv(p)
    df["source"] = source
    return df


def parse_memo(s: Any) -> Dict[str, Any]:
    try:
        return json.loads(str(s))
    except Exception:
        return {}


def parse_timeout(timeout_val: Any) -> Tuple[str, str, Optional[int]]:
    """
    timeout を
      - duration: "10m" -> seconds
      - timestamp_ns: 1768608069821402400 -> seconds (unix)
      - numeric: 小さい数値
      - missing/other
    として分類。
    return: (timeout_kind, timeout_raw_str, timeout_seconds_est)
    """
    if timeout_val is None:
        return ("missing", "", None)

    # numeric
    if isinstance(timeout_val, (int, float)) and pd.notna(timeout_val):
        try:
            v = int(timeout_val)
        except Exception:
            return ("other", str(timeout_val), None)

        if v > 10**12:  # ns timestampっぽい
            return ("timestamp_ns", str(v), int(v / 1_000_000_000))
        return ("numeric", str(v), v)

    s = str(timeout_val).strip()
    if not s:
        return ("missing", "", None)

    m = RE_DUR.match(s)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return ("duration", s, n * mult)

    if RE_INT.match(s):
        v = int(s)
        if v > 10**12:
            return ("timestamp_ns_str", s, int(v / 1_000_000_000))
        return ("numeric_str", s, v)

    return ("other", s, None)


def main() -> None:
    dfs = []
    a = load_csv("pfm_send_packets.csv", "matched")
    if a is not None:
        dfs.append(a)
    b = load_csv("pfm_unmatched_memo.csv", "unmatched")
    if b is not None:
        dfs.append(b)
    if not dfs:
        raise SystemExit("pfm_send_packets.csv / pfm_unmatched_memo.csv が見つかりません。")

    df = pd.concat(dfs, ignore_index=True)

    rows = []
    for _, r in df.iterrows():
        memo = parse_memo(r.get("memo_json", ""))
        fwd = memo.get("forward", {}) if isinstance(memo, dict) else {}
        if not isinstance(fwd, dict):
            fwd = {}

        retries = fwd.get("retries", None)
        timeout_val = fwd.get("timeout", None)
        kind, raw, sec = parse_timeout(timeout_val)

        # forward_channel を CSV優先、なければ memo から
        fwd_ch = str(r.get("forward_channel", "") or fwd.get("channel", "") or "")
        fwd_recv = str(r.get("forward_receiver", "") or fwd.get("receiver", "") or "")

        rows.append({
            "source": r["source"],
            "send_height": r.get("send_height", None),
            "send_tx_index": r.get("send_tx_index", None),
            "forward_channel": fwd_ch,
            "forward_receiver_prefix": (fwd_recv.split("1", 1)[0] if "1" in fwd_recv else fwd_recv[:10]),
            "retries_raw": retries,
            "retries_num": pd.to_numeric(retries, errors="coerce"),
            "timeout_kind": kind,
            "timeout_raw": raw,
            "timeout_seconds_est": sec,
        })

    x = pd.DataFrame(rows)

    # 1) retries 分布
    r_cnt = (x.groupby(["source", "retries_num"], dropna=False)
               .size()
               .reset_index(name="count")
               .sort_values(["source", "count"], ascending=[True, False]))
    r_cnt.to_csv("retries_counts_by_source.csv", index=False)
    print("[OK] wrote retries_counts_by_source.csv")

    # 2) timeout_kind 分布
    t_kind = (x.groupby(["source", "timeout_kind"], dropna=False)
                .size()
                .reset_index(name="count")
                .sort_values(["source", "count"], ascending=[True, False]))
    t_kind.to_csv("timeout_kind_counts_by_source.csv", index=False)
    print("[OK] wrote timeout_kind_counts_by_source.csv")

    # 3) timeout_raw の上位（生値のランキング）
    t_raw = (x.groupby(["source", "timeout_kind", "timeout_raw"], dropna=False)
               .size()
               .reset_index(name="count")
               .sort_values(["source", "count"], ascending=[True, False]))
    t_raw.to_csv("timeout_raw_counts_by_source.csv", index=False)
    print("[OK] wrote timeout_raw_counts_by_source.csv")

    # 4) duration の秒数上位（durationのみ）
    dur = x[x["timeout_kind"] == "duration"].copy()
    if not dur.empty:
        dur_cnt = (dur.groupby(["source", "timeout_seconds_est"])
                     .size()
                     .reset_index(name="count")
                     .sort_values(["source", "count"], ascending=[True, False]))
    else:
        dur_cnt = pd.DataFrame(columns=["source", "timeout_seconds_est", "count"])
    dur_cnt.to_csv("timeout_duration_seconds_counts.csv", index=False)
    print("[OK] wrote timeout_duration_seconds_counts.csv")

    # 5) timestamp_ns の上位（UTC/JST も付ける）
    ts = x[x["timeout_kind"].isin(["timestamp_ns", "timestamp_ns_str"])].copy()
    if not ts.empty:
        def to_iso(sec: Any, tz):
            try:
                if sec is None or pd.isna(sec):
                    return ""
                return datetime.fromtimestamp(int(sec), tz=tz).isoformat()
            except Exception:
                return ""

        ts["timeout_utc"] = ts["timeout_seconds_est"].map(lambda v: to_iso(v, timezone.utc))
        ts["timeout_jst"] = ts["timeout_seconds_est"].map(lambda v: to_iso(v, JST))

        ts_cnt = (ts.groupby(["source", "timeout_raw", "timeout_seconds_est", "timeout_utc", "timeout_jst"])
                    .size()
                    .reset_index(name="count")
                    .sort_values(["source", "count"], ascending=[True, False]))
    else:
        ts_cnt = pd.DataFrame(columns=["source","timeout_raw","timeout_seconds_est","timeout_utc","timeout_jst","count"])
    ts_cnt.to_csv("timeout_timestamp_ns_counts.csv", index=False)
    print("[OK] wrote timeout_timestamp_ns_counts.csv")

    # 画面にサマリ出力（見たい上位だけ）
    print("\n=== SUMMARY (top) ===")
    print("\n[retries top]")
    print(r_cnt.head(20).to_string(index=False))

    print("\n[timeout_kind top]")
    print(t_kind.head(20).to_string(index=False))

    print("\n[timeout_raw top (first 20 rows)]")
    print(t_raw.head(20).to_string(index=False))


if __name__ == "__main__":
    main()

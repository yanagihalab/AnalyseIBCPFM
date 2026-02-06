#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

from pathlib import Path
import pandas as pd
import numpy as np


TRACE_DIR = Path(".").resolve()

P_METRICS = TRACE_DIR / "pfm_success_metrics.csv"
P_TIME = TRACE_DIR / "pfm_completion_time_stats.csv"
P_RANK = TRACE_DIR / "forward_key_ranking.csv"
P_TOP = TRACE_DIR / "top_long_delays.csv"
P_BREAK = TRACE_DIR / "long_delay_breakdown.csv"

HEATMAP_INDEX = "plots_heatmaps_v2/index.html"  # make_heatmaps_v2.py の出力先

OUT_HTML = TRACE_DIR / "dashboard.html"


def fmt_sec(x) -> str:
    try:
        v = float(x)
    except Exception:
        return ""
    if np.isnan(v):
        return ""
    if v < 120:
        return f"{v:.1f}s"
    if v < 3600:
        return f"{v/60:.1f}m"
    if v < 86400:
        return f"{v/3600:.2f}h"
    return f"{v/86400:.2f}d"


def df_to_table(df: pd.DataFrame, max_rows: int = 50) -> str:
    d = df.head(max_rows).copy()
    return d.to_html(index=False, escape=True, classes="tbl")


def main() -> None:
    metrics = pd.read_csv(P_METRICS) if P_METRICS.exists() else pd.DataFrame()
    time_stats = pd.read_csv(P_TIME) if P_TIME.exists() else pd.DataFrame()
    rank = pd.read_csv(P_RANK) if P_RANK.exists() else pd.DataFrame()
    top = pd.read_csv(P_TOP) if P_TOP.exists() else pd.DataFrame()
    brk = pd.read_csv(P_BREAK) if P_BREAK.exists() else pd.DataFrame()

    # cards
    cards = []
    if not metrics.empty:
        m = metrics.iloc[0].to_dict()
        cards.append(("detected_memo_total", str(m.get("detected_memo_total", ""))))
        cards.append(("analyzed_rows", str(m.get("analyzed_rows", m.get("total_send", "")))))
        cards.append(("dropped_send_packet_not_found", str(m.get("dropped_send_packet_not_found", ""))))
        cards.append(("terminal_found", str(m.get("terminal_found", ""))))
        cards.append(("pending", str(m.get("pending", ""))))
        cards.append(("success_rate_terminal", f"{float(m.get('success_rate_terminal', 0))*100:.2f}%"))
        cards.append(("success_rate_analyzed", f"{float(m.get('success_rate_analyzed', m.get('success_rate_all', 0)))*100:.2f}%"))

    # prettify some numeric columns
    if not rank.empty:
        for c in ["p50_seconds","p90_seconds","p99_seconds","max_seconds"]:
            if c in rank.columns:
                rank[c] = rank[c].map(fmt_sec)
        if "impact_score" in rank.columns:
            rank["impact_score"] = pd.to_numeric(rank["impact_score"], errors="coerce").map(lambda v: f"{v:,.0f}" if pd.notna(v) else "")

    if not top.empty and "delta_seconds" in top.columns:
        top["delta_seconds"] = top["delta_seconds"].map(fmt_sec)
    if not brk.empty:
        for c in ["p50_seconds","p90_seconds","p99_seconds","max_seconds"]:
            if c in brk.columns:
                brk[c] = brk[c].map(fmt_sec)

    html = f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PFM Dashboard</title>
<style>
body{{font-family:system-ui;margin:0;background:#0b0f14;color:#e6edf3}}
header{{padding:14px 18px;border-bottom:1px solid #223044}}
main{{padding:14px 18px;max-width:1400px;margin:0 auto}}
h1{{margin:0 0 6px 0;font-size:18px}}
h2{{margin:18px 0 10px 0;font-size:16px}}
p{{margin:6px 0;color:#9fb0c0;font-size:13px;line-height:1.4}}
a{{color:#66d9ef}}
.cards{{display:grid;grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:10px; margin-top:12px}}
.card{{border:1px solid #223044;border-radius:12px;padding:10px;background:#121926}}
.k{{font-family:ui-monospace,monospace;color:#9fb0c0;font-size:12px}}
.v{{font-family:ui-monospace,monospace;font-size:16px;margin-top:6px}}
.tbl{{border-collapse:collapse;width:100%;font-size:12px}}
.tbl th,.tbl td{{border:1px solid #223044;padding:6px 8px;vertical-align:top}}
.tbl th{{background:#101826;color:#cfe1f3}}
.small{{font-size:12px;color:#9fb0c0}}
</style></head><body>
<header>
  <h1>PFM Dashboard（cleaned）</h1>
  <p>主要CSV: forward_key_ranking / top_long_delays / long_delay_breakdown。ヒートマップは下のリンクから。</p>
  <p class="small">dir: {TRACE_DIR}</p>
</header>
<main>

<h2>Links</h2>
<p><a href="{HEATMAP_INDEX}">Heatmaps Index (plots_heatmaps_v2)</a></p>

<h2>Key metrics</h2>
<div class="cards">
{''.join([f'<div class="card"><div class="k">{k}</div><div class="v">{v}</div></div>' for k,v in cards])}
</div>

<h2>Completion time stats</h2>
{df_to_table(time_stats, 20) if not time_stats.empty else "<p class='small'>(missing)</p>"}

<h2>Forward key ranking (Top 30 by impact)</h2>
{df_to_table(rank, 30) if not rank.empty else "<p class='small'>(missing)</p>"}

<h2>Top long delays (Top 80)</h2>
{df_to_table(top, 80) if not top.empty else "<p class='small'>(missing)</p>"}

<h2>Long delay breakdown (&gt;1h / &gt;6h / &gt;24h)</h2>
{df_to_table(brk, 120) if not brk.empty else "<p class='small'>(missing)</p>"}

</main></body></html>
"""
    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"[OK] wrote: {OUT_HTML}")


if __name__ == "__main__":
    main()

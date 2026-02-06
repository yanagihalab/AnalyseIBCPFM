#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import re
import json   # ← これを追加
from pathlib import Path
from typing import List, Tuple

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


IN_CSV = Path("terminal_deltas_filled.csv")
OUT_DIR = Path("plots_heatmaps_v2")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# 描画パラメータ（必要なら調整）
DPI = 160
MAX_LABEL_LEN = 28  # ラベルが長すぎると崩れるので省略

RE_CHAN_NUM = re.compile(r"channel-(\d+)")


def chan_num(ch: str) -> int:
    m = RE_CHAN_NUM.search(str(ch))
    return int(m.group(1)) if m else 10**9


def trunc_label(s: str, n: int = MAX_LABEL_LEN) -> str:
    t = str(s)
    return t if len(t) <= n else (t[: n - 1] + "…")


def heatmap_from_table(mat: pd.DataFrame, title: str, out_png: Path) -> None:
    # figure size: rows/cols に応じて自動調整
    nrows, ncols = mat.shape
    w = max(7.0, min(30.0, 2.5 + 0.55 * ncols))
    h = max(4.8, min(22.0, 2.0 + 0.45 * nrows))

    fig = plt.figure(figsize=(w, h))
    ax = fig.add_subplot(111)

    arr = mat.to_numpy()

    im = ax.imshow(arr, aspect="auto")  # colormapはmatplotlibデフォルト
    ax.set_title(title)

    ax.set_xticks(np.arange(ncols))
    ax.set_yticks(np.arange(nrows))

    ax.set_xticklabels([trunc_label(c) for c in mat.columns], rotation=45, ha="right")
    ax.set_yticklabels([trunc_label(i) for i in mat.index])

    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    fig.tight_layout()
    fig.savefig(out_png, dpi=DPI)
    plt.close(fig)


def make_index_html(entries: List[Tuple[str, str, str]], out_dir: Path) -> None:
    # replaceAll無しの esc
    html = f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PFM Heatmaps Index (clean)</title>
<style>
body{{font-family:system-ui;margin:0;background:#0b0f14;color:#e6edf3}}
header{{padding:14px 18px;border-bottom:1px solid #223044}}
h1{{margin:0 0 6px 0;font-size:18px}}
p{{margin:0;color:#9fb0c0;font-size:13px;line-height:1.4}}
main{{padding:14px 18px;max-width:1400px;margin:0 auto}}
.controls{{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}}
input{{padding:10px;border-radius:10px;border:1px solid #223044;background:#0f1520;color:#e6edf3;min-width:260px}}
.grid{{display:grid;grid-template-columns: 220px 1fr 1fr; gap:10px; align-items:start}}
.card{{border:1px solid #223044;border-radius:12px;padding:10px;background:#121926}}
.label{{font-family:ui-monospace,monospace;color:#9fb0c0;font-size:12px;margin-bottom:8px}}
.key{{font-family:ui-monospace,monospace;font-size:13px;word-break:break-word}}
img{{max-width:100%;border-radius:10px;border:1px solid #223044;background:#0f1520}}
.small{{font-size:12px;color:#9fb0c0}}
a{{color:#66d9ef}}
</style></head><body>
<header><h1>PFM Heatmaps Index（cleaned / forward_channel別）</h1>
<p>左から: forward_channel / 件数ヒートマップ / p99遅延ヒートマップ。検索で channel を絞れます。</p>
<p class="small">entries: {len(entries)} / dir: {out_dir.resolve()}</p>
</header><main>
<div class="controls">
<input id="q" placeholder="filter: channel-132 / 1421 / ..." />
<span class="small" id="stat"></span>
</div>
<div class="grid" id="grid"></div>

<script>
const entries = {json.dumps(entries, ensure_ascii=False)};

const grid = document.getElementById("grid");
const q = document.getElementById("q");
const stat = document.getElementById("stat");

function esc(s){{
  return String(s ?? "").replace(/[&<>\"']/g, (c) => ({{
    "&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"
  }}[c]));
}}

function render(){{
  const term = q.value.trim().toLowerCase();
  const filtered = entries.filter(e => (e[0] || "").toLowerCase().includes(term));
  stat.textContent = `shown: ${{filtered.length}} / ${{entries.length}}`;

  grid.innerHTML = filtered.map(([key, countImg, p99Img]) => `
    <div class="card">
      <div class="label">forward_channel</div>
      <div class="key">${{esc(key)}}</div>
    </div>

    <div class="card">
      <div class="label">count</div>
      ${{countImg ? `<a href="${{esc(countImg)}}" target="_blank"><img src="${{esc(countImg)}}" loading="lazy" decoding="async"></a>` : `<div class="small">(missing)</div>`}}
    </div>

    <div class="card">
      <div class="label">delay p99 (seconds)</div>
      ${{p99Img ? `<a href="${{esc(p99Img)}}" target="_blank"><img src="${{esc(p99Img)}}" loading="lazy" decoding="async"></a>` : `<div class="small">(missing)</div>`}}
    </div>
  `).join("");
}}

q.addEventListener("input", render);
render();
</script>

</main></body></html>"""
    (out_dir / "index.html").write_text(html, encoding="utf-8")


def main() -> None:
    if not IN_CSV.exists():
        raise SystemExit(f"[ERROR] not found: {IN_CSV}")

    df = pd.read_csv(IN_CSV)

    # 必須列チェック
    for c in ["forward_channel", "intermediate_chain", "terminal_chain", "status", "delta_seconds_used"]:
        if c not in df.columns:
            raise SystemExit(f"[ERROR] missing column in {IN_CSV}: {c}")

    # terminal確定のみ
    df["delta_seconds_used"] = pd.to_numeric(df["delta_seconds_used"], errors="coerce")
    df = df[df["status"].isin(["success", "timeout"])].dropna(subset=["delta_seconds_used"])
    df["forward_channel"] = df["forward_channel"].fillna("").astype(str)

    channels = sorted([c for c in df["forward_channel"].unique() if c.strip() != ""], key=chan_num)

    entries: List[Tuple[str, str, str]] = []

    for ch in channels:
        sub = df[df["forward_channel"] == ch].copy()
        if sub.empty:
            continue

        # count pivot
        cnt = (sub.groupby(["intermediate_chain", "terminal_chain"])["delta_seconds_used"]
                 .size()
                 .reset_index(name="count"))
        cnt_piv = cnt.pivot(index="intermediate_chain", columns="terminal_chain", values="count").fillna(0)

        # p99 pivot
        p99 = (sub.groupby(["intermediate_chain", "terminal_chain"])["delta_seconds_used"]
                 .apply(lambda s: float(np.quantile(s.to_numpy(), 0.99)) if len(s) else float("nan"))
                 .reset_index(name="p99_seconds"))
        p99_piv = p99.pivot(index="intermediate_chain", columns="terminal_chain", values="p99_seconds")

        # file names
        cnt_png = f"count_heatmap_{ch}.png"
        p99_png = f"delay_p99_heatmap_{ch}.png"

        heatmap_from_table(cnt_piv, f"count heatmap ({ch})", OUT_DIR / cnt_png)
        heatmap_from_table(p99_piv, f"delay p99 heatmap ({ch})", OUT_DIR / p99_png)

        entries.append((ch, cnt_png, p99_png))

    make_index_html(entries, OUT_DIR)

    print(f"[OK] wrote heatmaps: {len(entries)} channels -> {OUT_DIR.resolve()}")
    print(f"[OK] index: {OUT_DIR / 'index.html'}")


if __name__ == "__main__":
    main()
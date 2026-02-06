from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# ========= 設定 =========
INTERMEDIATE_TOP_N = 10     # ← 中継先は以前の設定に固定（Top 10 + Other）
TERMINAL_OTHER_MAX = 0.25   # ← 終点は Other を 25% 以下に
TERMINAL_MAX_SLICES = 60    # 円グラフとして破綻しない範囲の上限（必要なら増やす）

OUT_DIR = Path("plots_pies")
OUT_DIR.mkdir(parents=True, exist_ok=True)


def chain_from_address(s: str) -> str:
    """bech32アドレス等からprefix(=チェーン種別)を抽出。lava@1は特別扱い。"""
    s = str(s or "").strip()
    if not s:
        return "unknown"
    if s.startswith("lava@1"):
        return "lava@1"
    if "1" in s:
        hrp = s.split("1", 1)[0]
        if re.fullmatch(r"[a-z0-9]{2,20}", hrp):
            return hrp
    m = re.match(r"^([A-Za-z][A-Za-z0-9]{1,20})", s)
    return m.group(1).lower() if m else "unknown"


def pick_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def topn_with_other_fixed(vc: pd.Series, top_n: int) -> pd.Series:
    """TopN + Other（固定）"""
    total = int(vc.sum())
    if len(vc) <= top_n:
        return vc
    top = vc.iloc[:top_n]
    other = int(total - int(top.sum()))
    return pd.concat([top, pd.Series({"Other": other})])


def compress_other_by_ratio(vc: pd.Series, other_max_ratio: float, max_slices: int) -> pd.Series:
    """Otherが閾値以下になるまでTopNを増やす（上限あり）"""
    total = int(vc.sum())
    if total <= 0:
        return vc

    limit = min(max_slices, len(vc))
    chosen_n = 0
    for n in range(1, limit + 1):
        top_sum = int(vc.iloc[:n].sum())
        other = total - top_sum
        if other / total <= other_max_ratio:
            chosen_n = n
            break
    if chosen_n == 0:
        chosen_n = limit

    top = vc.iloc[:chosen_n]
    other = int(total - int(top.sum()))
    if other <= 0:
        return top
    return pd.concat([top, pd.Series({"Other": other})])


def plot_pie(counts: pd.Series, title: str, out_png: Path) -> None:
    """
    ★修正点：
    - 凡例（ラベル）を円グラフに近づける
    - 右余白を subplots_adjust で詰める（tight_layout だと余白が広がりやすい）
    """
    total = counts.sum()
    labels = [f"{k} ({v}, {(v/total*100 if total else 0):.1f}%)" for k, v in counts.items()]

    fig = plt.figure(figsize=(12, 7))
    ax = fig.add_subplot(111)

    ax.pie(counts.values, startangle=90, counterclock=False)  # 色指定なし
    ax.axis("equal")
    ax.set_title(title)

    # ★凡例を“近づける”：bbox_to_anchor の x を 1.02 → 0.92 に変更
    ax.legend(
        labels,
        loc="center left",
        bbox_to_anchor=(0.92, 0.5),  # ← ここを 0.90〜0.98 で微調整可能
        fontsize=9,
        frameon=False,
        borderaxespad=0.0,           # ← 軸と凡例の間のパディング削減
        labelspacing=0.3,            # ← 行間を少し詰める（任意）
        handletextpad=0.6,           # ← マーカーと文字の間（任意）
    )

    # ★右側余白を詰める（tight_layout の代わり）
    fig.subplots_adjust(left=0.03, right=0.86, top=0.90, bottom=0.06)

    fig.savefig(out_png, dpi=160)
    plt.close(fig)


def other_ratio(counts: pd.Series) -> float:
    total = counts.sum()
    other = int(counts.get("Other", 0))
    return (other / total) if total else 0.0


def main() -> None:
    if not Path("pfm_send_packets.csv").exists():
        raise SystemExit("pfm_send_packets.csv not found.")

    df = pd.read_csv("pfm_send_packets.csv")

    # ---------- intermediate（中継先）：Top10固定 ----------
    interm_col = pick_col(df, ["hop1_receiver_chain", "intermediate_chain"])
    if not interm_col:
        raise SystemExit("Missing hop1_receiver_chain (or intermediate_chain).")
    intermediate = df[interm_col].astype(str).fillna("unknown").replace({"": "unknown"})
    interm_vc = intermediate.value_counts()
    interm_counts = topn_with_other_fixed(interm_vc, INTERMEDIATE_TOP_N)

    # ---------- terminal（終点）：Other<=25% ----------
    term_col = pick_col(df, ["forward_receiver_chain", "terminal_chain"])
    if term_col:
        terminal = df[term_col].astype(str).fillna("unknown").replace({"": "unknown"})
    else:
        recv_col = pick_col(df, ["forward_receiver", "memo_receiver", "pfm_receiver", "receiver"])
        if not recv_col:
            raise SystemExit("Missing terminal source columns.")
        terminal = df[recv_col].map(chain_from_address)

    term_vc = terminal.value_counts()
    term_counts = compress_other_by_ratio(term_vc, TERMINAL_OTHER_MAX, TERMINAL_MAX_SLICES)

    print(f"[INFO] intermediate: slices={len(interm_counts)} other_ratio={other_ratio(interm_counts)*100:.1f}% (fixed Top{INTERMEDIATE_TOP_N})")
    print(f"[INFO] terminal:      slices={len(term_counts)} other_ratio={other_ratio(term_counts)*100:.1f}% (auto <= {TERMINAL_OTHER_MAX*100:.0f}%)")

    # CSV
    interm_counts.to_csv(OUT_DIR / "pie_intermediate_counts.csv", header=["count"])
    term_counts.to_csv(OUT_DIR / "pie_terminal_counts.csv", header=["count"])

    # PNG
    plot_pie(interm_counts, f"Intermediate chain distribution (Top {INTERMEDIATE_TOP_N} + Other)", OUT_DIR / "pie_intermediate.png")
    plot_pie(term_counts, "Terminal chain distribution (Other<=25%)", OUT_DIR / "pie_terminal.png")

    print("[OK] wrote:", OUT_DIR / "pie_intermediate.png")
    print("[OK] wrote:", OUT_DIR / "pie_terminal.png")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
PFM (IBC Packet Forward Middleware) on-chain analyzer (JSON block files)

目的:
- ローカル保存済みの CometBFT /block JSON（BLOCK_DIR/BlockNum_<HEIGHT>.json）から、
  PFM memo（{"forward":{...}}）を簡易抽出し、経路・sender統計・unknown receiver 等を出力する。
- sender（Tx側推定）, receiver（Tx側推定）, memo_receiver（forward.receiver=hop1）を追加で記録する。
- Cosmos 側の成果物消失（空で上書き）を防ぐため、blocks=0 / records=0 の場合は出力を行わずに終了。
- CSV保存は tmp -> os.replace の原子的置換。空DFの場合は既存ファイルを保護（ALLOW_EMPTY_OVERWRITE=False）。

入力ファイル探索（直下のみ）:
- BLOCK_DIR/BlockNum_*.json（必要なら .json.gz も直下のみ）
  ※ rglob / 再帰探索は行わない。
"""

import os
import json
import gzip
import base64
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple, Set
from datetime import datetime
from collections import defaultdict, Counter

from tqdm import tqdm
import pandas as pd
import plotly.graph_objects as go


# =========================
# 設定
# =========================
# BLOCK_DIR = Path("osmosis")
# BLOCK_DIR = Path("celestia")
BLOCK_DIR = Path("cosmos")

# ベース出力ディレクトリ（例: "../output"）
OUTPUT_DIR_NAME = "../output"

# 既存ファイルを空で上書きしてよいか（通常は False 推奨）
ALLOW_EMPTY_OVERWRITE = False

# receiver（Tx側）が推定できない場合に memo_receiver で埋めるか（1-hopで有効）
FILL_TX_RECEIVER_WITH_MEMO_RECEIVER = True

# hop列展開の上限（必要なら増やす）
MAX_HOPS = 5

# 出力先: "<OUTPUT_DIR_NAME>/<BLOCK_DIR.name>_output/"
OUT_BASE = Path(OUTPUT_DIR_NAME).expanduser()
OUT_ROOT = (OUT_BASE / f"{BLOCK_DIR.name}_output").resolve()
OUT_ROOT.mkdir(parents=True, exist_ok=True)
print(f"[INFO] OUT_ROOT = {OUT_ROOT}")

# 出力ファイル（既存）
SUMMARY_FILE = OUT_ROOT / "pfm_paths_summary.csv"
SUMMARY_FILE_2HOP = OUT_ROOT / "pfm_paths_2hop_summary.csv"
SUMMARY_FILE_CATEGORIZED = OUT_ROOT / "pfm_paths_categorized_summary.csv"
SUMMARY_FILE_HOP_CHAIN = OUT_ROOT / "pfm_hop_chain_summary.csv"
SUMMARY_FILE_2HOP_TERMINAL = OUT_ROOT / "pfm_2hop_terminal_chains.csv"
MEMO_DETAILS_FILE = OUT_ROOT / "pfm_memo_details.csv"
SENDER_SUMMARY_FILE = OUT_ROOT / "pfm_sender_summary.csv"
HOPS_EXPANDED_FILE = OUT_ROOT / "pfm_memo_hops_expanded.csv"
HOP_COUNT_FILE = OUT_ROOT / "pfm_memo_hop_count_summary.csv"
UNKNOWN_RECEIVERS_FILE = OUT_ROOT / "pfm_unknown_receivers.csv"
UNKNOWN_RECEIVERS_WITH_HEIGHT_FILE = OUT_ROOT / "pfm_unknown_receivers_with_height.csv"

# 新規出力
SENDER_RECEIVER_MEMO_FILE = OUT_ROOT / "pfm_sender_receiver_memo.csv"
SANKEY_HTML_FILE = OUT_ROOT / "pfm_sankey.html"

# アドレス接頭辞に基づくチェーン識別辞書（Unknown削減のため拡張済み）
PREFIX_TO_CHAIN = {
    "cosmos1": "Cosmos Hub",
    "osmo1": "Osmosis",
    "juno1": "Juno",
    "terra1": "Terra",
    "axelar1": "Axelar",
    "evmos1": "Evmos",
    "secret1": "Secret",
    "stride1": "Stride",
    "inj1": "Injective",
    "core1": "Coreum",
    "bbn1": "Band",
    "neutron1": "Neutron",
    "persistence1": "Persistence",
    "kava1": "Kava",
    "mantra1": "Mantrachain",
    "zig1": "Zigzag",

    # 追加（Unknown例）
    "pb1": "Provenance",
    "orai1": "Oraichain(?)",
    "sunrise1": "Sunrise(?)",
    "dungeon1": "Dungeon(?)",
    "elys1": "Elys",
    "archway1": "Archway",
    "bze1": "BeeZee(?)",

    # 任意
    "umee1": "Umee",
    "stars1": "Stargaze",
    "dydx1": "dYdX",
    "dym1": "Dymension",
}

# --- regex ---
RE_FORWARD_START = re.compile(r'\{\s*"?forward"?\s*:\s*\{', re.DOTALL)
RE_FORWARD_JSON_FALLBACK = re.compile(r'{\s*"?forward"?\s*:\s*{.*?}}', re.DOTALL)
RE_BECH32 = re.compile(r"\b[a-z0-9]{2,83}1[0-9a-z]{20,120}\b")


# =========================
# I/Oユーティリティ
# =========================
def safe_to_csv(df: pd.DataFrame, path: Path, allow_empty_overwrite: bool = False) -> None:
    """
    - df が空で、既存ファイルがある場合: 上書きしない（allow_empty_overwrite=False）
    - それ以外: tmp に書いてから原子的に置換
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if df.empty and path.exists() and not allow_empty_overwrite:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        print(f"[WARN] {path.name} is empty. Keep existing file: {path} (skip overwrite)")
        empty_path = path.with_name(path.stem + f"_EMPTY_{ts}" + path.suffix)
        df.to_csv(empty_path, index=False)
        print(f"[INFO] empty snapshot wrote: {empty_path}")
        return

    tmp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)
    print(f"[✓] wrote: {path}")


def list_block_files_shallow(block_dir: Path) -> List[Path]:
    """
    直下のみ探索する（再帰しない）
    - BlockNum_*.json
    - BlockNum_*.json.gz（必要なら）
    """
    files = list(block_dir.glob("BlockNum_*.json"))
    files_gz = list(block_dir.glob("BlockNum_*.json.gz"))
    files = sorted(set(files + files_gz))
    return files


def load_block_json(path: Path) -> Dict[str, Any]:
    if path.name.endswith(".json.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


# =========================
# 解析ユーティリティ
# =========================
def categorize_chain(addr: str) -> str:
    addr = (addr or "").strip()
    for prefix, chain in PREFIX_TO_CHAIN.items():
        if addr.startswith(prefix):
            return chain
    return "Unknown"


def get_preferred_sender_prefixes(block_dir_name: str) -> List[str]:
    """
    sender推定の精度向上用：解析対象チェーンに応じて sender の bech32 prefix を優先する
    """
    name = (block_dir_name or "").lower()
    mapping = {
        "cosmos": ["cosmos1"],
        "osmosis": ["osmo1"],
        "neutron": ["neutron1"],
        "injective": ["inj1"],
        "stride": ["stride1"],
        "juno": ["juno1"],
        "terra": ["terra1"],
        "axelar": ["axelar1"],
        "celestia": ["celestia1"],
        "dymension": ["dym1"],
        "stargaze": ["stars1"],
        "secret": ["secret1"],
        "kava": ["kava1"],
        "coreum": ["core1"],
    }
    return mapping.get(name, [])


def extract_forward_paths(memo_json: Dict[str, Any]) -> List[str]:
    path: List[str] = []
    current = memo_json.get("forward")
    while isinstance(current, dict) and current:
        channel = current.get("channel", "unknown_channel")
        receiver = current.get("receiver", "unknown_receiver")
        path.append(f"{channel} -> {receiver}")
        current = current.get("next")
    return path


def extract_hops_struct(memo_json: Dict[str, Any]) -> List[Dict[str, Optional[str]]]:
    hops: List[Dict[str, Optional[str]]] = []
    current = memo_json.get("forward")
    while isinstance(current, dict) and current:
        hops.append({"channel": current.get("channel"), "receiver": current.get("receiver")})
        current = current.get("next")
    return hops


def _slice_balanced_json(text: str, start_idx: int) -> Optional[str]:
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != "{":
        return None

    depth = 0
    in_str = False
    esc = False

    for i in range(start_idx, len(text)):
        ch = text[i]

        if in_str:
            if esc:
                esc = False
                continue
            if ch == "\\":
                esc = True
                continue
            if ch == '"':
                in_str = False
            continue

        if ch == '"':
            in_str = True
            continue
        if ch == "{":
            depth += 1
            continue
        if ch == "}":
            depth -= 1
            if depth == 0:
                return text[start_idx:i + 1]
            continue

    return None


def extract_memo_json_from_bytes(tx_bytes: bytes) -> Dict[str, Any]:
    """
    - まず括弧バランスで {"forward":{...}} を切り出して json.loads
    - 失敗したら緩い正規表現抽出にフォールバック
    """
    try:
        text = tx_bytes.decode("utf-8", errors="ignore")

        m = RE_FORWARD_START.search(text)
        if m:
            start = m.start()
            snippet = _slice_balanced_json(text, start)
            if snippet:
                try:
                    return json.loads(snippet)
                except Exception:
                    pass

        m2 = RE_FORWARD_JSON_FALLBACK.search(text)
        if not m2:
            return {}
        return json.loads(m2.group(0))
    except Exception:
        return {}


def extract_bech32_candidates_in_order(text: str) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for m in RE_BECH32.finditer(text):
        a = m.group(0)
        if a not in seen:
            seen.add(a)
            out.append(a)
    return out


def infer_sender_receiver_from_tx_bytes(
    tx_bytes: bytes,
    memo_json: Dict[str, Any],
    preferred_sender_prefixes: List[str],
) -> Tuple[str, str]:
    try:
        text = tx_bytes.decode("utf-8", errors="ignore")
        cands = extract_bech32_candidates_in_order(text)
        if not cands:
            return "", ""

        hops = extract_hops_struct(memo_json)
        memo_receivers = {h.get("receiver") for h in hops if h.get("receiver")}
        cands_ex = [c for c in cands if c not in memo_receivers]

        sender = ""
        for pfx in preferred_sender_prefixes:
            for c in cands_ex:
                if c.startswith(pfx):
                    sender = c
                    break
            if sender:
                break
        if not sender and cands_ex:
            sender = cands_ex[0]

        receiver = ""
        sender_prefix = (sender.split("1", 1)[0] + "1") if ("1" in sender) else ""
        for c in cands_ex:
            if c == sender:
                continue
            if sender_prefix and not c.startswith(sender_prefix):
                receiver = c
                break
        if not receiver:
            for c in cands_ex:
                if c != sender:
                    receiver = c
                    break

        return sender, receiver
    except Exception:
        return "", ""


# =========================
# 可視化
# =========================
def visualize_sankey(paths: List[List[str]], out_html: Optional[Path] = None) -> None:
    if not paths:
        print("[WARN] No paths to visualize.")
        return

    label_index: Dict[str, int] = {}
    labels: List[str] = []
    sources: List[int] = []
    targets: List[int] = []
    values: List[int] = []
    counter = defaultdict(int)

    for p in paths:
        for i in range(len(p) - 1):
            counter[(p[i], p[i + 1])] += 1

    for (src, tgt), v in counter.items():
        for node in (src, tgt):
            if node not in label_index:
                label_index[node] = len(labels)
                labels.append(node)
        sources.append(label_index[src])
        targets.append(label_index[tgt])
        values.append(v)

    fig = go.Figure(data=[go.Sankey(
        node=dict(pad=15, thickness=20, line=dict(color="black", width=0.5), label=labels),
        link=dict(source=sources, target=targets, value=values)
    )])
    fig.update_layout(title_text="IBC PFM 経路可視化 (Sankey Diagram)", font_size=10)

    if out_html is not None:
        fig.write_html(str(out_html))
        print(f"[✓] wrote: {out_html}")
    else:
        fig.show()


# =========================
# メイン
# =========================
def main() -> None:
    files = list_block_files_shallow(BLOCK_DIR)
    print(f"[INFO] {len(files)} blocks found in {BLOCK_DIR.resolve()}")

    # blocks=0 なら出力を保護して終了
    if not files:
        print("[ERROR] Block files not found (shallow glob). 出力を保護するため何も書かずに終了します。")
        return

    preferred_sender_prefixes = get_preferred_sender_prefixes(BLOCK_DIR.name)

    # chain_id の参考表示（最初のファイルから）
    try:
        first = load_block_json(files[0])
        chain_id = first.get("block_info", {}).get("block", {}).get("header", {}).get("chain_id")
        print(f"[INFO] detected chain_id = {chain_id}")
    except Exception:
        pass

    records: List[Dict[str, Any]] = []

    for file in tqdm(files, desc="Scanning blocks"):
        try:
            data = load_block_json(file)

            block = data.get("block_info", {}).get("block", {})
            height = block.get("header", {}).get("height", "?")
            txs = block.get("data", {}).get("txs", [])

            for tx_index, tx_b64 in enumerate(txs):
                try:
                    tx_bytes = base64.b64decode(tx_b64)
                except Exception:
                    continue

                memo_json = extract_memo_json_from_bytes(tx_bytes)
                if "forward" not in memo_json:
                    continue

                hops = extract_hops_struct(memo_json)
                memo_receiver = ""
                if hops and isinstance(hops[0], dict):
                    memo_receiver = (hops[0].get("receiver") or "")

                sender, receiver = infer_sender_receiver_from_tx_bytes(
                    tx_bytes=tx_bytes,
                    memo_json=memo_json,
                    preferred_sender_prefixes=preferred_sender_prefixes,
                )

                if FILL_TX_RECEIVER_WITH_MEMO_RECEIVER and (not receiver) and memo_receiver:
                    receiver = memo_receiver

                path = extract_forward_paths(memo_json)

                records.append({
                    "height": height,
                    "tx_index": tx_index,
                    "sender": sender,
                    "receiver": receiver,
                    "memo_receiver": memo_receiver,
                    "memo_json": json.dumps(memo_json, ensure_ascii=False),
                    "path": path,
                    "hops": hops,
                })
        except Exception as e:
            print(f"[WARN] Failed to scan {file}: {e}")

    print(f"[INFO] records={len(records)}")

    # records=0 なら出力を保護して終了（空上書き回避）
    if not records:
        print("[ERROR] PFM抽出が0件です。既存CSVを空で上書きしないため、何も書かずに終了します。")
        return

    pfm_paths: List[List[str]] = [r["path"] for r in records if r.get("path")]
    print(f"[✓] Extracted {len(pfm_paths)} PFM path traces")

    visualize_sankey(pfm_paths, SANKEY_HTML_FILE)

    # memo構造の全文 + sender（列互換維持）
    df_memo = pd.DataFrame([{
        "height": r["height"],
        "sender": r["sender"],
        "memo_json": r["memo_json"],
    } for r in records])
    safe_to_csv(df_memo, MEMO_DETAILS_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # sender, receiver, memo_receiver を記録（新規）
    df_srm = pd.DataFrame([{
        "height": r["height"],
        "tx_index": r["tx_index"],
        "sender": r["sender"],
        "receiver": r["receiver"],
        "memo_receiver": r["memo_receiver"],
        "hop_count": len(r.get("hops", [])),
        "path": " -> ".join(r.get("path", [])),
        "memo_json": r["memo_json"],
    } for r in records])
    safe_to_csv(df_srm, SENDER_RECEIVER_MEMO_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # sender別統計
    sender_counts = Counter([r["sender"] for r in records if r.get("sender")])
    df_sender = pd.DataFrame(sender_counts.items(), columns=["sender", "count"]).sort_values("count", ascending=False)
    safe_to_csv(df_sender, SENDER_SUMMARY_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # 経路件数（全体）
    path_strings = [" -> ".join(p) for p in pfm_paths]
    df_summary = pd.DataFrame(Counter(path_strings).items(), columns=["path", "count"]).sort_values("count", ascending=False)
    safe_to_csv(df_summary, SUMMARY_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # 2-hop以上の経路件数
    pfm_paths_2hop = [p for p in pfm_paths if len(p) >= 2]
    path_2hop_strings = [" -> ".join(p) for p in pfm_paths_2hop]
    df_2hop = pd.DataFrame(Counter(path_2hop_strings).items(), columns=["path", "count"]).sort_values("count", ascending=False)
    safe_to_csv(df_2hop, SUMMARY_FILE_2HOP, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # 最終受信先チェーン分類（全体）
    receivers = [p[-1].split(" -> ")[-1] for p in pfm_paths]
    chains = [categorize_chain(a) for a in receivers]
    df_chain = pd.DataFrame(Counter(chains).items(), columns=["chain", "count"]).sort_values("count", ascending=False)
    safe_to_csv(df_chain, SUMMARY_FILE_CATEGORIZED, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # hop順序のチェーン系列（全体）
    hop_chain_patterns = []
    for p in pfm_paths:
        seq = []
        for hop in p:
            recv = hop.split(" -> ")[-1]
            seq.append(categorize_chain(recv))
        hop_chain_patterns.append(" -> ".join(seq))
    df_hop_chain = pd.DataFrame(Counter(hop_chain_patterns).items(), columns=["chain_hops", "count"]).sort_values("count", ascending=False)
    safe_to_csv(df_hop_chain, SUMMARY_FILE_HOP_CHAIN, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # 2-hop以上の最終受信先チェーン分類
    receivers_2hop = [p[-1].split(" -> ")[-1] for p in pfm_paths_2hop]
    chains_2hop = [categorize_chain(a) for a in receivers_2hop]
    df_chain_2hop = pd.DataFrame(Counter(chains_2hop).items(), columns=["chain", "count"]).sort_values("count", ascending=False)
    safe_to_csv(df_chain_2hop, SUMMARY_FILE_2HOP_TERMINAL, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # hop展開
    expanded_rows = []
    for r in records:
        row = {
            "height": r["height"],
            "sender": r["sender"],
            "memo_json": r["memo_json"],
        }
        hops = r.get("hops", [])
        for i in range(MAX_HOPS):
            row[f"hop{i+1}_channel"] = hops[i].get("channel") if len(hops) > i else None
            row[f"hop{i+1}_receiver"] = hops[i].get("receiver") if len(hops) > i else None
        expanded_rows.append(row)

    df_expanded = pd.DataFrame(expanded_rows)
    safe_to_csv(df_expanded, HOPS_EXPANDED_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # hop_count 分布
    hop_counts = [len(r.get("hops", [])) for r in records]
    df_hop_cnt = pd.DataFrame(Counter(hop_counts).items(), columns=["hop_count", "count"]).sort_values("hop_count")
    safe_to_csv(df_hop_cnt, HOP_COUNT_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    # Unknown receiver 抽出（全hop対象）
    recv_cols = [c for c in df_expanded.columns if c.endswith("_receiver")]
    prefixes = tuple(PREFIX_TO_CHAIN.keys())

    if df_expanded.empty or not recv_cols:
        df_unknown = pd.DataFrame(columns=["receiver", "count"])
        safe_to_csv(df_unknown, UNKNOWN_RECEIVERS_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)
        df_unknown_h = pd.DataFrame(columns=["height", "receiver", "col"])
        safe_to_csv(df_unknown_h, UNKNOWN_RECEIVERS_WITH_HEIGHT_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)
        return

    series_list = [df_expanded[c].dropna().astype(str) for c in recv_cols]
    if not series_list:
        df_unknown = pd.DataFrame(columns=["receiver", "count"])
        safe_to_csv(df_unknown, UNKNOWN_RECEIVERS_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)
        df_unknown_h = pd.DataFrame(columns=["height", "receiver", "col"])
        safe_to_csv(df_unknown_h, UNKNOWN_RECEIVERS_WITH_HEIGHT_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)
        return

    vals = pd.concat(series_list, ignore_index=True)
    unknown_vals = vals[~vals.apply(lambda s: any(s.startswith(p) for p in prefixes))]

    df_unknown = pd.DataFrame(
        Counter(unknown_vals.tolist()).items(),
        columns=["receiver", "count"]
    ).sort_values("count", ascending=False)
    safe_to_csv(df_unknown, UNKNOWN_RECEIVERS_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)

    rows = []
    for _, rr in df_expanded.iterrows():
        h = rr.get("height")
        for c in recv_cols:
            v = rr.get(c)
            if pd.isna(v):
                continue
            v = str(v)
            if not any(v.startswith(p) for p in prefixes):
                rows.append({"height": h, "receiver": v, "col": c})

    df_unknown_h = pd.DataFrame(rows).drop_duplicates()
    safe_to_csv(df_unknown_h, UNKNOWN_RECEIVERS_WITH_HEIGHT_FILE, allow_empty_overwrite=ALLOW_EMPTY_OVERWRITE)


if __name__ == "__main__":
    main()

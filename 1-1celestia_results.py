#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
BlockResults downloader (post-fetch) - strictly match existing BlockNum_<HEIGHT>.json files.

目的:
- 既に保存済みの BLOCK_DIR/BlockNum_<HEIGHT>.json(.gz) 群の "存在する height" のみを対象に、
  /block_results?height=<HEIGHT> を後追いで取得して
  BLOCK_RESULTS_DIR/BlockResults_<HEIGHT>.json として保存する。

特徴:
- 直下 glob のみ（再帰なし）
- 既存ファイルがある場合は SKIP_IF_EXISTS で制御（壊れていれば再取得可）
- atomic write（.part → os.replace）
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from tqdm import tqdm


# ================== 設定 ==================
RPC_BASE = "https://celestia-rpc.publicnode.com"  # 末尾スラッシュ不要

# 既に落としてある /block の保存ディレクトリ（BlockNum_*.json が直下にある想定）
BLOCK_DIR = Path("BC/celestia")

# /block_results の保存先
BLOCK_RESULTS_DIR = Path("BC/celestia_results")

# 既にファイルがある場合にスキップするか（True推奨）
SKIP_IF_EXISTS = True

# SKIP 時に既存 JSON の軽い整合性チェックを行うか
VERIFY_EXISTING_JSON = True

# 取得タイムアウト（秒）
TIMEOUT_SEC = 0.5

# リトライ
RETRY_LIMIT = 100
SLEEP_TIME = 0.5  # 秒

HEADERS = {"User-Agent": "Mozilla/5.0"}

# デバッグ（必要なら制限）
DEBUG_MODE = False
DEBUG_MAX_HEIGHTS = 500000  # DEBUG_MODE=True のときのみ有効


# ================== 共通関数 ==================
RE_HEIGHT = re.compile(r"^BlockNum_(\d+)\.json(?:\.gz)?$")


def rpc_url(path: str) -> str:
    return RPC_BASE.rstrip("/") + "/" + path.lstrip("/")


def fetch_json_with_retries(
    session: requests.Session,
    url: str,
    retry_limit: int = RETRY_LIMIT,
    sleep_sec: float = SLEEP_TIME,
    timeout_sec: int = TIMEOUT_SEC,
) -> Optional[Dict[str, Any]]:
    for attempt in range(1, retry_limit + 1):
        try:
            r = session.get(url, headers=HEADERS, timeout=timeout_sec)
            r.raise_for_status()
            return r.json()
        except Exception:
            if attempt < retry_limit:
                time.sleep(sleep_sec)
            else:
                break
    return None


def is_existing_json_ok(path: Path) -> bool:
    try:
        if not path.exists():
            return False
        if path.stat().st_size < 5:
            return False
        with path.open("r", encoding="utf-8") as f:
            json.load(f)
        return True
    except Exception:
        return False


def atomic_write_json(path: Path, obj: Dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)

    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())

    os.replace(tmp, path)


def list_heights_from_block_files(block_dir: Path) -> List[int]:
    """
    BLOCK_DIR 直下の BlockNum_<HEIGHT>.json(.gz) から height を抽出して昇順で返す。
    """
    files = list(block_dir.glob("BlockNum_*.json")) + list(block_dir.glob("BlockNum_*.json.gz"))
    heights: List[int] = []
    for p in files:
        m = RE_HEIGHT.match(p.name)
        if not m:
            continue
        heights.append(int(m.group(1)))
    return sorted(set(heights))


def fetch_block_results(session: requests.Session, height: int) -> Optional[Dict[str, Any]]:
    url = rpc_url(f"/block_results?height={height}")
    data = fetch_json_with_retries(session, url)
    if not data or "result" not in data:
        return None
    return data["result"]


# ================== main ==================
def main() -> None:
    if not BLOCK_DIR.exists():
        raise RuntimeError(f"BLOCK_DIR not found: {BLOCK_DIR.resolve()}")

    BLOCK_RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    heights = list_heights_from_block_files(BLOCK_DIR)

    print(f"[INFO] BLOCK_DIR={BLOCK_DIR.resolve()}")
    print(f"[INFO] existing BlockNum heights={len(heights)} (shallow scan)")
    print(f"[INFO] BLOCK_RESULTS_DIR={BLOCK_RESULTS_DIR.resolve()}")
    print(f"[INFO] SKIP_IF_EXISTS={SKIP_IF_EXISTS} (VERIFY_EXISTING_JSON={VERIFY_EXISTING_JSON})")
    print(f"[INFO] RPC_BASE={RPC_BASE}")
    print(f"[INFO] DEBUG_MODE={DEBUG_MODE} (DEBUG_MAX_HEIGHTS={DEBUG_MAX_HEIGHTS})")

    if not heights:
        print("[ERROR] No BlockNum_*.json(.gz) found in BLOCK_DIR.")
        return

    if DEBUG_MODE:
        heights = heights[:DEBUG_MAX_HEIGHTS]
        print(f"[INFO] DEBUG: limiting heights to {len(heights)}")

    session = requests.Session()

    downloaded = 0
    skipped = 0
    overwritten = 0
    failed = 0

    try:
        for height in tqdm(heights, desc="Fetching block_results", unit="block"):
            out_path = BLOCK_RESULTS_DIR / f"BlockResults_{height}.json"

            # ---- 0) 既存ファイル処理 ----
            if SKIP_IF_EXISTS and out_path.exists():
                if VERIFY_EXISTING_JSON:
                    if is_existing_json_ok(out_path):
                        skipped += 1
                        continue
                    # 壊れていれば再取得
                else:
                    skipped += 1
                    continue

            # ---- 1) block_results 取得 ----
            br = fetch_block_results(session, height)
            if not br:
                failed += 1
                continue

            existed = out_path.exists()
            atomic_write_json(out_path, br)

            if existed and not SKIP_IF_EXISTS:
                overwritten += 1
            else:
                downloaded += 1

    except KeyboardInterrupt:
        print("\n[WARN] Interrupted by user (Ctrl+C).")

    finally:
        print("==== SUMMARY ====")
        print(f"target heights  : {len(heights)} (from existing BlockNum files)")
        print(f"downloaded/new  : {downloaded}")
        print(f"overwritten     : {overwritten}")
        print(f"skipped(existing): {skipped}")
        print(f"failed(fetch)   : {failed}")
        print(f"block_dir       : {BLOCK_DIR.resolve()}")
        print(f"results_dir     : {BLOCK_RESULTS_DIR.resolve()}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Osmosis block downloader (CometBFT/Tendermint RPC)

要点:
- 既存ファイルがある場合の挙動は SKIP_IF_EXISTS で制御する。
  - True  : 既に JSON があればスキップ（任意で簡易検証して壊れていれば再取得）
  - False : 常に再取得して上書き（atomic replace）
- 途中終了しても壊れた JSON を残しにくいように .part へ書いてから置換する。

依存:
- requests
- tqdm
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from tqdm import tqdm


# ================== 設定 ==================
RPC_BASE = "https://celestia-rpc.publicnode.com"

# 最新ブロックから遡って取得する件数
BLOCK_COUNT = 300000

# 保存先
SAVE_DIR = Path("celestia")

# 既にファイルがある場合にスキップするか（True推奨）
SKIP_IF_EXISTS = True

# SKIP 時に既存 JSON の軽い整合性チェックを行うか
# True にすると「壊れている/空/JSONとして読めない」場合は再取得する
VERIFY_EXISTING_JSON = True

# 取得タイムアウト（秒）
TIMEOUT_SEC = 10

# リトライ
RETRY_LIMIT = 100
SLEEP_TIME = 1.0  # 秒（一定）

# validators を取得するか（必要なら True に）
FETCH_VALIDATORS = False
PER_PAGE = 100
MAX_PAGES = 200  # 異常系で無限ループしないための上限

HEADERS = {"User-Agent": "Mozilla/5.0"}


# ================== 共通関数 ==================
def rpc_url(path: str) -> str:
    return RPC_BASE.rstrip("/") + "/" + path.lstrip("/")


def fetch_json_with_retries(
    session: requests.Session,
    url: str,
    retry_limit: int = RETRY_LIMIT,
    sleep_sec: float = SLEEP_TIME,
    timeout_sec: int = TIMEOUT_SEC,
) -> Optional[Dict[str, Any]]:
    last_err: Optional[Exception] = None
    for attempt in range(1, retry_limit + 1):
        try:
            r = session.get(url, headers=HEADERS, timeout=timeout_sec)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            if attempt < retry_limit:
                time.sleep(sleep_sec)
            else:
                break
    # 最終的に失敗
    return None


def get_latest_height(session: requests.Session) -> int:
    url = rpc_url("/block")
    data = fetch_json_with_retries(session, url)
    if not data or "result" not in data:
        raise RuntimeError(f"Failed to fetch latest block from {url}")
    try:
        return int(data["result"]["block"]["header"]["height"])
    except Exception as e:
        raise RuntimeError(f"Unexpected latest /block response shape: {e}")


def is_existing_json_ok(path: Path) -> bool:
    """
    既存ファイルの簡易検証:
    - 存在する
    - サイズが極小でない
    - JSONとして parse できる
    """
    try:
        if not path.exists():
            return False
        if path.stat().st_size < 5:  # 空/途中書きの可能性
            return False
        with path.open("r", encoding="utf-8") as f:
            json.load(f)
        return True
    except Exception:
        return False


def atomic_write_json(path: Path, obj: Dict[str, Any]) -> None:
    """
    .part に書き出してから os.replace で原子的に置換する。
    """
    tmp = path.with_suffix(path.suffix + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)

    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=4, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())

    os.replace(tmp, path)


def fetch_block_info(session: requests.Session, height: int) -> Optional[Dict[str, Any]]:
    url = rpc_url(f"/block?height={height}")
    data = fetch_json_with_retries(session, url)
    if not data:
        return None
    return data.get("result")  # 失敗時は None の可能性あり


def fetch_validators(session: requests.Session, height: int) -> Optional[List[Dict[str, Any]]]:
    """
    /validators はページングされるため、空になるまで集める。
    Tendermint系のレスポンスは実装により total/count が異なる場合があるので、
    validators が空になったら終了する保守的な方式にしている。
    """
    all_vals: List[Dict[str, Any]] = []

    for page in range(1, MAX_PAGES + 1):
        url = rpc_url(f"/validators?height={height}&per_page={PER_PAGE}&page={page}")
        data = fetch_json_with_retries(session, url)
        if not data:
            return None  # validators 取得自体が失敗した扱い

        result = data.get("result")
        if not isinstance(result, dict):
            break

        vals = result.get("validators")
        if not isinstance(vals, list) or len(vals) == 0:
            break

        all_vals.extend(vals)

        # 参考: total/count があれば早期終了
        try:
            total = int(result.get("total", "0"))
            count = int(result.get("count", "0"))
            # total が有効なら、収集数が total 以上で終了
            if total > 0 and len(all_vals) >= total:
                break
            # count が PER_PAGE 未満なら最後のページの可能性
            if count > 0 and count < PER_PAGE:
                break
        except Exception:
            pass

    return all_vals


# ================== main ==================
def main() -> None:
    SAVE_DIR.mkdir(parents=True, exist_ok=True)

    session = requests.Session()

    latest_height = get_latest_height(session)
    print(f"[INFO] latest_height={latest_height}")
    print(f"[INFO] BLOCK_COUNT={BLOCK_COUNT}")
    print(f"[INFO] SAVE_DIR={SAVE_DIR.resolve()}")
    print(f"[INFO] SKIP_IF_EXISTS={SKIP_IF_EXISTS} (VERIFY_EXISTING_JSON={VERIFY_EXISTING_JSON})")
    print(f"[INFO] FETCH_VALIDATORS={FETCH_VALIDATORS}")

    downloaded = 0
    skipped = 0
    overwritten = 0
    failed = 0
    max_height = latest_height
    min_height = max(1, latest_height - (BLOCK_COUNT - 1))

    try:
        for height in tqdm(range(max_height, min_height - 1, -1), desc="Fetching blocks", unit="block"):
            out_path = SAVE_DIR / f"BlockNum_{height}.json"

            # ---- 0) 既存ファイル処理 ----
            if SKIP_IF_EXISTS and out_path.exists():
                if VERIFY_EXISTING_JSON:
                    if is_existing_json_ok(out_path):
                        skipped += 1
                        continue
                    # 壊れていれば再取得（下へ進む）
                else:
                    skipped += 1
                    continue

            # ---- 1) block 取得 ----
            block_info = fetch_block_info(session, height)
            if not block_info:
                failed += 1
                continue

            # ---- 2) validators 取得（任意） ----
            validators: Optional[List[Dict[str, Any]]] = None
            if FETCH_VALIDATORS:
                validators = fetch_validators(session, height)
                if validators is None:
                    # validators 取得に失敗したが block は取れている場合:
                    # 方針として「失敗扱いで保存しない」か「blockだけ保存する」か選べる。
                    # ここでは block だけ保存する。
                    validators = []

            # ---- 3) 保存 ----
            output: Dict[str, Any] = {"block_info": block_info}
            if FETCH_VALIDATORS:
                output["validators"] = validators

            existed = out_path.exists()
            atomic_write_json(out_path, output)

            if existed and not SKIP_IF_EXISTS:
                overwritten += 1
            else:
                downloaded += 1

    except KeyboardInterrupt:
        print("\n[WARN] Interrupted by user (Ctrl+C).")

    finally:
        print("==== SUMMARY ====")
        print(f"range           : {max_height} .. {min_height} (count={max_height - min_height + 1})")
        print(f"downloaded/new  : {downloaded}")
        print(f"overwritten     : {overwritten}")
        print(f"skipped(existing): {skipped}")
        print(f"failed(fetch)   : {failed}")
        print(f"save_dir        : {SAVE_DIR.resolve()}")


if __name__ == "__main__":
    main()

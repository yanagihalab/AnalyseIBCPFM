"""Extract Osmosis PFM send and terminal events from paired offline RPC records."""

import argparse
import csv
import gzip
import json
from itertools import zip_longest
from pathlib import Path

import pandas as pd


def records(path, prefix, start, end):
    if path.is_dir():
        for height in range(start, end + 1):
            plain = path / f"{prefix}_{height}.json"
            zipped = plain.with_suffix(".json.gz")
            if plain.is_file() == zipped.is_file():
                raise ValueError(f"Expected exactly one {plain} or {zipped}")
            with (plain.open("rt", encoding="utf-8") if plain.is_file()
                  else gzip.open(zipped, "rt", encoding="utf-8")) as stream:
                yield json.load(stream)
    else:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                yield json.loads(line)


def is_forward(attrs):
    raw = attrs.get("packet_data") or bytes.fromhex(attrs["packet_data_hex"])
    packet = json.loads(raw)
    if not all(k in packet for k in ("amount", "denom", "sender", "receiver")):
        raise ValueError("Incomplete ICS-20 send data")
    memo = packet.get("memo")
    if isinstance(memo, str):
        try:
            memo = json.loads(memo)
        except ValueError:
            return False
    forward = memo.get("forward") if isinstance(memo, dict) else None
    return isinstance(forward, dict) and all(forward.get(k) for k in ("receiver", "port", "channel"))


def extract(blocks, results, start, end):
    if not 1 <= start <= end:
        raise ValueError("Invalid height range")
    packets = {}
    previous = None
    for height, block, result in zip_longest(range(start, end + 1), blocks, results):
        if height is None or block is None or result is None:
            raise ValueError("Expected exactly one block and result for each height")
        block = block.get("block_info", block)
        header = block.get("result", block)["block"]["header"]
        result = result.get("result", result)
        if (header["chain_id"] != "osmosis-1" or int(header["height"]) != height
                or int(result["height"]) != height):
            raise ValueError(f"Wrong chain or height at {height}")
        stamp = pd.Timestamp(header["time"])
        if pd.isna(stamp) or stamp.tz is None or (previous is not None and stamp <= previous):
            raise ValueError(f"Invalid block timestamp at {height}")
        previous = stamp
        for tx in result["txs_results"] or []:
            if int(tx.get("code", 0)) != 0:
                continue
            for event in tx["events"]:
                kind = event["type"]
                if kind not in ("send_packet", "acknowledge_packet", "timeout_packet"):
                    continue
                attrs = {a["key"]: a["value"] for a in event["attributes"]}
                if attrs["packet_src_port"] != "transfer" or attrs["packet_dst_port"] != "transfer":
                    continue
                key = ("transfer", attrs["packet_src_channel"], int(attrs["packet_sequence"]))
                if kind == "send_packet":
                    if not is_forward(attrs):
                        continue
                    if key in packets:
                        raise ValueError(f"Duplicate PFM send at {height}")
                    packets[key] = dict(send_height=height, send_time=stamp, status="pending",
                                        terminal_event="", terminal_height="", delta_seconds="")
                elif key in packets:
                    row = packets[key]
                    if row["terminal_event"] or row["send_height"] >= height:
                        raise ValueError(f"Ambiguous terminal event at {height}")
                    row.update(terminal_event=kind, terminal_height=height,
                               status="ack" if kind == "acknowledge_packet" else "timeout",
                               delta_seconds=(stamp.value - row["send_time"].value) / 1e9)
    return packets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("blocks", "results", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--start", type=int, required=True)
    parser.add_argument("--end", type=int, required=True)
    args = parser.parse_args()
    packets = extract(records(args.blocks, "BlockNum", args.start, args.end),
                      records(args.results, "BlockResults", args.start, args.end),
                      args.start, args.end)
    with args.output.open("x", encoding="utf-8", newline="") as stream:
        out = csv.writer(stream)
        out.writerow(["packet_src_port", "packet_src_channel", "packet_sequence",
                      "send_height", "terminal_height", "terminal_event", "status", "delta_seconds"])
        for key, row in packets.items():
            out.writerow([*key, row["send_height"], row["terminal_height"],
                          row["terminal_event"], row["status"], row["delta_seconds"]])
    print(f"heights={args.start}..{args.end} sends={len(packets)} output={args.output}")


if __name__ == "__main__":
    main()

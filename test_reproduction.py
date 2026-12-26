"""Offline tests for the public PFM snapshot and a synthetic two-height trace."""

import gzip
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from extract_pfm import extract, records
from draw_axelar import c_samples, gaussian
from reproduce_pfm import check_snapshot, select_rows


def event(kind, sequence, memo=None):
    attrs = dict(packet_src_port="transfer", packet_dst_port="transfer",
                 packet_src_channel="channel-1", packet_sequence=str(sequence))
    if memo is not None:
        payload = dict(denom="utest", amount="1", sender="s", receiver="r", memo=memo)
        attrs["packet_data_hex"] = json.dumps(payload).encode().hex()
    return {"type": kind, "attributes": [{"key": k, "value": v} for k, v in attrs.items()]}


def example():
    blocks = [{"block_info": {"block": {"header": dict(chain_id="osmosis-1", height=str(i),
               time=f"2026-01-01T00:00:0{i}.00000000{i}Z")}}} for i in (1, 2)]
    memo = json.dumps({"forward": {"port": "transfer", "channel": "channel-2", "receiver": "x"}})
    sends = [event("send_packet", i, memo) for i in (1, 2, 3)] + [event("send_packet", 4, "")]
    terminals = [event("acknowledge_packet", 1), event("timeout_packet", 2)]
    results = [dict(height="1", txs_results=[dict(code=0, events=sends)]),
               dict(height="2", txs_results=[dict(code=0, events=terminals),
                                             dict(code=1, events=[event("acknowledge_packet", 3)])])]
    return blocks, results


class ReproductionTests(unittest.TestCase):
    def test_interval_c_primary_and_sensitivity(self):
        main, expanded = c_samples()
        self.assertEqual((main.size, expanded.size), (644, 651))
        np.testing.assert_array_equal(expanded, np.sort(np.r_[main, [24.] * 6, 48.]))
        for y, expected in [(main, (3717.5, 3739.8, 0.5244)),
                            (expanded, (3782.0, 3804.3, 0.5241))]:
            result = gaussian(y)
            self.assertEqual((round(result["AIC"], 1), round(result["BIC"], 1),
                              round(result["KS"], 4)), expected)

    def test_public_windows(self):
        self.assertEqual(set(select_rows().index),
                         set(select_rows(window="table3").index) | set(select_rows(window="beyond").index))
        for window, expected in [
            ("all", [25.819744, 223.332023, 23656.029453]),
            ("table3", [26.148523, 336.153337, 24825.599836]),
            ("beyond", [23.356656, 71.119497, 8229.920986]),
        ]:
            times, _, _ = check_snapshot(window=window)
            np.testing.assert_allclose(np.percentile(times, [50, 95, 99]), expected, atol=1e-6, rtol=0)

    def test_paired_files(self):
        blocks, results = example()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            for i, (block, result) in enumerate(zip(blocks, results), 1):
                (path / f"BlockNum_{i}.json").write_text(json.dumps(block))
                with gzip.open(path / f"BlockResults_{i}.json.gz", "wt") as f:
                    json.dump(result, f)
            packets = extract(records(path, "BlockNum", 1, 2), records(path, "BlockResults", 1, 2), 1, 2)
        self.assertEqual([p["status"] for p in packets.values()], ["ack", "timeout", "pending"])
        self.assertEqual(packets[("transfer", "channel-1", 1)]["delta_seconds"], 1.000000001)

    def test_invalid_input(self):
        blocks, results = example()
        with self.assertRaises(ValueError):
            extract(blocks, results[:1], 1, 2)
        with self.assertRaises(ValueError):
            extract(blocks, results[::-1], 1, 2)
        results[1]["txs_results"][0]["events"].append(event("acknowledge_packet", 1))
        with self.assertRaises(ValueError):
            extract(blocks, results, 1, 2)


if __name__ == "__main__":
    unittest.main()

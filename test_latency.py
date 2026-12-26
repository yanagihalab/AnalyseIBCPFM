# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AnalyseIBCPFM latency analysis contributors
"""Cross-check the released observations against the earlier public aggregates."""

import unittest

import numpy as np
import pandas as pd

from reproduce_latency import DATA, axelar, cohorts, daily_fit, single_hop


class LatencyTests(unittest.TestCase):
    def test_single_hop(self):
        summary = single_hop().set_index("destination")
        sends = pd.read_csv(DATA / "single_hop.csv")
        bins = pd.read_csv(DATA.parent / "direct_ack_bins.csv")
        self.assertEqual(len(sends), 7040)
        for dest, expected in [("Hub", [5806, 5806, 0, 1]), ("Celestia", [1234, 1233, 1, 5])]:
            fields = ["sends", "acks", "timeouts", "no_ack_by_60s"]
            self.assertEqual(summary.loc[dest, fields].tolist(), expected)
            ack = sends.loc[sends.destination.eq(dest) & sends.outcome_24h.str.startswith("ack_")]
            counts = np.bincount(np.floor(ack.elapsed_s).astype(int), minlength=len(bins))
            np.testing.assert_array_equal(counts, bins[dest.lower()])

    def test_paired_durations(self):
        main, full = axelar()
        b = pd.read_csv(DATA.parent / "interval_b.csv")
        c = pd.read_csv(DATA.parent / "interval_c_counts.csv")
        np.testing.assert_allclose(np.sort(main.B_s), b.interval_b_s, rtol=0, atol=1e-9)
        np.testing.assert_array_equal(np.sort(main.C_s), np.repeat(c.interval_c_s, c.matched_count))
        np.testing.assert_array_equal(np.sort(full.C_s),
                                      np.repeat(c.interval_c_s, c.matched_count + c.missing_receipt_count))
        self.assertAlmostEqual(main.recorded_total_s.median(), 80.7755)
        self.assertAlmostEqual(main.total_s.median(), 80.7753125)
        self.assertAlmostEqual((main.total_s - main.recorded_total_s).abs().max(), .0005)

    def test_daily_correlations(self):
        expected = {
            "matched": (644, [.449826599, .082165168, .987217077, .809986118]),
            "matched_omit6": (638, [.467450542, .080067689, .963390671, .232228437]),
            "supplement": (651, [.987076614, .812373936]),
            "supplement_omit6": (645, [.959852000, .259109433]),
        }
        for group, data, stages in cohorts():
            size, coefficients = expected.pop(group)
            self.assertEqual(size, len(data))
            actual = [daily_fit(data, stage)[1].rvalue for stage in stages]
            np.testing.assert_allclose(actual, coefficients, rtol=0, atol=1e-8)
        self.assertFalse(expected)


if __name__ == "__main__":
    unittest.main()

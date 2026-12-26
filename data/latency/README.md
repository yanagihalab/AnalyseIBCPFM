# Single-hop IBC and Axelar analysis datasets

These are derived observations from public chain records, not node exports.
Both files use UTC dates of **send** and durations in seconds. They are
different cohorts and should not be joined by row number or treated as a
single route comparison. Run [step 8](../../README.md#8-reproduce-the-single-hop-summaries-and-axelar-correlations)
from the repository root to generate the statistics and plots offline.

## Single-hop IBC: 16 send days

[single_hop.csv](single_hop.csv) contains one row per eligible Osmosis
send from 2026-06-30 00:00 to 2026-07-16 00:00 UTC (end excluded). The
Osmosis archive through height 66,484,800 includes July 16 for follow-up.
The earlier **Cosmos Hub to Osmosis** observations in Fig. 3 are not
in this release. These observations run in the other direction or go to Celestia.

* From successful transactions on transfer ports, take `send_packet`
  events with an empty packet memo. Include embedded sends. This identifies
  an observed hop, not the user's entire cross-chain path.
* Match `acknowledge_packet` or `timeout_packet` on Osmosis by source
  channel, destination channel and packet sequence. Observe up to and
  including 86,400 seconds from each send. A timeout is not an ACK.
* `send_day_utc` is YYYY-MM-DD. `destination` is Hub (Cosmos Hub,
  channels 0 to 141) or Celestia (6994 to 2). `outcome_24h` is
  `ack_result`, `ack_unknown` (ACK observed but payload not classified),
  or `timeout`. All 7,040 sends had a terminal event in this window.
* `elapsed_s` is terminal minus send block time on Osmosis. Percentiles
  use only ACKs (linear interpolation). Counts without ACK by a deadline
  include all sends without an observed ACK at or before that deadline.
  Do not treat ACK counts as confirmed successes. Repeated measurements
  are retained; row order within a day is not chronological.

| Destination | Sends | ACKs | Unclassified ACKs (subset) | Timeouts | Median ACK (s) | No ACK by 60 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cosmos Hub | 5,806 | 5,806 | 6 | 0 | 12.65 | 1 |
| Celestia | 1,234 | 1,233 | 0 | 1 | 10.67 | 5 |

## Axelar: 18 send days

[axelar.csv](axelar.csv) contains paired observations from Osmosis through
Axelar to Ethereum, by `send_day_utc` (2026-06-29 to 2026-07-16 inclusive).
Of 669 eligible sends, 651 had a matched execution. The 18 without a match
are not latency observations; lack of a match is not a failure classification.

* `cohort=matched`: **644** transfers with all four endpoints. Use only
  these for the primary analysis. `A_s` is Osmosis packet send to Axelar
  receipt, `B_s` is receipt to Ethereum Gateway approval, and `C_s` is
  approval to ContractCallExecuted on Ethereum.
* `cohort=extra`: seven transfers lacking receipt times. A and B are
  blank, not zero. Combine with the 644 only for the supplementary C and
  total sensitivity checks (651, **not** a second independent sample).
* `total_s` is execution time minus send time, used for daily correlations.
  `recorded_total_s` is the millisecond total used for Table 6. In the
  matched cohort their maximum absolute difference is 0.0005 s. These
  observed timestamp differences are not measurements of clock offsets.
* Retain file order for reassignment: ascending send time with the original
  order preserved within ties. The files omit exact event timestamps,
  addresses, packet and command identifiers, transaction hashes, amounts,
  and memo contents. No new record can be joined by an identifier here.
  Durations are not a guarantee against linkage to public records.

### Daily association and sensitivity

For each interval and send day calculate the mean and sample standard
deviation `s` (denominator n - 1). Fit the daily mean to
`s ln(s / 1 second)`, using its continuous value zero at s = 0.
Each day has equal weight. Corr. Coef. is Pearson's correlation over
**18 daily points**, not individual transfers. The separate paired
A-B, A-C and B-C correlations in Table 7 use the 644 transfers.

| Group | Transfers | A | B | C | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| matched | 644 | 0.450 | 0.082 | 0.987 | 0.810 |
| matched_omit6 | 638 | 0.467 | 0.080 | 0.963 | 0.232 |
| supplement | 651 | n/a | n/a | 0.987 | 0.812 |
| supplement_omit6 | 645 | n/a | n/a | 0.960 | 0.259 |

The omit6 analyses remove the six whole transfers with C >= 384 s before
recomputing the daily statistics. They are sensitivity checks, not the
primary estimates. A high coefficient is not evidence of causation or
a date-specific mechanism.

With `--references`, keep daily counts fixed within each sample and
move intact transfer rows across day slots. Use all nonzero cyclic shifts
and 10,000 independent shuffles (NumPy default_rng, seed 11229575 reset
per sample). The output reports reference quantiles and the fraction of
coefficients at least as large as observed, not a confidence interval.

## Verification and reuse scope

The checks in [test_latency.py](../../test_latency.py) compare the new
rows to the earlier single-hop bins, sorted interval B and interval C
counts. They verify analysis inputs, not reconstruction of raw events.
Run `shasum -a 256 -c SHA256SUMS` from this directory to check the CSVs.

## Licenses and attribution

The AnalyseIBCPFM latency analysis contributors license their contributions
to [single_hop.csv](single_hop.csv) and [axelar.csv](axelar.csv) under
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/)
(SPDX: `CC-BY-4.0`; [license text](../../LICENSES/CC-BY-4.0.txt)).
Credit the creators, link to the source and license, and indicate any changes.

Suggested credit: AnalyseIBCPFM latency analysis contributors (2026),
*Single-hop IBC and Axelar analysis datasets*, [source](https://github.com/yanagihalab/AnalyseIBCPFM/tree/main/data/latency),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
For reproducibility, include the CSV filename and commit used.

The new [analysis script](../../reproduce_latency.py) and
[tests](../../test_latency.py) are licensed under the [MIT License](../../LICENSES/MIT.txt).
Retain its copyright and permission notices in copies or substantial portions.

These grants do not relicense the other repository files, including the
historical PFM data, earlier aggregate tables, scripts called by `--paper`,
or third-party dependencies. Underlying third-party rights are unaffected.

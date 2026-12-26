# AnalyseIBCPFM

Recompute Osmosis Packet Forward Middleware (PFM) timings, single-hop IBC
acknowledgements and Axelar latency statistics. These are separate samples.
See the [duration data, cohort definitions and reuse scope](data/latency/)
and [offline analysis](reproduce_latency.py). No node is needed for these CSVs.

### Licenses for the paired latency release

| Files covered | License |
| --- | --- |
| [single_hop.csv](data/latency/single_hop.csv) and [axelar.csv](data/latency/axelar.csv) | [CC BY 4.0](LICENSES/CC-BY-4.0.txt) |
| [reproduce_latency.py](reproduce_latency.py) and [test_latency.py](test_latency.py) | [MIT License](LICENSES/MIT.txt) |

These licenses apply only to the four files listed, not to the repository
as a whole. See the [attribution and scope notes](data/latency/README.md#licenses-and-attribution).

### Analysis coverage

| Target | Input | Reproduction status |
| --- | --- | --- |
| Table 3, Osmosis height check | Public PFM CSV | Send-height restriction only, not a reconstruction of historical raw coverage |
| Fig. 4, PFM histograms | Public PFM CSV | Three empirical views, plus a log-log CCDF as a fourth panel |
| Raw PFM event extraction | User-supplied Osmosis blocks and execution results | Offline parser; historical raw JSON not bundled |
| Single-hop IBC | [7,040 Osmosis sends](data/latency/single_hop.csv) | Step 8: two destinations, 7,039 ACKs and one timeout; not historical Fig. 3 |
| Axelar correlations | [Paired durations](data/latency/axelar.csv) | Step 8: 644 matched transfers, daily fits and sensitivity checks |
| Axelar Interval B mixtures | Public sorted duration column | Re-fit and diagnostic plot, not the original fitting environment |
| Axelar Interval C | Public exact frequency table | Step 7: 644 matched transfers for the primary analysis, 651 only for the supplementary sensitivity analysis |

### Figure index

Figure numbers refer to the original version, before any renumbering.
These are analytical reconstructions, not copies of the published artwork.

| Figure | Subject | Command below | Output and coverage |
| --- | --- | --- | --- |
| 1 | PFM success/error flow | None | Conceptual diagram |
| 2 | Off-chain and on-chain timing domains | None | Conceptual diagram |
| 3 | Historical Cosmos Hub to Osmosis | Not available | Individual historical observations missing. Do not substitute the opposite direction below. |
| 4 | PFM time distribution | Step 3, all | `pfm.png`: panels a-c plus a new CCDF. Table 3 filter is a separate check. |
| 5 | Final and intermediate chains | Step 5 | `fig5.png`: replot of published counts, all 2,873 sends |
| 6 | Axelar measurement endpoints | None | Conceptual diagram |
| 7 | Four latency distributions | Step 8, `--paper` | `fig7.png`, `table6.tsv`; reconstructed bins |
| 8 | Three component pairs | Step 8, `--paper` | `fig8.png`, `table7.tsv`; separate from daily correlations |
| 9 | Mixture fits and Q-Q diagnostic | Step 8, `--paper` | All four panels from paired durations and the public B column, primary n = 644. See step 7 for C sensitivity. |

The downloadable PFM data are not single-hop or Axelar inputs.

## 1. Set up the environment

On Linux or macOS with Git and Docker, run these commands in order. Skip
the first two if already in the repository root. Building needs network
access. The actual analysis runs offline, without a node or credentials.

```sh
git clone https://github.com/yanagihalab/AnalyseIBCPFM.git
cd AnalyseIBCPFM
docker build -t analyseibcpfm:figures .
mkdir -p artifacts
docker run --rm --network none --entrypoint python analyseibcpfm:figures -m unittest -v test_reproduction test_latency
```

Expect seven tests: four PFM/fit checks and three checks of single-hop
bins, paired durations and daily correlations.
Use fresh output names on repeat runs. The image includes the public CSV inputs listed below, the scripts and
pinned dependencies. It does not include local raw input directories.

Without Docker, use CPython 3.12.16 in a fresh environment:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements.txt
python -m pip check
python -m unittest -v test_reproduction test_latency
mkdir -p artifacts
```

The [pins](requirements.txt) describe the verified re-run environment
(Linux ARM64), not necessarily the original collection or fitting versions.
For the local commands below, keep this environment active.

## 2. Process paired JSON (optional; skip to step 3 for public data)

[extract_pfm.py](extract_pfm.py) expects one **complete, contiguous**
sequence of Osmosis heights. The first command below illustrates the
filenames used by the block downloaders. Supply files from the correct
archive before running it; the repository does not include these blocks.

* `input/blocks/BlockNum_<height>.json`: `block_info.block.header`
  with `chain_id`, `height` and an offset-aware `time`.
* `input/results/BlockResults_<height>.json`: `height` and
  `txs_results`. Each successful transaction has events with decoded
  attribute keys and values. Both file types may have a `.gz` suffix.
* A raw RPC `result` wrapper is also accepted. Alternatively pass two
  ordered JSONL files, one object per line, optionally gzipped. File
  inputs must contain exactly the specified inclusive height range.

Example for a separate 1,000-height validation slice, **not Table 3**:

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/in:ro" -v "$PWD/artifacts:/out" \
  --entrypoint python analyseibcpfm:figures extract_pfm.py \
  --blocks /in/blocks --results /in/results --start 66190052 --end 66191051 \
  --output /out/events.csv
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" analyseibcpfm:figures \
  --events /out/events.csv --figure /out/events.png
```

Local equivalent for paired compressed RPC streams:

```sh
python extract_pfm.py --blocks input/blocks.jsonl.gz --results input/results.jsonl.gz \
  --start 66190052 --end 66191051 --output artifacts/events.csv
python reproduce_pfm.py --events artifacts/events.csv --figure artifacts/events.png
```

For this slice, five matching sends and five ACKs were observed. For other
data, change both heights and input paths. Include follow-up blocks through
the intended observation cutoff **before** filtering sends. Ending at the
last eligible send can censor its ACK. Never append this slice to Table 3.

The parser checks chain, paired heights and increasing header timestamps.
It uses successful transactions on the transfer ports and identifies
ICS-20 sends by a top-level `forward` memo with receiver, port and channel
in `packet_data` or `packet_data_hex`. This is a forwarding indicator, not
proof of each hop. Match `acknowledge_packet` or `timeout_packet` on Osmosis
by source port, source channel and sequence. Unmatched sends remain pending.
An ACK is not proof of application-level success. Only ACK durations
(terminal minus send block timestamps) enter latency statistics. A CSV
with no ACKs has no latency plot. The parser was checked on a separate
slice, not against every historical PFM block.

## 3. Reproduce the PFM table check and figure

[reproduce_pfm.py](reproduce_pfm.py) defaults to the
[public packet table](output/osmosis_pfm_trace/pfm_terminal_status.csv).
It does not read step 2 outputs unless explicitly given `--events`.

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" analyseibcpfm:figures \
  --window all --figure /out/pfm.png --tables /out/all
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" analyseibcpfm:figures \
  --window table3 --figure /out/pfm_table3.png --tables /out/table3
docker run --rm --network none analyseibcpfm:figures --window beyond
```

Local equivalents:

```sh
python reproduce_pfm.py --window all --figure artifacts/pfm.png --tables artifacts/all
python reproduce_pfm.py --window table3 --figure artifacts/pfm_table3.png --tables artifacts/table3
python reproduce_pfm.py --window beyond
```

The [published snapshot](https://github.com/yanagihalab/AnalyseIBCPFM/tree/1cca939fc8837d4add7b142adfaabb6fea9812d4/output/osmosis_pfm_trace)
contains send heights 52,428,290 to 53,210,245. The Table 3 filter is
**52,428,190 through 53,092,621 inclusive**, applied to `send_height`
only. Keep later observed ACKs; no 24-hour truncation. The last row below
counts sends above the upper bound. No published send precedes the lower
bound. These counts do not establish the cause of the range discrepancy.

| Window | Sends | ACK | Pending | Median (s) | p95 (s) | p99 (s) | >=600 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| all | 2873 | 2868 | 5 | 25.819744 | 223.332023 | 23656.029453 | 119 |
| table3 | 2488 | 2484 | 4 | 26.148523 | 336.153337 | 24825.599836 | 112 |
| beyond | 385 | 384 | 1 | 23.356657 | 71.119497 | 8229.920986 | 7 |

The full sample is checked against [reference statistics](output/osmosis_pfm_trace/pfm_completion_time_stats.csv)
to 1e-8 s, including mean 1012.485076685 s and p90 48.383045006 s.
Historical `success` here denotes an observed ACK. Pending observations
are neither assigned zero duration nor counted as timeouts.

The manuscript uses strictly greater than 600 seconds. The CCDF includes
equality. No observed duration equals 600 s in this snapshot, so both
definitions give the counts in the last column.

The 300 dpi PNG shows 0-150 s, 0-600 s and 1-1,000 s views (40, 60 and
70 equal-width bins spanning the minimum to maximum **within each view**).
The third uses log counts. The additional panel plots the full selected
ACK sample on log-log axes. Each table directory contains `histogram_bins.tsv`
and `ccdf.tsv`. Linear percentiles are cross-checked using NumPy and SciPy;
inclusive P(T >= t) is checked against the left limit of the Statsmodels
empirical CDF at each distinct duration (2,865 for all ACKs).

## 4. Re-fit Axelar Interval B independently

[fit_interval_b.py](fit_interval_b.py) uses the included
[644 sorted durations](data/interval_b.csv) in seconds. The measured
interval is Ethereum approval time minus Axelar receipt time (UTC).
These are the 644 matched records from 651 transfers. Seven records with
missing receipt timestamps (`rpc_error`) are not used for this fit. The
single column does not contain transaction identifiers or observation order.

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" --entrypoint python analyseibcpfm:figures \
  fit_interval_b.py data/interval_b.csv --out /out/fit
```

Local equivalent:

```sh
python fit_interval_b.py data/interval_b.csv --out artifacts/fit
```

Outputs: `interval_b.csv` (sorted durations only), `mixture.tsv` (parameters
and diagnostics) and `interval_b.png` (2 s density histogram with fitted
curves). Fit unbinned observations by bounded maximum likelihood with
eight L-BFGS-B starts and five free parameters per model. Keep the best
converged solution; order components by location. Short/long counts assign
each observation to the larger posterior probability. Component labels
do not identify a specific network mechanism.

| Two-component model | AIC | BIC | KS statistic | Short / long |
| --- | ---: | ---: | ---: | ---: |
| Gumbel (right) | 5611.026 | 5633.365 | 0.0347 | 346 / 298 |
| Normal | 5613.238 | 5635.576 | 0.0231 | 153 / 491 |

These are re-analysis checks, not significance tests or proof of the
original optimizer settings. Small numerical differences may occur across
platforms. No raw transfer identifiers are written by the fitting script.

## 5. Replot route counts and a separate direct-IBC comparison

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" --entrypoint python analyseibcpfm:figures \
  draw_routes.py --out /out/routes
```

Local equivalent: `python draw_routes.py --out artifacts/routes`.

* `fig5.png` uses the two published counts files in
  [plots_pies](output/osmosis_pfm_trace/plots_pies). The denominator is
  all 2,873 sends, not only the ACKs. The existing "Other" bins are retained.
  The two largest named final destinations are neutron (13.9%) and secret
  (12.1%); the two largest intermediate chains are Noble (51.2%) and
  Cosmos Hub (32.4%).
* `direct_comparison.png` is a **new supplementary comparison**, not Fig. 3.
  [direct_ack_bins.csv](data/direct_ack_bins.csv) contains counts in
  one-second bins [left_s, left_s + 1). Select Osmosis sends from
  2026-06-30 00:00 through 2026-07-16 00:00 UTC (exclusive upper bound).
  Follow each for 24 hours, including the remainder of July 16.
  Identify transfer-port sends in successful transactions with an empty
  packet memo and source/destination channels 0/141 (Cosmos Hub) or
  6994/2 (Celestia). This is an observed exit from Osmosis, not proof of
  the full user route. Do not restrict to top-level transfer messages.
  Match by source and destination channel plus sequence. Use elapsed
  Osmosis header time to an observed ACK, including any error ACK.
  Of 5,806 and 1,234 sends, respectively, 5,806 and 1,233 have an ACK
  within 24 hours. Normalize within those ACKs; no value is imputed for
  the other send. Individual raw records are not included in this file.

## 6. Draw the Axelar figures

Run the two public panels from the sorted seconds column:

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" --entrypoint python analyseibcpfm:figures \
  draw_axelar.py --out /out/b
```

Local equivalent: `python draw_axelar.py --out artifacts/b`. The Q-Q
panel uses the inverse fitted mixture CDF at (rank - 0.5)/644.

For Figs. 7, 8 and the combined four-panel Fig. 9, **use step 8** with
the public paired durations. Do not pair independently sorted columns.
The following alternative is only for checking the original timestamps,
which are not distributed here. Supply a separate `input/axelar.csv`
(not the duration CSV) with the original 651 rows: command_id,
packet_src_channel, packet_dst_channel, packet_sequence, ibc_match_status,
packet_timestamp, axelar_recv_time, approval_time,
contract_call_executed_time and source_to_cce_seconds. The timestamps
are ISO 8601 UTC. The script checks both C samples and the matched B
durations against the public files. The primary Axelar latency distributions,
paired correlations and fits all use the same 644 matched transfers, even
for outcomes observable without the Axelar receipt timestamp.

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/input/axelar.csv:/in.csv:ro" -v "$PWD/artifacts:/out" \
  --entrypoint python analyseibcpfm:figures \
  draw_axelar.py --source /in.csv --out /out/axelar
```

Local equivalent: `python draw_axelar.py --source input/axelar.csv --out artifacts/axelar`.

* A: send to receipt; B: receipt to approval; C: approval to execution.
  For the total, the recorded millisecond value has median 80.7755 s,
  versus 80.7753125 s from subtracting high-resolution timestamps.
  The script checks the difference before using the recorded total.
  The reconstructed bin widths are 0.25, 5, 12 and 10 s respectively.
* Pairwise Pearson and Spearman coefficients for A-B, A-C and B-C
  should be (0.022, 0.032), (0.066, 0.053) and (0.055, 0.039).
* `fits.tsv` reports model diagnostics. B uses step 4. B+C and C use a
  two-component Gaussian EM re-fit initialized from the observed extremes
  and Lloyd clustering, adding 1e-6 to each variance. B and B+C match
  the original Table 9 at printed precision. See step 7 for the distinction
  between the primary and supplementary fits for C.

## 7. Interval C: primary analysis and supplementary sensitivity check

The original 651 transfers comprise 644 matched records and seven with
`ibc_match_status=rpc_error` and no recorded Axelar receipt time. This
flag denotes a measurement gap, not a transfer failure. No receipt times
are imputed. A and B require a receipt timestamp. C uses only Ethereum
Gateway approval and ContractCallExecuted timestamps, available for all
651 transfers. The seven additional C observations are six at 24 s and
one at 48 s. They enter **only supplementary analyses** (C here, C and total in step 8).
This is not a second independent sample or a replacement for the primary
cohort. Outcome and coverage counts retain all eligible records.

[interval_c_counts.csv](data/interval_c_counts.csv) gives exact seconds
and disjoint counts by match availability. Expand `matched_count` for
the primary sample and the sum of both columns for the sensitivity sample.
No transaction identifiers, timestamps or individual links to B are needed.
Rebuild the image from step 1 after updating the repository.

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" --entrypoint python analyseibcpfm:figures \
  draw_axelar.py --interval-c --out /out/c
```

Local equivalent: `python draw_axelar.py --interval-c --out artifacts/c`.
The output directory contains `interval_c.tsv`, primary `fig9c.png` and
`fig9c.pdf`, and separate `supplement_interval_c.png` and
`supplement_interval_c.pdf`. The 12-second display bins are not used
for fitting. Both fits use the same five-parameter model from step 6.

| Role | n | Mean (s) | Median (s) | p99 (s) | AIC | BIC | KS statistic |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Primary: matched only | 644 | 28.602 | 24 | 54.84 | 3717.5 | 3739.8 | 0.5244 |
| Supplement: all observable C | 651 | 28.590 | 24 | 54.00 | 3782.0 | 3804.3 | 0.5241 |

The 651-record re-fit reproduces the original Fig. 9(c) and Table 9 C
diagnostics at their reported precision. This explains the discrepancy
with the matched-only analysis without changing the fitting method.
Do not rank fits using AIC or BIC across different samples. C is highly
discrete; the large descriptive KS distance in both samples indicates
that the continuous approximation is poor. No calibrated KS p-value is
claimed for fitted parameters and tied observations.

## 8. Reproduce the single-hop summaries and Axelar correlations

Use a fresh output directory. Rebuild the image from step 1 if necessary.

```sh
python reproduce_latency.py --out artifacts/latency --references --paper
```

Or with Docker:

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" --entrypoint python analyseibcpfm:figures \
  reproduce_latency.py --out /out/latency --references --paper
```

* Default: `single_hop_summary.csv`, `daily.csv`, `correlations.csv`,
  and two Matplotlib figures (`daily_correlation` and `sensitivity`, PNG/PDF).
* `--references`: add `reassignment.csv` with cyclic shifts and 10,000 shuffles.
* `--paper`: also generate Figs. 7-9, Tables 6-7 and `fits.tsv` from
  the 644 matched transfers. This does not require the raw source file.

The [data notes](data/latency/README.md) explain the two UTC windows,
timeout handling, the difference between daily and transfer-level
correlations, checksums and what is not included.

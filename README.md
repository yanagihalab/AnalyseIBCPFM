# AnalyseIBCPFM

Recompute Osmosis Packet Forward Middleware (PFM) send-to-acknowledgement
times. The Axelar Interval B fit is a **separate analysis**, not a model
fitted to the PFM sample.

| Target | Input | Reproduction status |
| --- | --- | --- |
| Table 3, Osmosis height check | Public PFM CSV | Send-height restriction only, not a reconstruction of historical raw coverage |
| Fig. 4, PFM histograms | Public PFM CSV | Three empirical views, plus a log-log CCDF as a fourth panel |
| Raw PFM event extraction | User-supplied Osmosis blocks and execution results | Offline parser; historical raw JSON not bundled |
| Axelar Interval B mixtures | User-supplied matched-route CSV or 644 durations | Re-fit and diagnostic plot, not the original fitting environment |

These commands cover the analyses listed above, not every figure in the
article. The downloadable PFM data are not single-hop or Axelar inputs.

## 1. Set up the environment

On Linux or macOS with Git and Docker, run these commands in order. Skip
the first two if already in the repository root. Building needs network
access. The actual analysis runs offline, without a node or credentials.

```sh
git clone https://github.com/yanagihalab/AnalyseIBCPFM.git
cd AnalyseIBCPFM
docker build -t analyseibcpfm:repro13 .
mkdir -p artifacts
docker run --rm --network none --entrypoint python analyseibcpfm:repro13 -m unittest -v test_reproduction
```

Expect three tests to pass: public window statistics, a synthetic two-height
trace (including a failed transaction), and rejection of invalid traces.
Use fresh output names on repeat runs. The image includes two public CSV
inputs, scripts and pinned dependencies, not local raw input directories.

Without Docker, use CPython 3.12.16 in a fresh environment:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements.txt
python -m pip check
python -m unittest -v test_reproduction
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
  --entrypoint python analyseibcpfm:repro13 extract_pfm.py \
  --blocks /in/blocks --results /in/results --start 66190052 --end 66191051 \
  --output /out/events.csv
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" analyseibcpfm:repro13 \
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
  -v "$PWD/artifacts:/out" analyseibcpfm:repro13 \
  --window all --figure /out/pfm.png --tables /out/all
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" analyseibcpfm:repro13 \
  --window table3 --figure /out/pfm_table3.png --tables /out/table3
docker run --rm --network none analyseibcpfm:repro13 --window beyond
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

The 300 dpi PNG shows 0-150 s, 0-600 s and 1-1,000 s views (40, 60 and
70 equal-width bins spanning the minimum to maximum **within each view**).
The third uses log counts. The additional panel plots the full selected
ACK sample on log-log axes. Each table directory contains `histogram_bins.tsv`
and `ccdf.tsv`. Linear percentiles are cross-checked using NumPy and SciPy;
inclusive P(T >= t) is checked against the left limit of the Statsmodels
empirical CDF at each distinct duration (2,865 for all ACKs).

## 4. Re-fit Axelar Interval B independently

[fit_interval_b.py](fit_interval_b.py) requires one of the following
**separately supplied** CSV inputs, named `input/axelar.csv` below:

* 651 route records with `command_id`, `packet_src_channel`,
  `packet_dst_channel`, `packet_sequence`, `ibc_match_status`,
  `axelar_recv_time` and `approval_time` (ISO 8601 UTC). Use the 644
  matched rows (`ok`), not the seven `rpc_error` rows without receipt
  times. Interval B is Ethereum approval time minus Axelar receipt time.
* Or a single column named `interval_b_s` with those 644 durations in seconds.

```sh
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/input/axelar.csv:/input.csv:ro" -v "$PWD/artifacts:/out" \
  --entrypoint python analyseibcpfm:repro13 fit_interval_b.py /input.csv --out /out/fit
```

Local equivalent:

```sh
python fit_interval_b.py input/axelar.csv --out artifacts/fit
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

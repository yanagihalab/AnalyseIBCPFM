# AnalyseIBCPFM

Recompute the Osmosis Packet Forward Middleware (PFM) acknowledgement
statistics from the published CSVs and draw the empirical latency distribution.
No RPC, node, credentials or raw blocks are needed for this check.

## Run with Docker

Run these commands from the repository root. Building needs network access;
the analysis runs offline. The image uses a pinned Python base image, installs
the exact dependencies in [requirements.txt](requirements.txt) and runs
`pip check`.

```sh
docker build -t analyseibcpfm:repro-1cca939 .
docker run --rm --network none analyseibcpfm:repro-1cca939
```

To save a 300 dpi PNG as well (Linux or macOS), use an unused output name:

```sh
mkdir -p artifacts
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/artifacts:/out" analyseibcpfm:repro-1cca939 --figure /out/pfm.png
```

The image includes only the check script, its environment and the two CSVs
below. No input files are modified. The script refuses to overwrite a plot.

## Run without Docker

Use CPython 3.12.16 in a fresh virtual environment. The pins describe a
**verified re-run environment** (Linux ARM64), not a reconstruction of
the original collection or fitting environment. Wheels may differ by platform.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python reproduce_pfm.py
```

For a figure, use `.venv/bin/python reproduce_pfm.py --figure pfm.png`.

## Inputs and expected results

The [public snapshot](https://github.com/yanagihalab/AnalyseIBCPFM/tree/1cca939fc8837d4add7b142adfaabb6fea9812d4/output/osmosis_pfm_trace)
covers send heights **52,428,290 through 53,210,245**. The check uses all
published rows, without imposing a different height window.

* [pfm_terminal_status.csv](output/osmosis_pfm_trace/pfm_terminal_status.csv):
  2,873 packets, identified by source port, source channel and sequence.
  Use `delta_seconds` for the 2,868 rows with
  `terminal_event == acknowledge_packet`. Exclude the five pending rows;
  do not impute zero or classify them as timeouts.
* [pfm_completion_time_stats.csv](output/osmosis_pfm_trace/pfm_completion_time_stats.csv):
  reference count and statistics. The historical label `success` denotes an
  observed ACK, not proof of application-level success at the destination.
  Times measure send to acknowledgement on Osmosis.

| Statistic | Expected seconds |
| --- | ---: |
| Median | 25.819743991 |
| Mean | 1012.485076685 |
| 90th percentile | 48.383045006 |
| 99th percentile | 23656.029452577 |

[reproduce_pfm.py](reproduce_pfm.py) exits with a nonzero status if counts,
packet identifiers, positive durations or reference statistics fail validation.
It checks the time statistics to an absolute tolerance of 1e-8 seconds.
It also compares linear percentiles between NumPy and SciPy and checks
the inclusive empirical tail probability `P(T >= t)` against the left limit
of the Statsmodels empirical CDF at all 2,865 distinct durations. At 600 s,
119 of 2,868 observations meet or exceed the threshold.

The optional plot shows three histograms (0-150 s, 0-600 s and 1-1,000 s;
40, 60 and 70 bins over each displayed sample, respectively) and a log-log
empirical CCDF using the **full** ACK sample. Only the third histogram uses
a log count axis.

## Verification boundary

This checks the published PFM table and empirical distribution, not the raw
JSON extraction, other routes or historical parametric fits. SciPy and
Statsmodels are used here for independent numerical checks. Their pinned
versions are not evidence of which versions were used in earlier analyses.
The requirements also include Requests, tqdm and Plotly for existing helper
scripts; those scripts are not part of the offline check.

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

WORKDIR /analysis
ENV PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg MPLCONFIGDIR=/tmp/matplotlib
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check

COPY output/osmosis_pfm_trace/pfm_terminal_status.csv output/osmosis_pfm_trace/pfm_completion_time_stats.csv output/osmosis_pfm_trace/
COPY output/osmosis_pfm_trace/plots_pies/pie_terminal_counts.csv output/osmosis_pfm_trace/plots_pies/pie_intermediate_counts.csv output/osmosis_pfm_trace/plots_pies/
COPY data/direct_ack_bins.csv data/interval_b.csv data/interval_c_counts.csv data/
COPY data/latency/single_hop.csv data/latency/axelar.csv data/latency/
COPY reproduce_latency.py test_latency.py ./
COPY reproduce_pfm.py extract_pfm.py fit_interval_b.py test_reproduction.py draw_routes.py draw_axelar.py ./
USER 65534:65534
ENTRYPOINT ["python", "reproduce_pfm.py"]

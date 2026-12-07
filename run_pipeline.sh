#!/usr/bin/env bash
# Load raw data, build and test dbt models, re-check with pandas, export CSVs.
set -euo pipefail
cd "$(dirname "$0")"
python scripts/load_raw.py
(cd dbt && dbt build --profiles-dir .)
python validation/independent_checks.py
python scripts/export_outputs.py
jupyter nbconvert --to notebook --execute --inplace notebooks/01_cohorts_survival.ipynb
python validation/check_cohorts_survival.py
python scripts/run_ltv_backtest.py      # BG/NBD + Gamma-Gamma backtest and 12-month LTV (MCMC, ~4 min)
python validation/check_ltv_backtest.py
python scripts/cac_payback_grid.py
python validation/check_cac_grid.py

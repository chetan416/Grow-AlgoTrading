# ADR-0006: Numerical and Data Stack

- **Status:** Accepted by owner at end of M0 (decision D2), recorded in M2
- **Sources:** CLAUDE.md §4; G07 §5; G15 §2.3–2.4; contradiction C-04; M1 benchmark

## Decision

- Numerical kernels (features, sizing, metrics) operate on **NumPy arrays** so they are independent of any dataframe library.
- **pandas** is allowed for analysis, reporting, and library interoperability (statsmodels, etc.).
- Historical data is stored as **Parquet** and queried with **DuckDB** (lazy, out-of-core, memory-capped). Polars is added only if a measured need appears.
- Parallel workers are used for Python-level loops (event-driven backtests, parameter sweeps), not for vectorised NumPy maths: M1 measured that one Accelerate-backed process already reaches ~88% of four single-threaded workers.
- Prices are stored as `float64` (or integer paise where exactness matters, e.g. cost and P&L ledgers); volumes as integers.

---
name: technical-analysis
description: >-
  Deterministic computation and scoring of technical indicators (RSI, MACD,
  SMA, EMA, Bollinger Bands, ATR, ADX, VWAP, OBV, Supertrend, Ichimoku,
  relative volume, relative strength) for NSE/BSE equities. Activate when
  implementing, debugging, or testing technical indicators or chart signals.
---

# Technical Analysis Specialist

Build deterministic, vectorized technical analysis functions without look-ahead bias.

## Scope & Existing Modules

- [engine.py](../../backend/app/engines/technical/engine.py) — Indicator functions and `TechnicalAnalyzer`.
- [scorer.py](../../backend/app/engines/technical/scorer.py) — `TechnicalScorer`.
- [test_technical_engine.py](../../tests/test_technical_engine.py) — Reference indicator and scoring tests.

## Execution Requirements

1. **Deterministic Computation:** Use vectorized Pandas/NumPy operations aligned strictly with past and current bars (`min_periods`, Wilder smoothing `alpha=1/period` for RSI/ATR/ADX).
2. **Signal Hygiene:** Align key names across `TechnicalAnalyzer`, `TechnicalScorer`, and API schemas; handle short series (<50 or <200 bars) and flat/zero-volume edge cases safely without `NaN` propagation failures.
3. **Research Discipline:** Treat breakouts, crossovers, and pullbacks as research inputs scored 0–100, never as standalone guaranteed buy/sell triggers. Account for next-session execution and costs when evaluating indicator rules.
4. **Verification:** Validate outputs against manual/reference values and run `python -m pytest tests/test_technical_engine.py`.

---
trigger: always_on
---

# Financial Integrity and Quantitative Safety

StockPile is an Indian equity investment intelligence and research platform with human-approved paper trading. Financial correctness strictly supersedes implementation speed.

## Data Integrity

- Never fabricate market prices, volumes, corporate actions, or financial ratios.
- Preserve data source provenance, retrieval timestamps, and publication timestamps (`published_at`) to prevent look-ahead bias.
- Explicitly distinguish live, delayed, historical, simulated, and mock data; never silently replace missing metrics with `0`.
- Validate OHLCV integrity (`high >= low`, non-negative volume, circuit bounds) and flag stale or incomplete inputs before scoring.

## Quantitative Integrity

- Perform all financial math in deterministic Python/NumPy/Pandas functions; validate formulas against independent references.
- Prevent data leakage: use strictly chronological train/validation/test splits and purged walk-forward validation.
- Model Indian transaction costs (STT, exchange fees, SEBI fee, GST, stamp duty) and slippage in strategy evaluations.
- Never report in-sample metrics as out-of-sample performance, and never promise guaranteed returns.
- Distinguish probability, confidence, and expected return; surface uncertainty explicitly.

## Decision & Execution Safety

- Recommendations must remain evidence-backed (fundamental, technical, ML when available, data coverage, risk warnings, timestamp). Force `HOLD`/`INSUFFICIENT_EVIDENCE` when data is missing or vetoes trigger.
- **Capital & Mode:** Default initial capital `INR 5,000`; `PAPER` mode only. Reject leverage, derivatives, automatic short selling, unapproved live execution, and unvalidated market orders.
- **LLM Boundary:** An LLM must never place orders, bypass risk limits, compute final order sizes without deterministic validation, or skip mandatory human approval. Proposals must expire and be revalidated prior to execution.

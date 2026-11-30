"""
StockPile — Data Validation Module

Validates market data, fundamental data, and trading parameters
to ensure data quality and prevent corrupt inputs from reaching
the analysis engines.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
_IST = ZoneInfo("Asia/Kolkata")


def _coerce_numeric_strict(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Coerce numeric column while flagging Python/NumPy booleans and non-finite (NaN/inf) values."""
    is_bool = series.map(lambda v: isinstance(v, bool | np.bool_))
    cleaned = series.where(~is_bool, np.nan)
    num = pd.to_numeric(cleaned, errors="coerce")
    non_finite = pd.Series(
        [not pd.isna(v) and not np.isfinite(float(v)) for v in num],
        index=series.index,
        dtype=bool,
    )
    bad = is_bool | (series.notna() & num.isna()) | non_finite
    safe_num = num.where(~bad, np.nan)
    return safe_num, bad


@dataclass
class ValidationResult:
    """Result of a data validation check."""
    valid: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    quality_score: float = 100.0  # 0-100
    records_checked: int = 0
    records_valid: int = 0
    records_invalid: int = 0
    details: dict = field(default_factory=dict)


class OHLCVValidator:
    """Validates OHLCV (Open-High-Low-Close-Volume) price data."""

    # Maximum allowed single-day price change (circuit breaker limits in India)
    MAX_DAILY_CHANGE_PCT = 0.20  # 20% (upper circuit)
    MIN_DAILY_CHANGE_PCT = -0.20  # -20% (lower circuit)

    # Reasonable price bounds for Indian equities
    MIN_PRICE = 0.01  # Penny stocks
    MAX_PRICE = 500_000  # ~₹5 lakh (MRF-class)

    def validate(
        self,
        df: pd.DataFrame,
        *,
        require_volume: bool = True,
    ) -> ValidationResult:
        """Validate a DataFrame of OHLCV data.

        Expected columns: date, open, high, low, close, and (when require_volume=True) volume.
        """
        result = ValidationResult()

        # Check required columns
        required = {"date", "open", "high", "low", "close"}
        if require_volume:
            required.add("volume")
        missing = required - set(df.columns)
        if missing:
            result.valid = False
            result.errors.append(f"Missing columns: {missing}")
            return result

        result.records_checked = len(df)

        if len(df) == 0:
            result.valid = False
            result.errors.append("Empty DataFrame")
            return result

        invalid_mask = pd.Series(False, index=df.index)

        # 1. Null checks
        null_cols = ["date", "open", "high", "low", "close"]
        if require_volume:
            null_cols.append("volume")
        null_counts = df[null_cols].isnull().sum()
        for col, count in null_counts.items():
            if count > 0:
                result.errors.append(f"{int(count)} null values in '{col}'")
                invalid_mask |= df[str(col)].isnull()

        # Numeric coercion for OHLC columns (rejects booleans & NaN/Inf)
        numeric_ohlc: dict[str, pd.Series] = {}
        for col in ["open", "high", "low", "close"]:
            num, bad_num = _coerce_numeric_strict(df[col])
            if bad_num.any():
                result.errors.append(f"{int(bad_num.sum())} rows with non-numeric or non-finite {col}")
                invalid_mask |= bad_num
            numeric_ohlc[col] = num

        # 2. OHLC relationship: High >= Low
        bad_hl = (numeric_ohlc["high"] < numeric_ohlc["low"]).fillna(False)
        if bad_hl.any():
            count = int(bad_hl.sum())
            result.errors.append(f"{count} rows where high < low")
            invalid_mask |= bad_hl

        # 3. OHLC relationship: High >= max(Open, Close); Low <= min(Open, Close)
        bad_range = (
            (numeric_ohlc["high"] < numeric_ohlc["open"])
            | (numeric_ohlc["high"] < numeric_ohlc["close"])
            | (numeric_ohlc["low"] > numeric_ohlc["open"])
            | (numeric_ohlc["low"] > numeric_ohlc["close"])
        ).fillna(False)
        if bad_range.any():
            count = int(bad_range.sum())
            result.errors.append(f"{count} rows with OHLC range violations")
            invalid_mask |= bad_range

        # 4. Price bounds
        for col in ["open", "high", "low", "close"]:
            num = numeric_ohlc[col]
            below = (num < self.MIN_PRICE).fillna(False)
            above = (num > self.MAX_PRICE).fillna(False)
            if below.any():
                result.errors.append(
                    f"{int(below.sum())} rows with {col} below ₹{self.MIN_PRICE}"
                )
                invalid_mask |= below
            if above.any():
                result.errors.append(
                    f"{int(above.sum())} rows with {col} above ₹{self.MAX_PRICE}"
                )
                invalid_mask |= above

        # 5. Volume checks
        if "volume" in df.columns:
            vol_num, bad_vol = _coerce_numeric_strict(df["volume"])
            if require_volume and bad_vol.any():
                result.errors.append(
                    f"{int(bad_vol.sum())} rows with non-numeric or non-finite volume"
                )
                invalid_mask |= bad_vol
            elif not require_volume and (df["volume"].notna() & bad_vol).any():
                nonnull_bad = df["volume"].notna() & bad_vol
                result.errors.append(
                    f"{int(nonnull_bad.sum())} rows with non-numeric or non-finite volume"
                )
                invalid_mask |= nonnull_bad

            neg_vol = (vol_num < 0).fillna(False)
            if neg_vol.any():
                result.errors.append(f"{int(neg_vol.sum())} rows with negative volume")
                invalid_mask |= neg_vol

            frac_vol = (vol_num.notna() & (vol_num % 1 != 0)).fillna(False)
            if frac_vol.any():
                result.errors.append(f"{int(frac_vol.sum())} rows with fractional volume")
                invalid_mask |= frac_vol

            zero_vol = (vol_num == 0).fillna(False)
            if zero_vol.any():
                result.warnings.append(
                    f"{int(zero_vol.sum())} rows with zero volume (possible holiday/no trade)"
                )

        # 5b. Optional Stage 1.1 metadata checks (turnover, deliverable %, circuits, suspended flag)
        if "turnover_inr" in df.columns:
            turn_num, bad_turn = _coerce_numeric_strict(df["turnover_inr"])
            bad_t = (df["turnover_inr"].notna() & bad_turn) | (turn_num < 0).fillna(False)
            if bad_t.any():
                result.errors.append(
                    f"{int(bad_t.sum())} rows with invalid or negative turnover_inr"
                )
                invalid_mask |= bad_t

        if "deliverable_pct" in df.columns:
            deliv_num, bad_deliv = _coerce_numeric_strict(df["deliverable_pct"])
            bad_d = (
                (df["deliverable_pct"].notna() & bad_deliv)
                | (deliv_num < 0).fillna(False)
                | (deliv_num > 100).fillna(False)
            )
            if bad_d.any():
                result.errors.append(
                    f"{int(bad_d.sum())} rows with deliverable_pct outside [0, 100]"
                )
                invalid_mask |= bad_d

        upper_num: pd.Series | None = None
        lower_num: pd.Series | None = None
        if "upper_circuit" in df.columns:
            upper_num, bad_uc = _coerce_numeric_strict(df["upper_circuit"])
            bad_u = (df["upper_circuit"].notna() & bad_uc) | (upper_num <= 0).fillna(False)
            if bad_u.any():
                result.errors.append(
                    f"{int(bad_u.sum())} rows with invalid or non-positive upper_circuit"
                )
                invalid_mask |= bad_u

        if "lower_circuit" in df.columns:
            lower_num, bad_lc = _coerce_numeric_strict(df["lower_circuit"])
            bad_l = (df["lower_circuit"].notna() & bad_lc) | (lower_num <= 0).fillna(False)
            if bad_l.any():
                result.errors.append(
                    f"{int(bad_l.sum())} rows with invalid or non-positive lower_circuit"
                )
                invalid_mask |= bad_l

        if upper_num is not None and lower_num is not None:
            inverted_circ = (upper_num.notna() & lower_num.notna() & (upper_num < lower_num)).fillna(False)
            if inverted_circ.any():
                result.errors.append(
                    f"{int(inverted_circ.sum())} rows where upper_circuit < lower_circuit"
                )
                invalid_mask |= inverted_circ

        if "is_suspended" in df.columns:
            bad_susp = pd.Series(
                [
                    not pd.isna(v) and not isinstance(v, bool | np.bool_)
                    for v in df["is_suspended"]
                ],
                index=df.index,
                dtype=bool,
            )
            if bad_susp.any():
                result.errors.append(
                    f"{int(bad_susp.sum())} rows with non-boolean is_suspended flag"
                )
                invalid_mask |= bad_susp

        # 6. Excessive daily returns
        if len(df) > 1:
            returns = numeric_ohlc["close"].pct_change(fill_method=None)
            extreme_up = (returns > self.MAX_DAILY_CHANGE_PCT).fillna(False)
            extreme_down = (returns < self.MIN_DAILY_CHANGE_PCT).fillna(False)
            if extreme_up.any():
                result.warnings.append(
                    f"{int(extreme_up.sum())} rows with >{self.MAX_DAILY_CHANGE_PCT*100:.0f}% daily gain"
                )
            if extreme_down.any():
                result.warnings.append(
                    f"{int(extreme_down.sum())} rows with <{self.MIN_DAILY_CHANGE_PCT*100:.0f}% daily loss"
                )

        # 7. Duplicate dates
        dup_dates = df["date"].duplicated(keep="first") & df["date"].notna()
        if dup_dates.any():
            result.errors.append(f"{int(dup_dates.sum())} duplicate dates found")
            invalid_mask |= dup_dates

        # 8. Date ordering
        dates = pd.to_datetime(df["date"], errors="coerce")
        bad_dates = df["date"].notna() & dates.isna()
        if bad_dates.any():
            result.errors.append(f"{int(bad_dates.sum())} rows with invalid dates")
            invalid_mask |= bad_dates

        valid_dates = dates.dropna()
        if not valid_dates.is_monotonic_increasing:
            result.warnings.append("Dates are not in ascending order")

        # 9. Large gaps (more than 10 trading days)
        if len(valid_dates) > 1:
            gaps = valid_dates.diff().dt.days
            large_gaps = gaps[gaps > 14]
            if len(large_gaps) > 0:
                result.warnings.append(
                    f"{len(large_gaps)} gaps > 14 calendar days detected"
                )

        # Compute quality score
        result.records_invalid = int(invalid_mask.sum())
        result.records_valid = int(result.records_checked - result.records_invalid)
        result.valid = result.records_invalid == 0 and len(result.errors) == 0

        if result.records_checked > 0:
            validity_pct = (result.records_valid / result.records_checked) * 100
            warning_penalty = min(len(result.warnings) * 2, 20)
            result.quality_score = max(0, validity_pct - warning_penalty)

        return result


class FundamentalValidator:
    """Validates fundamental financial data."""

    # Reasonable bounds for Indian equities
    BOUNDS = {
        "pe_ratio": (-100, 500),
        "pb_ratio": (-10, 100),
        "roe": (-100, 200),
        "roce": (-100, 200),
        "debt_to_equity": (-5, 50),
        "operating_margin": (-100, 100),
        "eps": (-1000, 50000),
        "dividend_yield": (0, 30),
        "current_ratio": (0, 50),
        "interest_coverage": (-50, 500),
        "promoter_holding_pct": (0, 100),
        "promoter_pledge_pct": (0, 100),
    }

    def validate(self, data: dict, symbol: str = "") -> ValidationResult:
        """Validate fundamental data for a single company (preserving genuine zeros)."""
        result = ValidationResult(records_checked=1)

        if not data:
            result.valid = False
            result.errors.append("Empty fundamental data")
            return result

        # Check key metrics exist (0.0 is present, None is missing)
        critical_keys = ["pe_ratio", "roe", "eps", "revenue", "net_profit", "total_assets"]
        present = sum(1 for k in critical_keys if data.get(k) is not None)
        if present == 0:
            result.errors.append("No critical metrics available (P/E, ROE, EPS, revenue, net_profit, total_assets)")

        numeric_fields = {
            *self.BOUNDS.keys(),
            "revenue",
            "gross_profit",
            "operating_profit",
            "net_profit",
            "book_value",
            "free_cash_flow",
            "total_assets",
            "current_assets",
            "current_liabilities",
            "long_term_debt",
            "total_liabilities",
            "retained_earnings",
            "operating_cash_flow",
            "shares_outstanding",
        }
        numeric_vals: dict[str, float] = {}
        for key in numeric_fields:
            val = data.get(key)
            if val is None:
                continue
            if isinstance(val, bool | np.bool_):
                result.errors.append(f"{key}: boolean value not permitted")
                continue
            if isinstance(val, int | float | Decimal | np.integer | np.floating):
                fval = float(val)
                if not math.isfinite(fval):
                    result.errors.append(f"{key}: non-finite value '{val}'")
                    continue
                numeric_vals[key] = fval
            else:
                result.warnings.append(f"{key}: non-numeric value '{val}'")

        # Validate bounds
        for key, (lo, hi) in self.BOUNDS.items():
            bound_val = numeric_vals.get(key)
            if bound_val is None:
                continue
            if bound_val < lo or bound_val > hi:
                result.warnings.append(
                    f"{key}={data[key]} outside expected range [{lo}, {hi}]"
                )

        # Balance-sheet non-negativity & shares checks
        for nonneg_key in (
            "total_assets",
            "current_assets",
            "current_liabilities",
            "long_term_debt",
            "total_liabilities",
        ):
            v = numeric_vals.get(nonneg_key)
            if v is not None and v < 0:
                result.errors.append(f"{nonneg_key} cannot be negative (got {data[nonneg_key]})")
        shares_val = numeric_vals.get("shares_outstanding")
        if shares_val is not None and shares_val <= 0:
            result.errors.append(f"shares_outstanding must be positive (got {data['shares_outstanding']})")

        # Filing lineage validation when present
        rev_raw = data.get("filing_revision")
        if rev_raw is not None:
            if isinstance(rev_raw, bool | np.bool_) or not isinstance(rev_raw, int) or rev_raw < 1:
                result.errors.append(f"filing_revision must be an integer >= 1 (got {rev_raw!r})")
            elif rev_raw == 1 and bool(data.get("is_restated", False)):
                result.errors.append("filing_revision=1 cannot have is_restated=True")

        fq_raw = data.get("fiscal_quarter")
        if fq_raw is not None:
            if isinstance(fq_raw, bool | np.bool_) or not isinstance(fq_raw, int) or fq_raw not in (1, 2, 3, 4):
                result.errors.append(f"fiscal_quarter must be 1..4 or None (got {fq_raw!r})")

        pe_date_raw = data.get("period_end_date")
        pub_raw = data.get("published_at")
        pe_date: date | None = None
        if pe_date_raw is not None:
            if isinstance(pe_date_raw, datetime):
                result.errors.append("period_end_date must be a calendar date, not datetime")
            elif isinstance(pe_date_raw, date):
                pe_date = pe_date_raw
            elif isinstance(pe_date_raw, str):
                try:
                    pe_date = date.fromisoformat(pe_date_raw.strip())
                except ValueError:
                    result.errors.append(f"invalid period_end_date: {pe_date_raw!r}")
            else:
                result.errors.append(f"invalid period_end_date type: {type(pe_date_raw).__name__}")

        if pub_raw is not None:
            pub_dt: datetime | None = None
            if isinstance(pub_raw, datetime):
                pub_dt = pub_raw
            elif isinstance(pub_raw, str):
                try:
                    pub_dt = datetime.fromisoformat(pub_raw.strip().replace("Z", "+00:00"))
                except ValueError:
                    result.errors.append(f"invalid published_at timestamp: {pub_raw!r}")
            else:
                result.errors.append(f"published_at must be a timezone-aware datetime, got {type(pub_raw).__name__}")
            if pub_dt is not None:
                if pub_dt.tzinfo is None:
                    result.errors.append("published_at must be timezone-aware (IST or UTC)")
                elif pe_date is not None and pub_dt.astimezone(_IST).date() < pe_date:
                    result.errors.append(
                        f"published_at ({pub_dt.astimezone(_IST).date()}) precedes period_end_date ({pe_date})"
                    )

        # Cross-checks
        roe = numeric_vals.get("roe")
        de = numeric_vals.get("debt_to_equity")
        if roe is not None and de is not None:
            if roe > 50 and de > 3:
                result.warnings.append(
                    f"Very high ROE ({roe}%) with high leverage (D/E={de}): "
                    "returns may be debt-driven"
                )

        promoter_hold = numeric_vals.get("promoter_holding_pct")
        promoter_pledge = numeric_vals.get("promoter_pledge_pct")
        if promoter_hold is not None and promoter_pledge is not None:
            if promoter_pledge > 50:
                result.warnings.append(
                    f"Extreme promoter pledge: {promoter_pledge}% of holdings"
                )

        result.records_valid = 1 if len(result.errors) == 0 else 0
        result.records_invalid = 1 - result.records_valid
        result.valid = len(result.errors) == 0

        # Quality score
        total_metrics = len(self.BOUNDS)
        available = sum(1 for k in self.BOUNDS if data.get(k) is not None)
        coverage = (available / total_metrics) * 100
        warning_penalty = min(len(result.warnings) * 5, 30)
        result.quality_score = max(0, coverage - warning_penalty)

        return result


class TradeValidator:
    """Validates trade parameters before execution."""

    def validate_trade(
        self,
        side: str,
        quantity: int,
        price: float,
        portfolio_value: float,
        cash_available: float,
        max_position_pct: float = 20.0,
        min_cash_reserve_pct: float = 10.0,
    ) -> ValidationResult:
        """Validate trade parameters."""
        result = ValidationResult(records_checked=1)

        # Side
        if side not in ("BUY", "SELL"):
            result.errors.append(f"Invalid side: {side}")

        # Quantity
        if quantity <= 0:
            result.errors.append(f"Quantity must be positive: {quantity}")

        # Price
        if price <= 0:
            result.errors.append(f"Price must be positive: ₹{price}")

        trade_value = quantity * price

        if side == "BUY":
            # Enough cash?
            if trade_value > cash_available:
                result.errors.append(
                    f"Trade value ₹{trade_value:.0f} exceeds cash ₹{cash_available:.0f}"
                )

            # Cash reserve
            remaining_cash = cash_available - trade_value
            reserve_pct = (remaining_cash / portfolio_value) * 100
            if reserve_pct < min_cash_reserve_pct:
                result.warnings.append(
                    f"Cash reserve would drop to {reserve_pct:.1f}% "
                    f"(minimum: {min_cash_reserve_pct}%)"
                )

            # Position sizing
            position_pct = (trade_value / portfolio_value) * 100
            if position_pct > max_position_pct:
                result.errors.append(
                    f"Position {position_pct:.1f}% exceeds max {max_position_pct}%"
                )

        result.records_valid = 1 if len(result.errors) == 0 else 0
        result.records_invalid = 1 - result.records_valid
        result.valid = len(result.errors) == 0
        result.quality_score = 100 if result.valid else 0

        return result

"""
ArthNex AI — Data Validation Module

Validates market data, fundamental data, and trading parameters
to ensure data quality and prevent corrupt inputs from reaching
the analysis engines.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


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

    def validate(self, df: pd.DataFrame) -> ValidationResult:
        """Validate a DataFrame of OHLCV data.

        Expected columns: date, open, high, low, close, volume
        """
        result = ValidationResult()

        # Check required columns
        required = {"date", "open", "high", "low", "close", "volume"}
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
        null_counts = df[["open", "high", "low", "close", "volume"]].isnull().sum()
        for col, count in null_counts.items():
            if count > 0:
                result.warnings.append(f"{count} null values in '{col}'")
                invalid_mask |= df[str(col)].isnull()

        # 2. OHLC relationship: High >= Low
        bad_hl = df["high"] < df["low"]
        if bad_hl.any():
            count = bad_hl.sum()
            result.errors.append(f"{count} rows where high < low")
            invalid_mask |= bad_hl

        # 3. OHLC relationship: High >= Open, Close; Low <= Open, Close
        bad_range = (df["high"] < df["open"]) | (df["high"] < df["close"])
        bad_range |= (df["low"] > df["open"]) | (df["low"] > df["close"])
        if bad_range.any():
            count = bad_range.sum()
            result.warnings.append(f"{count} rows with OHLC range violations")

        # 4. Price bounds
        for col in ["open", "high", "low", "close"]:
            below = df[col] < self.MIN_PRICE
            above = df[col] > self.MAX_PRICE
            if below.any():
                result.warnings.append(f"{below.sum()} rows with {col} below ₹{self.MIN_PRICE}")
            if above.any():
                result.warnings.append(f"{above.sum()} rows with {col} above ₹{self.MAX_PRICE}")
                invalid_mask |= above

        # 5. Volume checks
        neg_vol = df["volume"] < 0
        if neg_vol.any():
            result.errors.append(f"{neg_vol.sum()} rows with negative volume")
            invalid_mask |= neg_vol

        zero_vol = df["volume"] == 0
        if zero_vol.any():
            result.warnings.append(f"{zero_vol.sum()} rows with zero volume (possible holiday/no trade)")

        # 6. Excessive daily returns
        if len(df) > 1:
            returns = df["close"].pct_change()
            extreme_up = returns > self.MAX_DAILY_CHANGE_PCT
            extreme_down = returns < self.MIN_DAILY_CHANGE_PCT
            if extreme_up.any():
                result.warnings.append(
                    f"{extreme_up.sum()} rows with >{self.MAX_DAILY_CHANGE_PCT*100:.0f}% daily gain"
                )
            if extreme_down.any():
                result.warnings.append(
                    f"{extreme_down.sum()} rows with <{self.MIN_DAILY_CHANGE_PCT*100:.0f}% daily loss"
                )

        # 7. Duplicate dates
        dup_dates = df["date"].duplicated()
        if dup_dates.any():
            result.errors.append(f"{dup_dates.sum()} duplicate dates found")
            invalid_mask |= dup_dates

        # 8. Date ordering
        dates = pd.to_datetime(df["date"])
        if not dates.is_monotonic_increasing:
            result.warnings.append("Dates are not in ascending order")

        # 9. Large gaps (more than 10 trading days)
        if len(dates) > 1:
            gaps = dates.diff().dt.days
            large_gaps = gaps[gaps > 14]
            if len(large_gaps) > 0:
                result.warnings.append(
                    f"{len(large_gaps)} gaps > 14 calendar days detected"
                )

        # Compute quality score
        result.records_invalid = invalid_mask.sum()
        result.records_valid = result.records_checked - result.records_invalid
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
        """Validate fundamental data for a single company."""
        result = ValidationResult(records_checked=1)

        if not data:
            result.valid = False
            result.errors.append("Empty fundamental data")
            return result

        # Check key metrics exist
        critical_keys = ["pe_ratio", "roe", "eps"]
        present = sum(1 for k in critical_keys if data.get(k) is not None)
        if present == 0:
            result.errors.append("No critical metrics available (P/E, ROE, EPS)")

        # Validate bounds
        for key, (lo, hi) in self.BOUNDS.items():
            val = data.get(key)
            if val is None:
                continue
            if not isinstance(val, (int, float)):
                result.warnings.append(f"{key}: non-numeric value '{val}'")
                continue
            if val < lo or val > hi:
                result.warnings.append(
                    f"{key}={val} outside expected range [{lo}, {hi}]"
                )

        # Cross-checks
        roe = data.get("roe")
        de = data.get("debt_to_equity")
        if roe is not None and de is not None:
            if roe > 50 and de > 3:
                result.warnings.append(
                    f"Very high ROE ({roe}%) with high leverage (D/E={de}): "
                    "returns may be debt-driven"
                )

        promoter_hold = data.get("promoter_holding_pct")
        promoter_pledge = data.get("promoter_pledge_pct")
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

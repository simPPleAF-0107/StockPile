"""
ArthNex AI — Test Suite: Risk Engine, Trading Costs, Position Sizing & Validation
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.app.portfolio.manager import IndianTradingCosts, PositionSizer, PaperBroker, BacktestMetrics
from backend.app.data.validation.validators import (
    OHLCVValidator,
    FundamentalValidator,
    TradeValidator,
)


# ═══════════════════════════════════════════════════════════════════
# Indian Trading Costs
# ═══════════════════════════════════════════════════════════════════

class TestIndianTradingCosts:
    def test_buy_costs_positive(self):
        costs = IndianTradingCosts()
        result = costs.compute_buy(price=500.0, quantity=100)
        assert result.total > 0
        assert result.stamp_duty > 0

    def test_sell_costs_include_stt(self):
        costs = IndianTradingCosts()
        result = costs.compute_sell(price=500.0, quantity=100)
        assert result.stt > 0
        assert result.total > result.stt

    def test_buy_no_stt(self):
        """Buy delivery should have no STT charge."""
        costs = IndianTradingCosts()
        result = costs.compute_buy(price=500.0, quantity=100)
        assert result.stt == 0

    def test_sell_no_stamp_duty(self):
        """Sell delivery should have no stamp duty."""
        costs = IndianTradingCosts()
        result = costs.compute_sell(price=500.0, quantity=100)
        assert result.stamp_duty == 0

    def test_zero_quantity(self):
        costs = IndianTradingCosts()
        result = costs.compute_buy(price=500.0, quantity=0)
        # Turnover is 0, but flat brokerage still applies
        assert result.total >= 0

    def test_gst_calculation(self):
        costs = IndianTradingCosts()
        result = costs.compute_buy(price=500.0, quantity=100)
        assert result.gst > 0
        # GST is 18% of (brokerage + exchange_charges + sebi_fee)
        taxable = result.brokerage + result.exchange_charges + result.sebi_fee
        expected_gst = taxable * 0.18
        assert abs(result.gst - expected_gst) < 0.01

    def test_round_trip_cost(self):
        costs = IndianTradingCosts()
        rt = costs.round_trip_cost(price=500.0, quantity=100)
        assert rt > 0
        buy = costs.compute_buy(500.0, 100)
        sell = costs.compute_sell(500.0, 100)
        assert abs(rt - (buy.total + sell.total)) < 0.01

    def test_round_trip_pct(self):
        costs = IndianTradingCosts()
        pct = costs.round_trip_pct(price=500.0, quantity=100)
        assert 0 < pct < 0.05  # Should be small

    def test_as_dict(self):
        costs = IndianTradingCosts()
        result = costs.compute_buy(price=500.0, quantity=100)
        d = result.as_dict()
        assert "brokerage" in d
        assert "stt" in d
        assert "total" in d


# ═══════════════════════════════════════════════════════════════════
# Position Sizer
# ═══════════════════════════════════════════════════════════════════

class TestPositionSizer:
    def test_fixed_fractional(self):
        sizer = PositionSizer()
        result = sizer.fixed_fractional(
            capital=100_000,
            entry_price=500,
            stop_loss=480,
            cash_available=100_000,
        )
        assert result["approved"] is True
        assert result["quantity"] > 0

    def test_fixed_fractional_no_risk(self):
        """Stop loss equals entry — zero risk per share → reject."""
        sizer = PositionSizer()
        result = sizer.fixed_fractional(
            capital=100_000,
            entry_price=500,
            stop_loss=500,
            cash_available=100_000,
        )
        assert result["approved"] is False

    def test_fixed_fractional_insufficient_cash(self):
        sizer = PositionSizer()
        result = sizer.fixed_fractional(
            capital=100_000,
            entry_price=5000,
            stop_loss=4900,
            cash_available=100,  # Only ₹100 cash
        )
        # Quantity should be constrained by cash
        assert result["quantity"] == 0 or result["approved"] is False

    def test_volatility_based(self):
        sizer = PositionSizer()
        result = sizer.volatility_based(
            capital=100_000,
            entry_price=500,
            atr=15.0,
            cash_available=100_000,
            atr_multiplier=2.0,
        )
        assert result["approved"] is True
        assert result["quantity"] > 0

    def test_volatility_based_zero_atr(self):
        sizer = PositionSizer()
        result = sizer.volatility_based(
            capital=100_000,
            entry_price=500,
            atr=0,
            cash_available=100_000,
        )
        assert result["approved"] is False


# ═══════════════════════════════════════════════════════════════════
# Paper Broker
# ═══════════════════════════════════════════════════════════════════

class TestPaperBroker:
    def test_buy_execution(self):
        broker = PaperBroker()
        order = broker.execute_buy("RELIANCE", quantity=10, market_price=2500)
        assert order["status"] == "FILLED"
        assert order["side"] == "BUY"
        assert order["fill_price"] >= 2500  # Slippage adds to price
        assert order["total_cost"] > 0

    def test_sell_execution(self):
        broker = PaperBroker()
        order = broker.execute_sell("TCS", quantity=5, market_price=3500)
        assert order["status"] == "FILLED"
        assert order["side"] == "SELL"
        assert order["fill_price"] <= 3500  # Slippage reduces fill price
        assert order["net_proceeds"] > 0

    def test_order_history(self):
        broker = PaperBroker()
        broker.execute_buy("INFY", 10, 1500)
        broker.execute_sell("INFY", 10, 1600)
        assert len(broker.order_history) == 2


# ═══════════════════════════════════════════════════════════════════
# Backtest Metrics
# ═══════════════════════════════════════════════════════════════════

class TestBacktestMetrics:
    def test_cagr(self):
        metrics = BacktestMetrics()
        # 100 → 200 in 3 years
        result = metrics.cagr([100, 120, 160, 200], 3)
        assert result == pytest.approx(0.2599, abs=0.01)

    def test_sharpe_ratio(self):
        metrics = BacktestMetrics()
        returns = np.random.normal(0.001, 0.02, 252)
        sr = metrics.sharpe_ratio(returns)
        assert isinstance(sr, float)

    def test_max_drawdown(self):
        nav = np.array([100, 110, 105, 90, 95, 100, 115])
        dd = BacktestMetrics.max_drawdown(nav)
        assert dd < 0  # Drawdown is negative
        assert dd == pytest.approx((90 - 110) / 110, abs=0.01)

    def test_win_rate(self):
        assert BacktestMetrics.win_rate([100, -50, 200, -30, 150]) == pytest.approx(0.6)
        assert BacktestMetrics.win_rate([]) == 0.0

    def test_profit_factor(self):
        pf = BacktestMetrics.profit_factor([100, -50, 200, -30, 150])
        assert pf == pytest.approx((100 + 200 + 150) / (50 + 30), abs=0.1)


# ═══════════════════════════════════════════════════════════════════
# Data Validators
# ═══════════════════════════════════════════════════════════════════

class TestOHLCVValidator:
    def test_valid_data(self):
        rng = np.random.default_rng(42)
        df = pd.DataFrame({
            "date": pd.date_range("2024-01-01", periods=50, freq="B"),
            "open": rng.uniform(100, 110, 50),
            "high": rng.uniform(110, 120, 50),
            "low": rng.uniform(90, 100, 50),
            "close": rng.uniform(100, 110, 50),
            "volume": rng.integers(100000, 1000000, 50),
        })
        df["high"] = df[["open", "high", "close"]].max(axis=1) + 1
        df["low"] = df[["open", "low", "close"]].min(axis=1) - 1

        validator = OHLCVValidator()
        result = validator.validate(df)
        assert result.valid is True
        assert result.records_checked == 50
        assert result.quality_score > 50

    def test_empty_dataframe(self):
        df = pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
        validator = OHLCVValidator()
        result = validator.validate(df)
        assert result.valid is False

    def test_missing_columns(self):
        df = pd.DataFrame({"date": [], "open": [], "close": []})
        validator = OHLCVValidator()
        result = validator.validate(df)
        assert result.valid is False
        assert any("Missing columns" in e for e in result.errors)

    def test_negative_volume(self):
        df = pd.DataFrame({
            "date": pd.date_range("2024-01-01", periods=5, freq="B"),
            "open": [100.0] * 5,
            "high": [110.0] * 5,
            "low": [90.0] * 5,
            "close": [105.0] * 5,
            "volume": [1000, -1, 2000, 3000, 4000],
        })
        validator = OHLCVValidator()
        result = validator.validate(df)
        assert any("negative volume" in e for e in result.errors)


class TestFundamentalValidator:
    def test_valid_data(self):
        data = {
            "pe_ratio": 20.0,
            "roe": 18.0,
            "eps": 45.0,
            "debt_to_equity": 0.5,
        }
        validator = FundamentalValidator()
        result = validator.validate(data)
        assert result.valid is True

    def test_empty_data(self):
        validator = FundamentalValidator()
        result = validator.validate({})
        assert len(result.errors) > 0

    def test_out_of_bounds(self):
        data = {"pe_ratio": 1000}
        validator = FundamentalValidator()
        result = validator.validate(data)
        assert len(result.warnings) > 0


class TestTradeValidator:
    def test_valid_buy(self):
        validator = TradeValidator()
        result = validator.validate_trade(
            side="BUY",
            quantity=10,
            price=100.0,
            portfolio_value=10000.0,
            cash_available=5000.0,
        )
        assert result.valid is True

    def test_insufficient_cash(self):
        validator = TradeValidator()
        result = validator.validate_trade(
            side="BUY",
            quantity=100,
            price=100.0,
            portfolio_value=10000.0,
            cash_available=500.0,
        )
        assert result.valid is False
        assert any("exceeds cash" in e for e in result.errors)

    def test_exceeds_position_limit(self):
        validator = TradeValidator()
        result = validator.validate_trade(
            side="BUY",
            quantity=50,
            price=100.0,
            portfolio_value=10000.0,
            cash_available=10000.0,
            max_position_pct=20.0,
        )
        assert result.valid is False
        assert any("exceeds max" in e for e in result.errors)

    def test_invalid_side(self):
        validator = TradeValidator()
        result = validator.validate_trade(
            side="SHORT",
            quantity=10,
            price=100.0,
            portfolio_value=10000.0,
            cash_available=5000.0,
        )
        assert result.valid is False

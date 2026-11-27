"""
ArthNex AI — Test Suite: Risk Engine, Trading Costs, Position Sizing & Validation
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backend.app.data.validation.validators import (
    FundamentalValidator,
    OHLCVValidator,
    TradeValidator,
)
from backend.app.engines.risk.engine import RiskEngine
from backend.app.portfolio.manager import (
    BacktestMetrics,
    IndianTradingCosts,
    PaperBroker,
    PositionSizer,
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


# ═══════════════════════════════════════════════════════════════════
# Risk Engine (Stage 0.3)
# ═══════════════════════════════════════════════════════════════════

class TestRiskEngine:
    def test_init_preserves_zero_overrides(self):
        engine = RiskEngine(max_risk_per_position_pct=0.0, min_cash_reserve_pct=0.0)
        assert engine.max_risk_per_position == 0.0
        assert engine.min_cash_reserve == 0.0

    def test_validate_trade_all_hard_gates(self):
        engine = RiskEngine()
        # Valid ₹5,000 paper trade: 10 shares @ ₹100, stop ₹97.5 => 0.5% risk, 20% alloc
        ok = engine.validate_trade(
            portfolio_value=5000.0,
            cash_balance=5000.0,
            entry_price=100.0,
            stop_loss=97.5,
            quantity=10,
            sector="IT",
            avg_daily_volume=50_000,
        )
        assert ok.passed is True

        # Gate 0: non-positive / invalid numeric boundaries
        assert not engine.validate_trade(0.0, 5000.0, 100.0, 95.0, 10, avg_daily_volume=50_000).passed
        assert not engine.validate_trade(5000.0, 5000.0, 100.0, 0.0, 10, avg_daily_volume=50_000).passed
        assert not engine.validate_trade(5000.0, 5000.0, 100.0, 105.0, 10, avg_daily_volume=50_000).passed
        assert not engine.validate_trade(5000.0, 5000.0, 100.0, 98.0, 0, avg_daily_volume=50_000).passed

        # Gate 1: suspended
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, 97.5, 10, is_suspended=True, avg_daily_volume=50_000
        ).passed

        # Gate 2: stale data
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, 97.5, 10, data_age_days=3, avg_daily_volume=50_000
        ).passed

        # Gate 3: position risk > 0.5% or missing stop_loss
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, 97.0, 10, avg_daily_volume=50_000
        ).passed
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, None, 10, avg_daily_volume=50_000
        ).passed

        # Gate 4: stock cap > 20%
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, 97.5, 10, current_stock_allocation=500.0, avg_daily_volume=50_000
        ).passed

        # Gate 5: sector cap > 35%
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, 97.5, 10, sector="IT", current_sector_exposure=1000.0, avg_daily_volume=50_000
        ).passed

        # Gate 6: drawdown > 5%
        assert not engine.validate_trade(
            5000.0, 5000.0, 100.0, 97.5, 10, current_drawdown=-0.06, avg_daily_volume=50_000
        ).passed

        # Gate 7: cash reserve 10%
        assert not engine.validate_trade(
            5000.0, 1400.0, 100.0, 97.5, 10, avg_daily_volume=50_000
        ).passed

        # Gate 8: liquidity fail-closed on 0, None, or < 10_000
        assert not engine.validate_trade(5000.0, 5000.0, 100.0, 97.5, 10, avg_daily_volume=0).passed
        assert not engine.validate_trade(5000.0, 5000.0, 100.0, 97.5, 10, avg_daily_volume=None).passed
        assert not engine.validate_trade(5000.0, 5000.0, 100.0, 97.5, 10, avg_daily_volume=9999).passed

        # Volume participation warning > 1% of ADV
        adv_warn = engine.validate_trade(
            5000.0, 5000.0, 5.0, 4.9, 150, avg_daily_volume=10_000
        )
        assert adv_warn.passed is True
        assert any("1%" in w for w in adv_warn.warnings)

    def test_empty_holdings_preserves_explicit_cash_balance(self):
        report = RiskEngine().compute_portfolio_risk([], cash_balance=5000.0)
        assert report.portfolio_value == 5000.0
        assert report.cash == 5000.0
        assert report.invested == 0.0
        assert report.concentration["num_holdings"] == 0

    def test_compute_portfolio_risk_aligned_by_id_and_known_metrics(self):
        holdings = [
            {"instrument_id": 1, "quantity": 10, "current_price": 200.0, "sector": "IT"},
            {"instrument_id": 2, "quantity": 10, "current_price": 100.0, "sector": "Banking"},
        ]
        r1 = [-0.10, 0.05, 0.05, -0.10, 0.05] * 4
        r2 = [0.05, -0.05, 0.05, 0.00, -0.05] * 4
        # Deliberately order columns [2, 1] opposite to holdings [1, 2]
        returns_df = pd.DataFrame({2: r2, 1: r1})
        bench = pd.Series(r1)

        report = RiskEngine().compute_portfolio_risk(
            holdings,
            returns_df=returns_df,
            benchmark_returns=bench,
            cash_balance=2000.0,
        )
        assert report.portfolio_value == 5000.0
        assert report.cash == 2000.0
        assert report.invested == 3000.0
        assert report.portfolio_volatility == pytest.approx(0.4321, abs=1e-4)
        assert report.var_95 == pytest.approx(-200.0, abs=0.01)
        assert report.cvar_95 == pytest.approx(-200.0, abs=0.01)
        assert report.sharpe_ratio == pytest.approx(-2.47, abs=0.01)
        assert report.sortino_ratio == pytest.approx(-2.99, abs=0.01)
        assert report.max_drawdown == pytest.approx(-0.1008, abs=1e-4)
        assert report.current_drawdown == pytest.approx(-0.0918, abs=1e-4)
        assert report.beta_vs_nifty is not None
        assert any("0% yield" in w or "zero" in w.lower() for w in report.warnings)

    def test_identical_loss_sortino_non_none(self):
        holdings = [{"instrument_id": 1, "quantity": 50, "current_price": 100.0, "sector": "IT"}]
        returns_df = pd.DataFrame({1: [0.002] * 18 + [-0.010] * 2})
        report = RiskEngine().compute_portfolio_risk(holdings, returns_df=returns_df, cash_balance=0.0)
        assert report.sortino_ratio == pytest.approx(2.76, abs=0.01)

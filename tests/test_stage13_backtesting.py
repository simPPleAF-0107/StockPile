"""
StockPile — Phase 1 Stage 1.3 Workstream 3 Core Backtesting Engine Tests

Validates chronological next-open execution, zero look-ahead isolation,
historical eligibility & index membership, PIT fundamentals, causal circuit/ADV
gates, versioned Indian Decimal trading costs & slippage, T+1 settlement,
FIFO lot accounting, corporate-action replay (splits, fractional cash-in-lieu,
dividend receivables, fail-closed RIGHTS/MERGER & unresolved delistings),
RiskEngine metric parity, deterministic replay, and DB loader integration.
All fixtures are synthetic and explicitly labelled as such.
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.backtesting import (
    BacktestConfig,
    BacktestEngine,
    BacktestStrategy,
    BatchProvenance,
    CorporateActionEvent,
    CostConfig,
    CostSchedule,
    EquityPointRecord,
    ExitReason,
    FundamentalRecord,
    HistoricalDataset,
    IndexBar,
    IndexMembershipInterval,
    InstrumentMeta,
    MomentumTopNStrategy,
    OrderRejectReason,
    PointInTimeMarketView,
    PortfolioLedger,
    PriceBar,
    RunStatus,
    SignalIntent,
    SlippageConfig,
    UniverseSpec,
    compute_backtest_metrics,
    load_historical_dataset_from_db,
    resolve_trading_sessions,
)
from backend.app.backtesting.data_loader import _derive_dataset_provenance
from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    ListingStatus,
)
from backend.app.database.models.market_data import (
    CorporateAction,
    CorporateActionType,
    MarketIndex,
    MarketPrice,
)
from backend.app.engines.risk.engine import RiskEngine
from backend.app.portfolio.manager import IndianTradingCosts, PaperBroker

_IST = ZoneInfo("Asia/Kolkata")
_CAL = IndianMarketCalendar()


def _trading_days(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_bar(
    iid: int,
    d: date,
    open_px: float | str,
    close_px: float | str,
    *,
    high_px: float | str | None = None,
    low_px: float | str | None = None,
    volume: int = 50_000,
    upper_circuit: float | str | None = None,
    lower_circuit: float | str | None = None,
    is_suspended: bool = False,
) -> PriceBar:
    o = Decimal(str(open_px))
    c = Decimal(str(close_px))
    h = Decimal(str(high_px)) if high_px is not None else max(o, c) + Decimal("2")
    lo = Decimal(str(low_px)) if low_px is not None else max(Decimal("0.05"), min(o, c) - Decimal("2"))
    return PriceBar(
        instrument_id=iid,
        trading_date=d,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=volume,
        upper_circuit=Decimal(str(upper_circuit)) if upper_circuit is not None else None,
        lower_circuit=Decimal(str(lower_circuit)) if lower_circuit is not None else None,
        is_suspended=is_suspended,
        is_synthetic=True,
        source="synthetic_stage13_test",
    )


def _make_dataset(
    *,
    instruments: dict[int, InstrumentMeta],
    bars_by_instrument: dict[int, dict[date, PriceBar]],
    actions_by_instrument: dict[int, list[CorporateActionEvent]] | None = None,
    index_constituents: list[IndexMembershipInterval] | None = None,
    benchmark_bars: dict[date, IndexBar] | None = None,
    fundamentals_by_instrument: dict[int, list[FundamentalRecord]] | None = None,
) -> HistoricalDataset:
    return HistoricalDataset(
        instruments=instruments,
        bars_by_instrument=bars_by_instrument,
        corporate_actions_by_instrument=actions_by_instrument or {},
        index_constituents=index_constituents or [],
        benchmark_bars=benchmark_bars or {},
        fundamentals_by_instrument=fundamentals_by_instrument or {},
        batch_provenance=[
            BatchProvenance(
                batch_id="00000000-0000-0000-0000-000000000001",
                dataset_type="market_prices",
                source="synthetic_stage13_test",
                provenance_tier="synthetic",
                is_official_feed=False,
                is_synthetic=True,
                checksum_sha256="a" * 64,
            )
        ],
        provenance_tier="synthetic",
        dataset_source="synthetic_stage13_test",
        is_official_feed=False,
        is_synthetic=True,
    )


class _ScriptedStrategy(BacktestStrategy):
    """Deterministic strategy driven by explicit `date -> intents` script for invariant tests."""

    name = "scripted_test"

    def __init__(self, script: dict[date, list[SignalIntent]] | None = None) -> None:
        super().__init__({})
        self.script = script or {}
        self.observed_dates: list[date] = []
        self.canaries: dict[date, Any] = {}

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        d = market_view.as_of_date
        self.observed_dates.append(d)
        for iid in market_view.eligible_instrument_ids():
            adj = market_view.get_adjusted_ohlcv(iid)
            funds, _ = market_view.get_fundamentals(iid)
            self.canaries[(d, iid)] = (  # type: ignore[index]
                len(adj),
                float(adj["close"].iloc[-1]) if not adj.empty else None,
                len(funds),
                funds[0]["filing_revision"] if funds else None,
            )
        return list(self.script.get(d, []))


def _base_meta(
    iid: int = 1,
    symbol: str = "SYNTH_A",
    *,
    sector: str = "IT",
    listed_date: date | None = date(2020, 1, 1),
    delisted_date: date | None = None,
    listing_status: str = "ACTIVE",
) -> InstrumentMeta:
    return InstrumentMeta(
        instrument_id=iid,
        isin=f"IN9999P010{iid:02d}",
        symbol=symbol,
        exchange="NSE",
        company_name=f"Synthetic {symbol}",
        sector=sector,
        listed_date=listed_date,
        delisted_date=delisted_date,
        listing_status=listing_status,
        is_synthetic=True,
    )


# ═══════════════════════════════════════════════════════════════════
# 1. Look-Ahead Canary & Next-Open Execution Timing
# ═══════════════════════════════════════════════════════════════════


class TestCausalityAndTiming:
    def test_lookahead_canary_bit_identical(self):
        days = _trading_days(date(2024, 1, 1), 35)
        cutoff = days[26]

        bars_a = {
            d: _make_bar(1, d, 100 + i, 101 + i, volume=50_000)
            for i, d in enumerate(days)
        }
        bars_b = dict(bars_a)
        for i, d in enumerate(days):
            if d > cutoff:
                bars_b[d] = _make_bar(1, d, 9999 + i, 8888 + i, volume=100)

        acts_a = [
            CorporateActionEvent(1, "SPLIT", days[24], ratio_numerator=Decimal("2"), ratio_denominator=Decimal("1"), is_synthetic=True)
        ]
        acts_b = acts_a + [
            CorporateActionEvent(1, "SPLIT", days[30], ratio_numerator=Decimal("5"), ratio_denominator=Decimal("1"), is_synthetic=True)
        ]

        f_early = FundamentalRecord(
            instrument_id=1, fiscal_year=2024, fiscal_quarter=3, filing_revision=1,
            is_consolidated=True, is_restated=False, is_synthetic=True,
            period_end_date=date(2023, 12, 31),
            published_at=datetime(2024, 1, 20, 10, 0, tzinfo=_IST).astimezone(UTC),
            metrics={"eps": 10.0},
        )
        f_future = FundamentalRecord(
            instrument_id=1, fiscal_year=2024, fiscal_quarter=3, filing_revision=2,
            is_consolidated=True, is_restated=True, is_synthetic=True,
            period_end_date=date(2023, 12, 31),
            published_at=datetime.combine(days[31], datetime.min.time(), tzinfo=_IST).replace(hour=10).astimezone(UTC),
            metrics={"eps": 99.0},
        )

        ds_a = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: bars_a},
            actions_by_instrument={1: acts_a},
            fundamentals_by_instrument={1: [f_early]},
        )
        ds_b = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: bars_b},
            actions_by_instrument={1: acts_b},
            fundamentals_by_instrument={1: [f_early, f_future]},
        )

        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=5, stop_loss=Decimal("90"), signal_score=80.0)],
            days[25]: [SignalIntent(1, "SELL", close_position=True)],
        }
        strat_a = _ScriptedStrategy(script)
        strat_b = _ScriptedStrategy(script)
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            enforce_risk_gates=False,
        )

        res_a = BacktestEngine().run(ds_a, cfg, strategy=strat_a)
        res_b = BacktestEngine().run(ds_b, cfg, strategy=strat_b)

        assert res_a.status == RunStatus.COMPLETED
        assert res_b.status == RunStatus.COMPLETED
        for d in days[20:]:
            if d <= cutoff:
                assert strat_a.canaries[(d, 1)] == strat_b.canaries[(d, 1)]

        eq_a = [pt for pt in res_a.equity_curve if pt.trading_date <= cutoff]
        eq_b = [pt for pt in res_b.equity_curve if pt.trading_date <= cutoff]
        assert eq_a == eq_b
        ev_a = [ev for ev in res_a.order_events if ev.trading_date <= cutoff]
        ev_b = [ev for ev in res_b.order_events if ev.trading_date <= cutoff]
        assert ev_a == ev_b

    def test_next_open_execution_no_same_close_and_final_bar_expiry(self):
        days = _trading_days(date(2024, 1, 1), 25)
        bars = {d: _make_bar(1, d, 100.0, 100.0, volume=50_000) for d in days}
        # Signal on days[20] close=100; days[21] opens at 120, closes at 150
        bars[days[21]] = _make_bar(1, days[21], 120.0, 150.0, volume=50_000)

        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})
        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=10, stop_loss=Decimal("90"))],
            days[-1]: [SignalIntent(1, "SELL", close_position=True)],
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            slippage_config=SlippageConfig(model="fixed_bps", base_bps=Decimal("0")),
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.status == RunStatus.COMPLETED

        buy_ev = next(e for e in res.order_events if e.side == "BUY")
        assert buy_ev.signal_date == days[20]
        assert buy_ev.trading_date == days[21]
        assert buy_ev.order_price == Decimal("120.0000")
        assert buy_ev.fill_price == Decimal("120.0000")

        last_ev = next(e for e in res.order_events if e.side == "SELL")
        assert last_ev.status == "EXPIRED"
        assert last_ev.reason_code == OrderRejectReason.END_OF_BACKTEST.value
        assert len(res.trades) == 1
        assert res.trades[0].exit_reason == ExitReason.OPEN_AT_END.value

    def test_point_in_time_view_blocks_future_bar_lookup(self):
        days = _trading_days(date(2024, 1, 1), 5)
        bars = {d: _make_bar(1, d, 100.0, 101.0) for d in days}
        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
        )
        view = PointInTimeMarketView(ds, days[2], config=cfg, sessions_up_to_date=days[:3])
        with pytest.raises(PermissionError, match="Look-ahead violation"):
            view.get_raw_bar(1, days[3])

    def test_historical_calendar_uses_observed_sessions_outside_2024_2027(self):
        # 2021 dates + a Sunday Muhurat special session; gap on 2021-01-26 (Republic Day)
        d0 = date(2021, 1, 25)
        d1 = date(2021, 1, 27)
        d2 = date(2021, 1, 31)  # Sunday special session present in DB
        bars = {
            d0: _make_bar(1, d0, 100, 101),
            d1: _make_bar(1, d1, 102, 103),
            d2: _make_bar(1, d2, 104, 105),
        }
        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})
        sessions, warns = resolve_trading_sessions(
            ds, d0, d2, UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True)
        )
        assert sessions == [d0, d1, d2]
        assert date(2021, 1, 26) not in sessions
        assert any("outside NSE_HOLIDAYS 2024-2027" in w for w in warns)
        assert any("special session" in w for w in warns)


# ═══════════════════════════════════════════════════════════════════
# 2. Universe Eligibility, Index Membership & PIT Fundamentals
# ═══════════════════════════════════════════════════════════════════


class TestUniverseAndFundamentals:
    def test_listing_dates_and_index_membership_intervals(self):
        days = _trading_days(date(2024, 1, 1), 30)
        # Stock 1 active throughout; Stock 2 listed on days[22]; Stock 3 in index [days[0], days[25])
        metas = {
            1: _base_meta(1, "SYNTH_1", listed_date=days[0]),
            2: _base_meta(2, "SYNTH_2", listed_date=days[22]),
            3: _base_meta(3, "SYNTH_3", listed_date=days[0], delisted_date=days[25], listing_status="DELISTED"),
        }
        bars = {
            iid: {d: _make_bar(iid, d, 100, 101) for d in days if iid != 2 or d >= days[22]}
            for iid in (1, 2, 3)
        }
        intervals = [
            IndexMembershipInterval("TEST_IDX", 1, days[0], None, is_synthetic=True),
            IndexMembershipInterval("TEST_IDX", 2, days[22], None, is_synthetic=True),
            IndexMembershipInterval("TEST_IDX", 3, days[0], days[25], is_synthetic=True),
        ]
        ds = _make_dataset(
            instruments=metas,
            bars_by_instrument=bars,
            index_constituents=intervals,
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[27],
            universe=UniverseSpec(mode="index_constituents", index_name="TEST_IDX", include_synthetic=True),
        )
        v_21 = PointInTimeMarketView(ds, days[21], config=cfg, sessions_up_to_date=days[:22])
        assert v_21.eligible_instrument_ids() == [1, 3]

        v_23 = PointInTimeMarketView(ds, days[23], config=cfg, sessions_up_to_date=days[:24])
        assert v_23.eligible_instrument_ids() == [1, 2, 3]

        # Half-open effective_to=days[25] excludes Stock 3 on days[25]
        v_25 = PointInTimeMarketView(ds, days[25], config=cfg, sessions_up_to_date=days[:26])
        assert v_25.eligible_instrument_ids() == [1, 2]

    def test_pit_fundamentals_excludes_null_published_at_and_enforces_1530_ist(self):
        days = _trading_days(date(2024, 2, 1), 5)
        legacy_null = FundamentalRecord(
            instrument_id=1, fiscal_year=2024, fiscal_quarter=3, filing_revision=1,
            is_consolidated=True, is_restated=False, is_synthetic=True,
            period_end_date=date(2023, 12, 31),
            published_at=None,
            metrics={"eps": 50.0},
        )
        # Published on days[1] at 15:45 IST -> only visible on days[2]
        after_close = FundamentalRecord(
            instrument_id=1, fiscal_year=2024, fiscal_quarter=2, filing_revision=1,
            is_consolidated=True, is_restated=False, is_synthetic=True,
            period_end_date=date(2023, 9, 30),
            published_at=datetime.combine(days[1], datetime.min.time(), tzinfo=_IST).replace(hour=15, minute=45).astimezone(UTC),
            metrics={"eps": 25.0},
        )
        ds = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: {d: _make_bar(1, d, 100, 100) for d in days}},
            fundamentals_by_instrument={1: [legacy_null, after_close]},
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
        )
        v_same_day = PointInTimeMarketView(ds, days[1], config=cfg, sessions_up_to_date=days[:2])
        rows_1, warns_1 = v_same_day.get_fundamentals(1)
        assert rows_1 == []
        assert any("NULL published_at" in w for w in warns_1)

        v_next_day = PointInTimeMarketView(ds, days[2], config=cfg, sessions_up_to_date=days[:3])
        rows_2, _ = v_next_day.get_fundamentals(1)
        assert len(rows_2) == 1
        assert rows_2[0]["eps"] == 25.0


# ═══════════════════════════════════════════════════════════════════
# 3. Execution Gates: Missing Bars, Circuits, ADV, Suspensions, Delistings
# ═══════════════════════════════════════════════════════════════════


class TestExecutionGatesAndDelisting:
    def test_missing_bar_suspension_and_zero_volume_rejections(self):
        days = _trading_days(date(2024, 1, 1), 26)
        bars = {d: _make_bar(1, d, 100, 101, volume=50_000) for d in days}
        bm_bars = {
            d: IndexBar(
                "NIFTY 50", d, Decimal("22000"), Decimal("22100"),
                Decimal("21900"), Decimal("22050"), is_synthetic=True, source="synthetic_stage13_test",
            )
            for d in days
        }
        # days[21]: active market session (benchmark present), but Stock 1 missing bar;
        # days[23]: suspended; days[25]: zero volume
        bars.pop(days[21])
        bars[days[23]] = _make_bar(1, days[23], 100, 101, volume=50_000, is_suspended=True)
        bars[days[25]] = _make_bar(1, days[25], 100, 101, volume=0)

        ds = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: bars},
            benchmark_bars=bm_bars,
        )
        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=5)],
            days[22]: [SignalIntent(1, "BUY", quantity=5)],
            days[24]: [SignalIntent(1, "BUY", quantity=5)],
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name="NIFTY 50",
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        reasons = [e.reason_code for e in res.order_events]
        assert reasons == [
            OrderRejectReason.MISSING_BAR.value,
            OrderRejectReason.SUSPENDED.value,
            OrderRejectReason.ZERO_VOLUME.value,
        ]
        assert res.trades == []

    def test_causal_circuit_lock_and_slippage_clamping(self):
        days = _trading_days(date(2024, 1, 1), 26)
        bars = {d: _make_bar(1, d, 100, 100, volume=50_000) for d in days}
        # days[21]: opens AT upper_circuit=110 even though intraday low=105 -> must block BUY causally
        bars[days[21]] = _make_bar(1, days[21], 110, 108, high_px=110, low_px=105, upper_circuit=110, lower_circuit=90)
        # days[23]: opens at 109.98 (< upper_circuit=110); 50 bps slippage would exceed 110 -> clamps to 110
        bars[days[23]] = _make_bar(1, days[23], "109.9800", 110, high_px=110, low_px=108, upper_circuit=110, lower_circuit=90)
        # days[25]: opens AT lower_circuit=90 -> must block SELL causally
        bars[days[25]] = _make_bar(1, days[25], 90, 92, high_px=95, low_px=90, upper_circuit=110, lower_circuit=90)

        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})
        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=10)],
            days[22]: [SignalIntent(1, "BUY", quantity=10)],
            days[24]: [SignalIntent(1, "SELL", close_position=True)],
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            slippage_config=SlippageConfig(model="fixed_bps", base_bps=Decimal("50.0"), clamp_to_circuits=True),
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.order_events[0].reason_code == OrderRejectReason.CIRCUIT_LOCKED.value
        assert res.order_events[1].status == "FILLED"
        assert res.order_events[1].fill_price == Decimal("110.0000")
        assert res.order_events[2].reason_code == OrderRejectReason.CIRCUIT_LOCKED.value

    def test_causal_adv20_participation_cap_ignores_future_volume(self):
        days = _trading_days(date(2024, 1, 1), 25)
        bars_low_fut = {d: _make_bar(1, d, 100, 100, volume=20_000) for d in days}
        bars_high_fut = dict(bars_low_fut)
        # Causal ADV_20 up to days[20] is 20,000 -> 5% cap = 1,000 shares
        # Future volume on days[21] differs wildly (10 vs 1,000,000) -> must NOT affect execution!
        bars_low_fut[days[21]] = _make_bar(1, days[21], 100, 100, volume=10)
        bars_high_fut[days[21]] = _make_bar(1, days[21], 100, 100, volume=1_000_000)

        script = {
            days[20]: [
                SignalIntent(1, "BUY", quantity=1500, signal_score=90.0),  # > 1000 -> cap reject
                SignalIntent(1, "BUY", quantity=500, signal_score=80.0),   # <= 1000 -> fill
            ]
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("100000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            max_participation_rate=Decimal("0.05"),
            slippage_config=SlippageConfig(model="volume_impact", base_bps=Decimal("5"), impact_coeff_bps=Decimal("100")),
            enforce_risk_gates=False,
        )
        res_a = BacktestEngine().run(
            _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars_low_fut}),
            cfg,
            strategy=_ScriptedStrategy(script),
        )
        res_b = BacktestEngine().run(
            _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars_high_fut}),
            cfg,
            strategy=_ScriptedStrategy(script),
        )
        assert res_a.order_events[0].reason_code == OrderRejectReason.PARTICIPATION_CAP.value
        assert res_a.order_events[1].status == "FILLED"
        assert res_a.order_events == res_b.order_events

    def test_insufficient_adv_fails_closed_when_lt_20_sessions(self):
        days = _trading_days(date(2024, 1, 1), 5)
        bars = {d: _make_bar(1, d, 100, 100, volume=50_000) for d in days}
        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(
            ds, cfg, strategy=_ScriptedStrategy({days[0]: [SignalIntent(1, "BUY", quantity=5)]})
        )
        assert res.order_events[0].reason_code == OrderRejectReason.INSUFFICIENT_ADV.value

    def test_weekend_delisting_forces_exit_on_prior_session_close(self):
        # 2024-06-28 is Friday; 2024-06-29 is Saturday (delisted_date) -> exit on Friday close
        days = _trading_days(date(2024, 6, 3), 25)
        delist_sat = date(2024, 6, 29)
        friday = date(2024, 6, 28)
        assert friday in days

        metas = {
            1: _base_meta(1, "SYNTH_KEEP"),
            2: _base_meta(2, "SYNTH_DELIST", delisted_date=delist_sat, listing_status="DELISTED"),
        }
        bars = {
            1: {d: _make_bar(1, d, 100, 100) for d in days},
            2: {d: _make_bar(2, d, 100, 85 if d == friday else 100) for d in days if d <= friday},
        }
        ds = _make_dataset(instruments=metas, bars_by_instrument=bars)
        buy_day = days[15]  # prior to friday
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[15],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1, 2), include_synthetic=True),
            benchmark_name=None,
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(
            ds, cfg, strategy=_ScriptedStrategy({buy_day: [SignalIntent(2, "BUY", quantity=10)]})
        )
        assert res.status == RunStatus.COMPLETED
        assert len(res.trades) == 1
        assert res.trades[0].exit_date == friday
        assert res.trades[0].exit_reason == ExitReason.FORCED_DELISTING.value

    def test_suspended_delisting_fails_closed_without_inventing_zero_value(self):
        days = _trading_days(date(2024, 6, 3), 25)
        friday = date(2024, 6, 28)
        metas = {
            1: _base_meta(1, "SYNTH_KEEP"),
            2: _base_meta(2, "SYNTH_HALTED", delisted_date=friday, listing_status="DELISTED"),
        }
        bars = {
            1: {d: _make_bar(1, d, 100, 100) for d in days},
            2: {d: _make_bar(2, d, 100, 100, is_suspended=(d == friday)) for d in days if d <= friday},
        }
        ds = _make_dataset(instruments=metas, bars_by_instrument=bars)
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[15],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1, 2), include_synthetic=True),
            benchmark_name=None,
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(
            ds, cfg, strategy=_ScriptedStrategy({days[15]: [SignalIntent(2, "BUY", quantity=10)]})
        )
        assert res.status == RunStatus.FAILED
        assert res.final_value is None
        assert res.failure_details is not None
        assert res.failure_details["reason"] == "UNRESOLVED_DELISTING"
        assert res.failure_details["symbol"] == "SYNTH_HALTED"


# ═══════════════════════════════════════════════════════════════════
# 4. Corporate Actions, Fractional Cash-in-Lieu, Dividends, Unsupported
# ═══════════════════════════════════════════════════════════════════


class TestCorporateActionReplay:
    def test_split_scaling_fractional_cash_in_lieu_and_same_day_dividend_order(self):
        days = _trading_days(date(2024, 1, 1), 28)
        d_buy_sig = days[20]
        d_div_split = days[23]
        d_rec = days[25]

        bars = {}
        for d in days:
            if d < d_div_split:
                bars[d] = _make_bar(1, d, 300, 300, volume=50_000)
            elif d == d_div_split:
                # 3:2 bonus (R=1.5) -> 300 / 1.5 = 200; minus 10 dividend -> ~190
                bars[d] = _make_bar(1, d, 190, 190, volume=75_000)
            else:
                bars[d] = _make_bar(1, d, 190, 190, volume=75_000)

        # Hold 3 shares -> pre-split dividend 3 * 10 = 30.00 INR; 3:2 bonus -> 4 whole + 0.5 frac @ (300/1.5=200) = 100.00 INR
        actions = [
            CorporateActionEvent(
                instrument_id=1,
                action_type="DIVIDEND",
                ex_date=d_div_split,
                record_date=d_rec,
                cash_amount=Decimal("10.0000"),
                is_synthetic=True,
            ),
            CorporateActionEvent(
                instrument_id=1,
                action_type="BONUS",
                ex_date=d_div_split,
                ratio_numerator=Decimal("3"),
                ratio_denominator=Decimal("2"),
                is_synthetic=True,
            ),
        ]
        ds = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: bars},
            actions_by_instrument={1: actions},
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("10000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            cost_config=CostConfig(
                preset="stage05_paper_v1",
                stt_sell_pct=Decimal("0"),
                exchange_charges_pct=Decimal("0"),
                sebi_fee_pct=Decimal("0"),
                gst_pct=Decimal("0"),
                stamp_duty_buy_pct=Decimal("0"),
            ),
            slippage_config=SlippageConfig(model="fixed_bps", base_bps=Decimal("0")),
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(
            ds,
            cfg,
            strategy=_ScriptedStrategy({d_buy_sig: [SignalIntent(1, "BUY", quantity=3)]}),
        )
        assert res.status == RunStatus.COMPLETED
        assert res.dividend_events[0]["eligible_shares"] == 3  # pre-split shares!
        assert res.dividend_events[0]["cash_credit_inr"] == "30.00"

        # Before record_date: receivable=30.00, settled cash includes 100.00 frac cashout
        pt_ex = next(p for p in res.equity_curve if p.trading_date == d_div_split)
        assert pt_ex.dividend_receivable == Decimal("30.00")
        assert pt_ex.settled_cash == Decimal("10000.00") - Decimal("900.00") + Decimal("100.00")
        # NAV = 9200 cash + 30 div_recv + (4 * 190 = 760) = 9990.00 (economic drop from 300->290*3=30? Wait: 4*190 + 100 + 30 = 890 -> 9990)
        assert pt_ex.portfolio_value == Decimal("9990.00")

        # On record_date: receivable moves into settled_cash; NAV remains 9990.00 (no artificial jump!)
        pt_rec = next(p for p in res.equity_curve if p.trading_date == d_rec)
        assert pt_rec.dividend_receivable == Decimal("0.00")
        assert pt_rec.settled_cash == Decimal("9230.00")
        assert pt_rec.portfolio_value == Decimal("9990.00")

        # Open trade lot reflects split factor 1.5 and adjusted entry 300/1.5=200, qty=4
        assert len(res.trades) == 1
        assert res.trades[0].quantity == 4
        assert res.trades[0].entry_price == Decimal("200.0000")
        assert res.trades[0].remaining_cost_basis == Decimal("800.00")

    def test_pending_order_scales_across_split_between_signal_and_open(self):
        days = _trading_days(date(2024, 1, 1), 26)
        d_sig = days[20]
        d_split = days[21]
        bars = {
            d: _make_bar(1, d, 500 if d >= d_split else 1000, 500 if d >= d_split else 1000)
            for d in days
        }
        actions = [
            CorporateActionEvent(
                1, "SPLIT", d_split,
                ratio_numerator=Decimal("2"), ratio_denominator=Decimal("1"), is_synthetic=True,
            )
        ]
        ds = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: bars},
            actions_by_instrument={1: actions},
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=d_sig,
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            slippage_config=SlippageConfig(model="fixed_bps", base_bps=Decimal("0")),
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(
            ds,
            cfg,
            strategy=_ScriptedStrategy({d_sig: [SignalIntent(1, "BUY", quantity=5, stop_loss=Decimal("900"))]}),
        )
        assert res.status == RunStatus.COMPLETED
        buy_ev = res.order_events[0]
        assert buy_ev.trading_date == d_split
        assert buy_ev.filled_quantity == 10  # 5 * 2:1 split!
        assert buy_ev.fill_price == Decimal("500.0000")

    def test_unsupported_rights_and_merger_fail_entire_backtest(self):
        days = _trading_days(date(2024, 1, 1), 25)
        metas = {1: _base_meta(1, "SYNTH_A"), 2: _base_meta(2, "SYNTH_RIGHTS")}
        bars = {
            1: {d: _make_bar(1, d, 100, 101) for d in days},
            2: {d: _make_bar(2, d, 100, 101) for d in days},
        }
        actions = {
            2: [
                CorporateActionEvent(
                    2, "RIGHTS", days[22],
                    ratio_numerator=Decimal("1"), ratio_denominator=Decimal("5"), is_synthetic=True,
                )
            ]
        }
        ds = _make_dataset(instruments=metas, bars_by_instrument=bars, actions_by_instrument=actions)
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1, 2), include_synthetic=True),
            benchmark_name=None,
        )
        res = BacktestEngine().run(ds, cfg)
        assert res.status == RunStatus.FAILED
        assert res.final_value is None
        assert res.failure_details is not None
        assert res.failure_details["reason"] == OrderRejectReason.UNSUPPORTED_ACTION.value
        assert res.failure_details["unsupported_actions"][0]["symbol"] == "SYNTH_RIGHTS"
        assert res.failure_details["unsupported_actions"][0]["ex_date"] == days[22].isoformat()


# ═══════════════════════════════════════════════════════════════════
# 5. Settlement, FIFO Lots, Decimal Costs & RiskEngine Gates/Metrics
# ═══════════════════════════════════════════════════════════════════


class TestSettlementFIFOAndCosts:
    def test_t_plus_1_settlement_blocks_same_day_reuse_and_no_downsizing(self):
        days = _trading_days(date(2024, 1, 1), 28)
        metas = {1: _base_meta(1, "SYNTH_1"), 2: _base_meta(2, "SYNTH_2")}
        bars = {
            1: {d: _make_bar(1, d, 100, 100) for d in days},
            2: {d: _make_bar(2, d, 100, 100) for d in days},
        }
        ds = _make_dataset(instruments=metas, bars_by_instrument=bars)
        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=10)],  # spends ~1000, leaves ~100 settled
            days[22]: [
                SignalIntent(1, "SELL", close_position=True),
                SignalIntent(2, "BUY", quantity=8),  # needs ~800 on days[23] while sell settles on days[24]
            ],
            days[24]: [SignalIntent(2, "BUY", quantity=8)],  # now settled -> fills on days[25]
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("1100.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1, 2), include_synthetic=True),
            benchmark_name=None,
            settlement_lag_days=1,
            slippage_config=SlippageConfig(model="fixed_bps", base_bps=Decimal("0")),
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.status == RunStatus.COMPLETED

        buy2_same_day = next(e for e in res.order_events if e.instrument_id == 2 and e.trading_date == days[23])
        assert buy2_same_day.status == "REJECTED"
        assert buy2_same_day.reason_code == OrderRejectReason.INSUFFICIENT_CASH.value
        assert buy2_same_day.filled_quantity == 0  # never downsized

        buy2_settled = next(e for e in res.order_events if e.instrument_id == 2 and e.trading_date == days[25])
        assert buy2_settled.status == "FILLED"
        assert buy2_settled.filled_quantity == 8

    def test_fifo_partial_exits_and_open_lots_excluded_from_closed_stats(self):
        days = _trading_days(date(2024, 1, 1), 28)
        bars = {d: _make_bar(1, d, 100, 100) for d in days}
        bars[days[22]] = _make_bar(1, days[22], 120, 120)
        bars[days[24]] = _make_bar(1, days[24], 150, 150)

        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})
        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=10)],  # fills days[21] @ 100
            days[21]: [SignalIntent(1, "BUY", quantity=10)],  # fills days[22] @ 120
            days[23]: [SignalIntent(1, "SELL", quantity=15)], # fills days[24] @ 150 -> closes 10@100 + 5@120, leaves 5@120 open
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("50000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
            cost_config=CostConfig(
                preset="stage05_paper_v1",
                stt_sell_pct=Decimal("0"),
                exchange_charges_pct=Decimal("0"),
                sebi_fee_pct=Decimal("0"),
                gst_pct=Decimal("0"),
                stamp_duty_buy_pct=Decimal("0"),
            ),
            slippage_config=SlippageConfig(model="fixed_bps", base_bps=Decimal("0")),
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert len(res.trades) == 3
        c1, c2, o1 = res.trades
        assert c1.entry_date == days[21] and c1.quantity == 10 and c1.pnl == Decimal("500.00")
        assert c2.entry_date == days[22] and c2.quantity == 5 and c2.pnl == Decimal("150.00")
        assert o1.entry_date == days[22] and o1.quantity == 5 and o1.exit_reason == ExitReason.OPEN_AT_END.value
        assert o1.exit_date is None and o1.pnl is None
        assert res.metrics["total_trades"] == 2
        assert res.metrics["open_positions_count"] == 1
        assert res.metrics["win_rate"] == 1.0
        # Zero losing trades -> profit_factor must be None, never Inf
        assert res.metrics["profit_factor"] is None
        json.dumps(res.metrics, allow_nan=False)

    def test_decimal_cost_reconciliation_stage05_and_india_delivery(self):
        broker = PaperBroker(slippage_pct=0.0005, cost_model=IndianTradingCosts(flat_brokerage=0.0))
        sched_05 = CostSchedule.from_config(CostConfig(preset="stage05_paper_v1"))

        b_exec = broker.execute_buy_decimal("SYNTH", 10, Decimal("250.0000"))
        b_bt = sched_05.compute_charges("BUY", b_exec.fill_price, 10)
        assert abs(b_bt.total - b_exec.charges.total) <= Decimal("0.000001")
        assert b_bt.stt == Decimal("0.000000")
        assert abs(b_bt.net_cash_delta) == b_exec.net_amount

        s_exec = broker.execute_sell_decimal("SYNTH", 10, Decimal("275.0000"))
        s_bt = sched_05.compute_charges("SELL", s_exec.fill_price, 10)
        assert abs(s_bt.total - s_exec.charges.total) <= Decimal("0.000001")
        assert s_bt.net_cash_delta == s_exec.net_amount

        # Default india_delivery_configurable_v1 enforces BUY + SELL STT and optional DP charge
        sched_in = CostSchedule.from_config(
            CostConfig(
                preset="india_delivery_configurable_v1",
                brokerage_mode="capped_pct",
                brokerage_pct=Decimal("0.001"),
                brokerage_cap_inr=Decimal("20.00"),
                dp_charge_per_sell_inr=Decimal("15.93"),
            )
        )
        in_buy = sched_in.compute_charges("BUY", Decimal("500.0000"), 10)
        assert in_buy.stt == Decimal("5.000000")  # 0.1% of 5,000
        assert in_buy.brokerage == Decimal("5.000000")  # 0.1% < 20 cap
        in_sell = sched_in.compute_charges("SELL", Decimal("500.0000"), 100)
        assert in_sell.brokerage == Decimal("20.000000")  # capped at 20
        assert in_sell.other_charges == Decimal("15.930000")

        with pytest.raises(ValueError, match="brokerage_cap_inr"):
            CostSchedule.from_config(CostConfig(brokerage_mode="capped_pct", brokerage_cap_inr=None))

    def test_risk_gates_and_5000_capital_enforcement(self):
        days = _trading_days(date(2024, 1, 1), 25)
        bars = {d: _make_bar(1, d, 1200, 1200, volume=50_000) for d in days}
        ds = _make_dataset(instruments={1: _base_meta(1)}, bars_by_instrument={1: bars})

        # On 5000 capital, 1 share @ 1200 = 24% > 20% single-stock cap -> RiskEngine rejects
        cfg_default = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name=None,
        )
        assert cfg_default.initial_capital == Decimal("5000.00")
        assert cfg_default.enforce_risk_gates is True
        res_blocked = BacktestEngine().run(
            ds,
            cfg_default,
            strategy=_ScriptedStrategy({days[20]: [SignalIntent(1, "BUY", quantity=1, stop_loss=Decimal("1180"))]}),
        )
        assert res_blocked.order_events[0].reason_code == OrderRejectReason.RISK_GATE_REJECTED.value

        # Unconstrained research disables gates explicitly and tags validation_report + warning
        cfg_unconstrained = replace(cfg_default, enforce_risk_gates=False)
        res_unconstrained = BacktestEngine().run(
            ds,
            cfg_unconstrained,
            strategy=_ScriptedStrategy({days[20]: [SignalIntent(1, "BUY", quantity=1, stop_loss=Decimal("1180"))]}),
        )
        assert res_unconstrained.order_events[0].status == "FILLED"
        assert res_unconstrained.validation_report["unconstrained_research"] is True
        assert any("UNCONSTRAINED_RESEARCH" in w for w in res_unconstrained.warnings)


# ═══════════════════════════════════════════════════════════════════
# 6. RiskEngine Metric Parity, Built-In Strategies & Determinism
# ═══════════════════════════════════════════════════════════════════


class TestMetricsParityStrategiesAndReplay:
    def test_metrics_match_risk_engine_definitions_and_deterministic_replay(self):
        days = _trading_days(date(2024, 1, 1), 80)
        rng = np.random.default_rng(7)
        px = 200.0
        bars: dict[date, PriceBar] = {}
        bm_bars: dict[date, IndexBar] = {}
        bm_px = 22_000.0
        for i, d in enumerate(days):
            r = 0.001 + float(rng.normal(0.0, 0.012))
            bm_r = 0.0005 + float(rng.normal(0.0, 0.009))
            px = round(max(50.0, px * (1.0 + r)), 2)
            bm_px = round(max(1000.0, bm_px * (1.0 + bm_r)), 2)
            bars[d] = _make_bar(1, d, px, px, volume=80_000)
            bm_bars[d] = IndexBar(
                "NIFTY 50", d, Decimal(str(bm_px)), Decimal(str(bm_px + 50)),
                Decimal(str(bm_px - 50)), Decimal(str(bm_px)), is_synthetic=True, source="synthetic_stage13_test"
            )

        ds = _make_dataset(
            instruments={1: _base_meta(1)},
            bars_by_instrument={1: bars},
            benchmark_bars=bm_bars,
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[25],
            end_date=days[-1],
            initial_capital=Decimal("100000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            benchmark_name="NIFTY 50",
            strategy_params={"stop_loss_pct": 0.025},
        )
        res1 = BacktestEngine().run(ds, cfg)
        res2 = BacktestEngine().run(ds, cfg)
        assert res1 == res2  # bit-identical deterministic replay
        assert res1.status == RunStatus.COMPLETED

        # Reconcile RiskEngine directly on portfolio NAV returns
        eq = res1.equity_curve
        port_rets = pd.Series(
            [pt.daily_return for pt in eq[1:]],
            index=pd.Index([pt.trading_date for pt in eq[1:]]),
            dtype=float,
        )
        bm_s = pd.Series(
            [float(pt.benchmark_value) for pt in eq if pt.benchmark_value is not None],
            index=pd.Index([pt.trading_date for pt in eq if pt.benchmark_value is not None]),
            dtype=float,
        ).pct_change().dropna()

        risk_report = RiskEngine().compute_portfolio_risk(
            [{"instrument_id": "PORTFOLIO", "quantity": 1, "current_price": float(eq[-1].portfolio_value)}],
            returns_df=pd.DataFrame({"PORTFOLIO": port_rets}),
            benchmark_returns=bm_s,
            risk_free_rate=0.06,
            cash_balance=0.0,
        )
        assert res1.metrics["volatility"] == pytest.approx(risk_report.portfolio_volatility, abs=1e-4)
        assert res1.metrics["sharpe_ratio"] == pytest.approx(risk_report.sharpe_ratio, abs=0.01)
        assert res1.metrics["sortino_ratio"] == pytest.approx(risk_report.sortino_ratio, abs=0.01)
        assert res1.metrics["beta_vs_nifty"] == pytest.approx(risk_report.beta_vs_nifty, abs=0.01)
        assert res1.metrics["var_95_inr"] == pytest.approx(risk_report.var_95, abs=0.05)
        assert res1.metrics["cvar_95_inr"] == pytest.approx(risk_report.cvar_95, abs=0.05)
        json.dumps(res1.metrics, allow_nan=False)

    @pytest.mark.parametrize(
        "strategy_name",
        ["buy_and_hold", "sma_crossover", "rsi_mean_reversion", "momentum_top_n", "technical_score"],
    )
    def test_builtin_strategies_execute_without_leakage(self, strategy_name: str):
        days = _trading_days(date(2024, 1, 1), 95)
        bars_1 = {}
        bars_2 = {}
        for i, d in enumerate(days):
            p1 = round(100.0 + 15.0 * np.sin(i / 6.0) + 0.1 * i, 2)
            p2 = round(120.0 + 12.0 * np.cos(i / 7.0) + 0.05 * i, 2)
            bars_1[d] = _make_bar(1, d, p1, round(p1 + 0.5, 2), volume=60_000)
            bars_2[d] = _make_bar(2, d, p2, round(p2 + 0.5, 2), volume=60_000)

        ds = _make_dataset(
            instruments={1: _base_meta(1, "SYNTH_1"), 2: _base_meta(2, "SYNTH_2", sector="Healthcare")},
            bars_by_instrument={1: bars_1, 2: bars_2},
        )
        params: dict[str, Any] = (
            {"fast_period": 5, "slow_period": 15}
            if strategy_name == "sma_crossover"
            else (
                {"lookback": 30, "skip_recent": 5, "top_n": 1, "rebalance_every_sessions": 10}
                if strategy_name == "momentum_top_n"
                else {}
            )
        )
        cfg = BacktestConfig(
            strategy_name=strategy_name,
            start_date=days[55],
            end_date=days[-1],
            initial_capital=Decimal("100000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1, 2), include_synthetic=True),
            benchmark_name=None,
            strategy_params=params,
        )
        res = BacktestEngine().run(ds, cfg)
        assert res.status == RunStatus.COMPLETED
        assert len(res.equity_curve) == len(days[55:])
        for pt in res.equity_curve:
            assert abs(pt.portfolio_value - (pt.settled_cash + pt.unsettled_cash + pt.dividend_receivable + pt.invested_value)) <= Decimal("0.01")


# ═══════════════════════════════════════════════════════════════════
# 7. DB Loader Integration Check (stockpile_test_db, zero leak)
# ═══════════════════════════════════════════════════════════════════


def _get_test_db_async_url() -> str:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not configured")
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run DB integration tests against non-test database")
    return url


@pytest.mark.asyncio
async def test_db_loader_to_backtest_engine_zero_leak():
    engine = create_async_engine(_get_test_db_async_url(), pool_pre_ping=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.connect() as conn:
        trans = await conn.begin()
        async with session_factory(bind=conn) as db:
            inst = Instrument(
                isin="IN9999S13001",
                company_name="Synthetic Stage 13 DB Corp",
                sector="Information Technology",
                listing_status=ListingStatus.ACTIVE,
                listed_date=date(2024, 1, 1),
                is_synthetic=True,
                active=False,  # Deliberately False to verify backtest loader ignores mutable active flag
            )
            db.add(inst)
            await db.flush()

            db.add(
                ExchangeListing(
                    instrument_id=inst.id,
                    exchange=Exchange.NSE,
                    symbol="SYNTH_S13DB",
                    segment="EQ",
                    is_primary=True,
                )
            )
            days = _trading_days(date(2024, 1, 1), 30)
            now_utc = datetime.now(UTC)
            for i, d in enumerate(days):
                px = Decimal("100.0000") + Decimal(i)
                db.add(
                    MarketPrice(
                        instrument_id=inst.id,
                        trading_date=d,
                        open=px,
                        high=px + Decimal("2.0000"),
                        low=px - Decimal("1.0000"),
                        close=px + Decimal("0.5000"),
                        volume=40_000,
                        is_synthetic=True,
                        source="synthetic_stage13_test",
                        retrieved_at=now_utc,
                    )
                )
                db.add(
                    MarketIndex(
                        name="NIFTY 50",
                        date=d,
                        open=Decimal("22000.0000"),
                        high=Decimal("22100.0000"),
                        low=Decimal("21900.0000"),
                        close=Decimal("22050.0000"),
                        is_synthetic=True,
                        source="synthetic_stage13_test",
                        retrieved_at=now_utc,
                    )
                )
            db.add(
                CorporateAction(
                    instrument_id=inst.id,
                    action_type=CorporateActionType.DIVIDEND,
                    ex_date=days[24],
                    record_date=days[26],
                    cash_amount=Decimal("2.5000"),
                    source="synthetic_stage13_test",
                    provenance_tier="synthetic",
                    is_official_feed=False,
                    is_synthetic=True,
                    retrieved_at=now_utc,
                )
            )
            db.add(
                Fundamental(
                    instrument_id=inst.id,
                    fiscal_year=2024,
                    fiscal_quarter=3,
                    filing_revision=1,
                    is_consolidated=True,
                    is_restated=False,
                    is_synthetic=True,
                    period_end_date=date(2023, 12, 31),
                    published_at=None,
                    eps=Decimal("12.3400"),
                    source="synthetic_stage13_test",
                    retrieved_at=now_utc,
                )
            )
            await db.flush()

            cfg = BacktestConfig(
                strategy_name="buy_and_hold",
                start_date=days[20],
                end_date=days[-1],
                initial_capital=Decimal("5000.00"),
                universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(inst.id,), include_synthetic=True),
                benchmark_name="NIFTY 50",
            )
            ds = await load_historical_dataset_from_db(db, cfg)
            res = BacktestEngine().run(ds, cfg)
            assert res.status == RunStatus.COMPLETED
            assert res.dataset_provenance["is_synthetic"] is True
            assert len(res.dividend_events) == 1

            # Verify default include_synthetic=False excludes synthetic DB rows cleanly
            cfg_no_synth = replace(
                cfg,
                universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(inst.id,), include_synthetic=False),
            )
            ds_empty = await load_historical_dataset_from_db(db, cfg_no_synth)
            assert ds_empty.instruments == {}

        await trans.rollback()
    await engine.dispose()


# ═══════════════════════════════════════════════════════════════════
# 7. QA Security & Financial Integrity Regressions
# ═══════════════════════════════════════════════════════════════════


class TestQARegressionsAndHardening:
    def test_reverse_split_multi_lot_preserves_basis_and_fees_exact(self):
        days = _trading_days(date(2024, 1, 1), 10)
        bars: dict[date, PriceBar] = {}
        for idx, d in enumerate(days):
            px = 100 if idx < 3 else 200
            bars[d] = _make_bar(1, d, px, px, high_px=px + 2, low_px=px - 2, volume=100_000)

        acts = [
            CorporateActionEvent(
                instrument_id=1,
                action_type="SPLIT",
                ex_date=days[3],
                ratio_numerator=Decimal("1"),
                ratio_denominator=Decimal("2"),
                is_synthetic=True,
            )
        ]
        ds = _make_dataset(
            instruments={1: _base_meta()},
            bars_by_instrument={1: bars},
            actions_by_instrument={1: acts},
        )
        script = {
            days[0]: [SignalIntent(instrument_id=1, side="BUY", quantity=1)],  # fills days[1] @ 100
            days[1]: [SignalIntent(instrument_id=1, side="BUY", quantity=1)],  # fills days[2] @ 100
            days[4]: [SignalIntent(instrument_id=1, side="SELL", quantity=1)],  # fills days[5] @ 200
        }
        zero_taxes_flat_brok = CostConfig(
            preset="india_delivery_configurable_v1",
            brokerage_mode="flat",
            flat_brokerage_inr=Decimal("20.00"),
            stt_buy_pct=Decimal("0"),
            stt_sell_pct=Decimal("0"),
            exchange_charges_pct=Decimal("0"),
            sebi_fee_pct=Decimal("0"),
            gst_pct=Decimal("0"),
            stamp_duty_buy_pct=Decimal("0"),
            dp_charge_per_sell_inr=Decimal("0"),
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            cost_config=zero_taxes_flat_brok,
            slippage_config=SlippageConfig(base_bps=Decimal("0")),
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.status == RunStatus.COMPLETED
        closed = [t for t in res.trades if t.exit_reason != ExitReason.OPEN_AT_END.value]
        assert len(closed) == 1
        t = closed[0]
        assert t.entry_quantity == 2
        assert t.quantity == 1
        assert t.remaining_cost_basis == Decimal("240.00")
        assert t.charges == Decimal("60.000000")
        assert t.brokerage == Decimal("60.000000")
        assert t.pnl == Decimal("-60.00")
        assert res.final_value == Decimal("4940.00")

    def test_reverse_split_fractional_last_lot_dropped_preserves_basis_and_fees(self):
        days = _trading_days(date(2024, 1, 1), 10)
        bars = {
            d: _make_bar(
                1,
                d,
                100 if idx < 3 else 200,
                100 if idx < 3 else 200,
                high_px=(102 if idx < 3 else 202),
                low_px=(98 if idx < 3 else 198),
                volume=100_000,
            )
            for idx, d in enumerate(days)
        }
        acts = [
            CorporateActionEvent(
                instrument_id=1,
                action_type="SPLIT",
                ex_date=days[3],
                ratio_numerator=Decimal("1"),
                ratio_denominator=Decimal("2"),
                is_synthetic=True,
            )
        ]
        ds = _make_dataset(
            instruments={1: _base_meta()},
            bars_by_instrument={1: bars},
            actions_by_instrument={1: acts},
        )
        script = {
            days[0]: [SignalIntent(instrument_id=1, side="BUY", quantity=2)],  # Lot 1 @ 100
            days[1]: [SignalIntent(instrument_id=1, side="BUY", quantity=1)],  # Lot 2 @ 100 (dropped on split)
            days[4]: [SignalIntent(instrument_id=1, side="SELL", quantity=1)],
        }
        flat_brok_cfg = CostConfig(
            preset="india_delivery_configurable_v1",
            brokerage_mode="flat",
            flat_brokerage_inr=Decimal("20.00"),
            stt_buy_pct=Decimal("0"),
            stt_sell_pct=Decimal("0"),
            exchange_charges_pct=Decimal("0"),
            sebi_fee_pct=Decimal("0"),
            gst_pct=Decimal("0"),
            stamp_duty_buy_pct=Decimal("0"),
            dp_charge_per_sell_inr=Decimal("0"),
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            cost_config=flat_brok_cfg,
            slippage_config=SlippageConfig(base_bps=Decimal("0")),
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.status == RunStatus.COMPLETED
        assert res.corporate_action_logs[0]["fractional_shares"] == "0.5"
        assert Decimal(res.corporate_action_logs[0]["fractional_cash_inr"]) == Decimal("100.00")
        closed = [t for t in res.trades if t.exit_reason != ExitReason.OPEN_AT_END.value]
        assert len(closed) == 1
        # Total lot basis (300 + 40 charges) * (1 / 1.5) = 226.67; charges 40 * (1/1.5) + 20 exit = 46.666667
        assert closed[0].remaining_cost_basis == Decimal("226.67")
        assert closed[0].charges == Decimal("46.666667")
        assert closed[0].pnl == Decimal("-46.67")
        assert res.final_value == Decimal("4940.00")

    def test_index_constituents_allows_sell_after_index_exit_while_blocking_buy(self):
        days = _trading_days(date(2024, 1, 1), 36)
        # Flat warmup [0..19] for RiskEngine ADV_20 + gentle rising trend [20..27] in index, then pullback [28..35]
        closes: list[float] = [100.0] * 20 + [
            100.0,
            100.0,
            100.2,
            100.4,
            100.6,
            100.8,
            101.0,
            101.2,
            99.8,
            98.4,
            97.0,
            96.0,
            95.5,
            95.0,
            94.5,
            94.0,
        ]
        bars = {d: _make_bar(1, d, px, px, volume=100_000) for d, px in zip(days, closes, strict=True)}
        bench = {
            d: IndexBar("NIFTY 50", d, Decimal("22000"), Decimal("22050"), Decimal("21950"), Decimal("22000"), is_synthetic=True)
            for d in days
        }
        members = [
            IndexMembershipInterval(
                index_name="NIFTY 50",
                instrument_id=1,
                effective_from=days[0],
                effective_to=days[27],
                is_synthetic=True,
            )
        ]
        ds = _make_dataset(
            instruments={1: _base_meta()},
            bars_by_instrument={1: bars},
            index_constituents=members,
            benchmark_bars=bench,
        )

        # Part A: Scripted test — post-exit BUY is rejected (NOT_ELIGIBLE), post-exit SELL fills
        script = {
            days[21]: [SignalIntent(instrument_id=1, side="BUY", quantity=2)],
            days[27]: [SignalIntent(instrument_id=1, side="BUY", quantity=1)],
            days[29]: [SignalIntent(instrument_id=1, side="SELL", close_position=True)],
        }
        cfg_script = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="index_constituents", index_name="NIFTY 50", include_synthetic=True),
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res_script = BacktestEngine().run(ds, cfg_script, strategy=_ScriptedStrategy(script))
        assert res_script.status == RunStatus.COMPLETED
        post_exit_buys = [e for e in res_script.order_events if e.trading_date == days[28] and e.side == "BUY"]
        assert len(post_exit_buys) == 1
        assert post_exit_buys[0].status == "REJECTED"
        assert post_exit_buys[0].reason_code == OrderRejectReason.NOT_ELIGIBLE.value
        post_exit_sells = [e for e in res_script.order_events if e.trading_date == days[30] and e.side == "SELL"]
        assert len(post_exit_sells) == 1
        assert post_exit_sells[0].status == "FILLED"

        # Part B: Built-in SMACrossoverStrategy with RiskEngine enabled cleanly exits after index exit
        cfg_sma = BacktestConfig(
            strategy_name="sma_crossover",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="index_constituents", index_name="NIFTY 50", include_synthetic=True),
            strategy_params={"fast_period": 2, "slow_period": 3, "stop_loss_pct": 0.08},
            max_participation_rate=None,
        )
        res_sma = BacktestEngine().run(ds, cfg_sma)
        assert res_sma.status == RunStatus.COMPLETED
        sma_sells = [e for e in res_sma.order_events if e.side == "SELL" and e.status == "FILLED"]
        assert len(sma_sells) == 1
        assert sma_sells[0].trading_date >= days[27]
        assert not any(t.exit_reason == ExitReason.OPEN_AT_END.value for t in res_sma.trades)

    def test_volume_impact_slippage_missing_adv_rejects_cleanly(self):
        days = _trading_days(date(2024, 1, 1), 8)
        bars = {d: _make_bar(1, d, 100, 101, volume=50_000) for d in days}
        ds = _make_dataset(instruments={1: _base_meta()}, bars_by_instrument={1: bars})
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            slippage_config=SlippageConfig(model="volume_impact", impact_coeff_bps=Decimal("10.0")),
            max_participation_rate=None,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy({days[0]: [SignalIntent(1, "BUY", quantity=2)]}))
        assert res.status == RunStatus.COMPLETED
        assert len(res.order_events) == 1
        assert res.order_events[0].status == "REJECTED"
        assert res.order_events[0].reason_code == OrderRejectReason.INSUFFICIENT_ADV.value

    def test_min_adv_shares_blocks_low_adv_buy_without_trapping_sell(self):
        days = _trading_days(date(2024, 1, 1), 50)
        bars: dict[date, PriceBar] = {}
        for idx, d in enumerate(days):
            vol = 150_000 if idx < 22 else 20_000
            bars[d] = _make_bar(1, d, 100, 100, volume=vol)
        ds = _make_dataset(instruments={1: _base_meta()}, bars_by_instrument={1: bars})
        script = {
            days[20]: [SignalIntent(1, "BUY", quantity=2)],  # ADV_20 = 150k >= 100k -> fills days[21]
            days[45]: [SignalIntent(1, "BUY", quantity=1)],  # ADV_20 = 20k < 100k -> rejected
            days[46]: [SignalIntent(1, "SELL", close_position=True)],  # SELL not trapped by min_adv_shares
        }
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[20],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            max_participation_rate=None,
            min_adv_shares=100_000,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.status == RunStatus.COMPLETED
        ev_buy_ok = [e for e in res.order_events if e.trading_date == days[21]][0]
        ev_buy_rej = [e for e in res.order_events if e.trading_date == days[46] and e.side == "BUY"][0]
        ev_sell_ok = [e for e in res.order_events if e.trading_date == days[47] and e.side == "SELL"][0]
        assert ev_buy_ok.status == "FILLED"
        assert ev_buy_rej.status == "REJECTED"
        assert ev_buy_rej.reason_code == OrderRejectReason.INSUFFICIENT_ADV.value
        assert "min_adv_shares" in ev_buy_rej.detail
        assert ev_sell_ok.status == "FILLED"

    def test_data_loader_provenance_and_synthetic_session_filtering(self):
        official_batch = BatchProvenance(
            batch_id="11111111-1111-1111-1111-111111111111",
            dataset_type="market_prices",
            source="nse_bhavcopy",
            provenance_tier="official_feed",
            is_official_feed=True,
            is_synthetic=False,
        )
        tier, src, is_official, is_synth = _derive_dataset_provenance(
            sources={"nse_bhavcopy", "unbatched_extra"},
            any_synthetic=False,
            batches=[official_batch],
        )
        assert tier == "local_unverified"
        assert is_official is False
        assert is_synth is False
        assert "nse_bhavcopy" in src and "unbatched_extra" in src

        # Synthetic sessions excluded unless include_synthetic=True
        days = _trading_days(date(2024, 1, 1), 4)
        ds = HistoricalDataset(
            instruments={1: _base_meta()},
            bars_by_instrument={
                1: {
                    days[0]: PriceBar(1, days[0], Decimal("100"), Decimal("101"), Decimal("99"), Decimal("100"), 1000, is_synthetic=False, source="nse_bhavcopy"),
                    days[1]: PriceBar(1, days[1], Decimal("100"), Decimal("101"), Decimal("99"), Decimal("100"), 1000, is_synthetic=True, source="synth"),
                }
            },
            corporate_actions_by_instrument={},
            benchmark_bars={
                days[2]: IndexBar("NIFTY 50", days[2], Decimal("22000"), Decimal("22050"), Decimal("21950"), Decimal("22000"), is_synthetic=True, source="synth"),
                days[3]: IndexBar("NIFTY 50", days[3], Decimal("22000"), Decimal("22050"), Decimal("21950"), Decimal("22000"), is_synthetic=False, source="nse_bhavcopy"),
            },
        )
        sessions_real, _ = resolve_trading_sessions(
            ds,
            days[0],
            days[-1],
            UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=False),
        )
        # No real instrument row exists (meta.is_synthetic=True), so only non-synthetic benchmark bar days[3] qualifies
        assert sessions_real == [days[3]]

        sessions_all, _ = resolve_trading_sessions(
            ds,
            days[0],
            days[-1],
            UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
        )
        assert sessions_all == days

    def test_weekend_delisting_on_last_session_forces_close_exit(self):
        # Mon Jan 1 .. Fri Jan 5 2024; Saturday delisting on Jan 6 == config.end_date
        days = _trading_days(date(2024, 1, 1), 5)
        bars = {d: _make_bar(1, d, 100 + i * 2, 101 + i * 2, volume=100_000) for i, d in enumerate(days)}
        meta = _base_meta(delisted_date=date(2024, 1, 6), listing_status="DELISTED")
        ds = _make_dataset(instruments={1: meta}, bars_by_instrument={1: bars})
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 6),
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            slippage_config=SlippageConfig(base_bps=Decimal("0")),
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy({days[0]: [SignalIntent(1, "BUY", quantity=2)]}))
        assert res.status == RunStatus.COMPLETED
        assert len(res.trades) == 1
        assert res.trades[0].exit_reason == ExitReason.FORCED_DELISTING.value
        assert res.trades[0].exit_date == date(2024, 1, 5)
        assert res.trades[0].exit_price == Decimal("109.0000")

    def test_partial_close_entry_quantity_invariant_and_metrics_edge_cases(self):
        # 1. Partial closes on unsplit 10-share lot record entry_quantity == 5 on both slices
        days = _trading_days(date(2024, 1, 1), 6)
        bars = {d: _make_bar(1, d, 100, 100, volume=100_000) for d in days}
        ds = _make_dataset(instruments={1: _base_meta()}, bars_by_instrument={1: bars})
        script = {
            days[0]: [SignalIntent(1, "BUY", quantity=10)],
            days[2]: [SignalIntent(1, "SELL", quantity=5)],
            days[3]: [SignalIntent(1, "SELL", quantity=5)],
        }
        zero_costs = CostConfig(
            preset="india_delivery_configurable_v1",
            brokerage_mode="zero",
            stt_buy_pct=Decimal("0"),
            stt_sell_pct=Decimal("0"),
            exchange_charges_pct=Decimal("0"),
            sebi_fee_pct=Decimal("0"),
            gst_pct=Decimal("0"),
            stamp_duty_buy_pct=Decimal("0"),
            dp_charge_per_sell_inr=Decimal("0"),
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            cost_config=zero_costs,
            slippage_config=SlippageConfig(base_bps=Decimal("0")),
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(ds, cfg, strategy=_ScriptedStrategy(script))
        assert res.status == RunStatus.COMPLETED
        assert len(res.trades) == 2
        for tr in res.trades:
            assert tr.entry_quantity == 5
            assert tr.quantity == 5
            assert tr.remaining_cost_basis == Decimal("500.00")

        # 2. Metrics: final_nav <= 0 on >=30-day span emits dedicated warning (not < 30 calendar days)
        curve_zero = [
            EquityPointRecord(
                trading_date=date(2024, 1, 1),
                portfolio_value=Decimal("5000.00"),
                cash_balance=Decimal("5000.00"),
                settled_cash=Decimal("5000.00"),
                unsettled_cash=Decimal("0.00"),
                dividend_receivable=Decimal("0.00"),
                invested_value=Decimal("0.00"),
                benchmark_value=Decimal("22000.00"),
                drawdown=0.0,
                daily_return=None,
                gross_exposure_pct=0.0,
                turnover_inr=Decimal("0.00"),
                charges_inr=Decimal("0.000000"),
                slippage_inr=Decimal("0.000000"),
                dividends_inr=Decimal("0.00"),
            ),
            EquityPointRecord(
                trading_date=date(2024, 2, 15),
                portfolio_value=Decimal("0.00"),
                cash_balance=Decimal("0.00"),
                settled_cash=Decimal("0.00"),
                unsettled_cash=Decimal("0.00"),
                dividend_receivable=Decimal("0.00"),
                invested_value=Decimal("0.00"),
                benchmark_value=Decimal("22500.00"),
                drawdown=-1.0,
                daily_return=-1.0,
                gross_exposure_pct=0.0,
                turnover_inr=Decimal("0.00"),
                charges_inr=Decimal("0.000000"),
                slippage_inr=Decimal("0.000000"),
                dividends_inr=Decimal("0.00"),
            ),
        ]
        m_zero, w_zero = compute_backtest_metrics(
            equity_curve=curve_zero,
            trades=[],
            initial_capital=Decimal("5000.00"),
        )
        assert m_zero["cagr"] is None
        assert "CAGR omitted (set to null): final portfolio value <= 0" in w_zero
        assert not any("< 30 calendar days" in w for w in w_zero)

        # 3. Metrics: interior missing benchmark bar breaks adjacent benchmark returns instead of fabricating multi-day return
        long_days = _trading_days(date(2024, 1, 1), 21)
        curve_gap: list[EquityPointRecord] = []
        for idx, d in enumerate(long_days):
            bm_val: Decimal | None = None if idx == 10 else Decimal(str(22000 + idx * 15))
            curve_gap.append(
                EquityPointRecord(
                    trading_date=d,
                    portfolio_value=Decimal(str(5000 + idx * 10)),
                    cash_balance=Decimal(str(5000 + idx * 10)),
                    settled_cash=Decimal(str(5000 + idx * 10)),
                    unsettled_cash=Decimal("0.00"),
                    dividend_receivable=Decimal("0.00"),
                    invested_value=Decimal("0.00"),
                    benchmark_value=bm_val,
                    drawdown=0.0,
                    daily_return=None if idx == 0 else 0.002,
                    gross_exposure_pct=0.0,
                    turnover_inr=Decimal("0.00"),
                    charges_inr=Decimal("0.000000"),
                    slippage_inr=Decimal("0.000000"),
                    dividends_inr=Decimal("0.00"),
                )
            )
        m_gap, w_gap = compute_backtest_metrics(
            equity_curve=curve_gap,
            trades=[],
            initial_capital=Decimal("5000.00"),
        )
        assert m_gap["beta_vs_nifty"] is None
        assert m_gap["alpha"] is None
        assert "Fewer than 20 paired benchmark observations; Beta and Jensen Alpha omitted" in w_gap

        # 4. Stateless MomentumTopNStrategy instance reused twice yields identical results
        m_days = _trading_days(date(2024, 1, 1), 25)
        bars_1 = {d: _make_bar(1, d, 100 + i * 2, 100 + i * 2, volume=100_000) for i, d in enumerate(m_days)}
        bars_2 = {d: _make_bar(2, d, 100 + i, 100 + i, volume=100_000) for i, d in enumerate(m_days)}
        m_ds = _make_dataset(
            instruments={1: _base_meta(1, "SYN_1"), 2: _base_meta(2, "SYN_2", sector="BANK")},
            bars_by_instrument={1: bars_1, 2: bars_2},
        )
        strat = MomentumTopNStrategy({"lookback": 8, "skip_recent": 1, "top_n": 1, "rebalance_every_sessions": 3})
        m_cfg = BacktestConfig(
            strategy_name="momentum_top_n",
            start_date=m_days[10],
            end_date=m_days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1, 2), include_synthetic=True),
            max_participation_rate=None,
        )
        r1 = BacktestEngine().run(m_ds, m_cfg, strategy=strat)
        r2 = BacktestEngine().run(m_ds, m_cfg, strategy=strat)
        assert r1.final_value == r2.final_value
        assert r1.trades == r2.trades
        assert r1.order_events == r2.order_events


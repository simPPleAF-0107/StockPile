"""
StockPile — Deterministic Synthetic Research Provider (Stage 1.1)

Generates explicitly labelled, small, deterministic OHLCV, universe, and
index-membership fixtures for offline engineering validation without external
network calls. Never marks synthetic records as official exchange data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import numpy as np
import pandas as pd

from .base import (
    CorporateActionProvider,
    HistoricalMarketCapProvider,
    HistoricalUniverseProvider,
    IndexMembershipProvider,
    MarketDataProvider,
    PointInTimeFundamentalProvider,
    ProviderInfo,
)

SYNTHETIC_PROVIDER_SOURCE = "synthetic_phase1_research"
_PX_Q = Decimal("0.0001")
_TURN_Q = Decimal("0.01")


@dataclass(frozen=True)
class _SyntheticSpec:
    symbol: str
    exchange: str
    isin: str
    company_name: str
    sector: str
    industry: str
    segment: str
    listing_status: str
    listed_date: date
    delisted_date: date | None
    market_cap_category: str
    base_price: float
    daily_drift: float
    daily_vol: float


_SYNTHETIC_UNIVERSE: tuple[_SyntheticSpec, ...] = (
    _SyntheticSpec(
        symbol="SYNTH_ALPHA",
        exchange="NSE",
        isin="IN9999P01011",
        company_name="Synthetic Alpha Tech Ltd",
        sector="Information Technology",
        industry="IT Services",
        segment="EQ",
        listing_status="ACTIVE",
        listed_date=date(2019, 1, 1),
        delisted_date=None,
        market_cap_category="LARGE",
        base_price=420.0,
        daily_drift=0.0004,
        daily_vol=0.014,
    ),
    _SyntheticSpec(
        symbol="SYNTH_BETA",
        exchange="NSE",
        isin="IN9999P01029",
        company_name="Synthetic Beta Pharma Ltd",
        sector="Healthcare",
        industry="Pharmaceuticals",
        segment="EQ",
        listing_status="ACTIVE",
        listed_date=date(2020, 3, 2),
        delisted_date=None,
        market_cap_category="MID",
        base_price=280.0,
        daily_drift=0.0002,
        daily_vol=0.017,
    ),
    _SyntheticSpec(
        symbol="SYNTH_GAMMA",
        exchange="NSE",
        isin="IN9999P01037",
        company_name="Synthetic Gamma Delisted Ltd",
        sector="Industrials",
        industry="Engineering",
        segment="EQ",
        listing_status="DELISTED",
        listed_date=date(2018, 1, 1),
        delisted_date=date(2024, 6, 28),
        market_cap_category="SMALL",
        base_price=160.0,
        daily_drift=-0.0003,
        daily_vol=0.020,
    ),
    _SyntheticSpec(
        symbol="SYNTH_DELTA",
        exchange="BSE",
        isin="IN9999P01045",
        company_name="Synthetic Delta Metals Ltd",
        sector="Metals & Mining",
        industry="Steel",
        segment="A",
        listing_status="ACTIVE",
        listed_date=date(2019, 4, 1),
        delisted_date=None,
        market_cap_category="LARGE",
        base_price=195.0,
        daily_drift=0.0001,
        daily_vol=0.018,
    ),
)

_SYNTHETIC_CONSTITUENTS: tuple[dict, ...] = (
    {
        "index_name": "SYNTH_NIFTY_50",
        "symbol": "SYNTH_ALPHA",
        "exchange": "NSE",
        "isin": "IN9999P01011",
        "effective_from": date(2020, 1, 1),
        "effective_to": None,
        "weight": Decimal("52.5000"),
    },
    {
        "index_name": "SYNTH_NIFTY_50",
        "symbol": "SYNTH_GAMMA",
        "exchange": "NSE",
        "isin": "IN9999P01037",
        "effective_from": date(2020, 1, 1),
        "effective_to": date(2024, 6, 28),
        "weight": Decimal("47.5000"),
    },
    {
        "index_name": "SYNTH_NIFTY_50",
        "symbol": "SYNTH_BETA",
        "exchange": "NSE",
        "isin": "IN9999P01029",
        "effective_from": date(2024, 6, 28),
        "effective_to": None,
        "weight": Decimal("47.5000"),
    },
)


def _q(val: float, quantum: Decimal) -> Decimal:
    return Decimal(str(val)).quantize(quantum, rounding=ROUND_HALF_UP)


def _trading_dates(start_d: date, end_d: date) -> list[date]:
    days: list[date] = []
    cur = start_d
    while cur <= end_d:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


class SyntheticResearchProvider(
    MarketDataProvider,
    HistoricalUniverseProvider,
    IndexMembershipProvider,
    CorporateActionProvider,
    PointInTimeFundamentalProvider,
    HistoricalMarketCapProvider,
):
    """Offline deterministic synthetic data adapter strictly flagged `is_synthetic=True`."""

    def __init__(
        self,
        seed: int = 42,
        default_end_date: date = date(2025, 3, 28),
        *,
        include_sample_corporate_actions: bool = False,
    ):
        self.seed = int(seed)
        self.default_end_date = default_end_date
        self.include_sample_corporate_actions = bool(include_sample_corporate_actions)
        self._spec_map = {(s.symbol, s.exchange): s for s in _SYNTHETIC_UNIVERSE}

    def get_provider_info(self) -> ProviderInfo:
        return ProviderInfo(
            name="Synthetic Research Adapter",
            description=(
                "Deterministic offline synthetic NSE/BSE equity, index, and universe fixtures "
                "for engineering validation. Not real market data."
            ),
            supported_exchanges=["NSE", "BSE"],
            has_realtime=False,
            has_historical=True,
            has_fundamentals=True,
            max_history_years=10,
            rate_limit_per_minute=0,
            is_official_feed=False,
            is_synthetic=True,
            provenance_tier="synthetic",
            cost="Offline Synthetic",
            limitations=[
                "SYNTHETIC FIXTURES ONLY — never represents real historical market performance",
                "Strictly disabled from live production model promotion",
            ],
        )

    def get_universe_snapshots(
        self,
        as_of: date | None = None,
        include_delisted: bool = True,
    ) -> pd.DataFrame:
        rows: list[dict] = []
        for spec in _SYNTHETIC_UNIVERSE:
            if as_of is not None:
                if spec.listed_date > as_of:
                    continue
                if spec.delisted_date is not None and spec.delisted_date < as_of:
                    continue
            elif not include_delisted and spec.listing_status in {"DELISTED", "MERGED"}:
                continue

            rows.append(
                {
                    "symbol": spec.symbol,
                    "exchange": spec.exchange,
                    "isin": spec.isin,
                    "company_name": spec.company_name,
                    "sector": spec.sector,
                    "industry": spec.industry,
                    "segment": spec.segment,
                    "listing_status": spec.listing_status,
                    "listed_date": spec.listed_date,
                    "delisted_date": spec.delisted_date,
                    "market_cap_category": spec.market_cap_category,
                    "source": SYNTHETIC_PROVIDER_SOURCE,
                    "is_synthetic": True,
                    "is_official_feed": False,
                }
            )
        return pd.DataFrame(rows)

    def get_index_constituents(
        self,
        index_name: str,
        as_of: date | None = None,
    ) -> pd.DataFrame:
        target_index = index_name.strip().upper()
        rows: list[dict] = []
        for entry in _SYNTHETIC_CONSTITUENTS:
            if entry["index_name"] != target_index:
                continue
            eff_from = entry["effective_from"]
            eff_to = entry["effective_to"]
            if as_of is not None:
                if eff_from > as_of or (eff_to is not None and as_of >= eff_to):
                    continue
            rows.append(
                {
                    **entry,
                    "source": SYNTHETIC_PROVIDER_SOURCE,
                    "provenance_tier": "synthetic",
                    "is_synthetic": True,
                    "is_official_feed": False,
                }
            )
        return pd.DataFrame(rows)

    def get_historical_prices(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
        interval: str = "1d",
    ) -> pd.DataFrame:
        key = (symbol.strip().upper(), exchange.strip().upper())
        spec = self._spec_map.get(key)
        if spec is None:
            return pd.DataFrame(
                columns=[
                    "date",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "adjusted_close",
                    "turnover_inr",
                    "deliverable_pct",
                    "upper_circuit",
                    "lower_circuit",
                    "is_suspended",
                    "is_synthetic",
                    "source",
                ]
            )

        eff_start = max(start_date or date(2024, 1, 1), spec.listed_date)
        eff_end = min(end_date or self.default_end_date, spec.delisted_date or self.default_end_date)
        if eff_start > eff_end:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

        dates = _trading_dates(eff_start, eff_end)
        rng = np.random.default_rng(self.seed + sum(ord(ch) for ch in spec.isin))
        px = spec.base_price
        rows: list[dict] = []
        for idx, dt in enumerate(dates):
            shock = float(rng.normal(spec.daily_drift, spec.daily_vol)) if idx > 0 else 0.0
            open_f = max(1.0, px * (1.0 + shock * 0.4))
            close_f = max(1.0, px * (1.0 + shock))
            high_f = max(open_f, close_f) * (1.0 + abs(float(rng.normal(0.0, 0.004))))
            low_f = max(0.5, min(open_f, close_f) * (1.0 - abs(float(rng.normal(0.0, 0.004)))))
            vol = int(25_000 + abs(int(rng.normal(12_000, 3_500))))
            prev_base = px if idx > 0 else close_f

            open_d = _q(open_f, _PX_Q)
            close_d = _q(close_f, _PX_Q)
            high_d = max(open_d, close_d, _q(high_f, _PX_Q))
            low_d = min(open_d, close_d, _q(low_f, _PX_Q))
            upper_d = _q(prev_base * 1.20, _PX_Q)
            lower_d = _q(max(0.05, prev_base * 0.80), _PX_Q)
            if upper_d < lower_d:
                upper_d, lower_d = lower_d, upper_d

            rows.append(
                {
                    "date": dt,
                    "open": open_d,
                    "high": high_d,
                    "low": low_d,
                    "close": close_d,
                    "volume": vol,
                    "adjusted_close": None,
                    "turnover_inr": _q(float(close_d) * vol, _TURN_Q),
                    "deliverable_pct": _q(float(45.0 + (idx % 30)), _TURN_Q),
                    "upper_circuit": upper_d,
                    "lower_circuit": lower_d,
                    "is_suspended": False,
                    "is_synthetic": True,
                    "source": SYNTHETIC_PROVIDER_SOURCE,
                }
            )
            px = float(close_d)
        return pd.DataFrame(rows)

    def get_index_data(
        self,
        index_name: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        clean_idx = index_name.strip().upper()
        base_map = {"SYNTH_NIFTY_50": 22500.0, "SYNTH_SENSEX": 74000.0}
        if clean_idx not in base_map:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

        dates = _trading_dates(start_date or date(2024, 1, 1), end_date or self.default_end_date)
        rng = np.random.default_rng(self.seed + len(clean_idx))
        px = base_map[clean_idx]
        rows: list[dict] = []
        for idx, dt in enumerate(dates):
            shock = float(rng.normal(0.0003, 0.008)) if idx > 0 else 0.0
            open_d = _q(px * (1.0 + shock * 0.3), _PX_Q)
            close_d = _q(px * (1.0 + shock), _PX_Q)
            high_d = max(open_d, close_d, _q(float(close_d) * 1.004, _PX_Q))
            low_d = min(open_d, close_d, _q(float(close_d) * 0.996, _PX_Q))
            rows.append(
                {
                    "date": dt,
                    "open": open_d,
                    "high": high_d,
                    "low": low_d,
                    "close": close_d,
                    "volume": None,
                    "is_synthetic": True,
                    "source": SYNTHETIC_PROVIDER_SOURCE,
                }
            )
            px = float(close_d)
        return pd.DataFrame(rows)

    def search_instruments(self, query: str, exchange: str = "NSE") -> list[dict]:
        q = query.strip().upper()
        exch = exchange.strip().upper()
        out: list[dict] = []
        for spec in _SYNTHETIC_UNIVERSE:
            if spec.exchange != exch:
                continue
            if not q or q in spec.symbol or q in spec.company_name.upper() or q in spec.isin:
                out.append(
                    {
                        "symbol": spec.symbol,
                        "exchange": spec.exchange,
                        "isin": spec.isin,
                        "company_name": spec.company_name,
                        "sector": spec.sector,
                        "listing_status": spec.listing_status,
                        "is_synthetic": True,
                    }
                )
        return out

    def get_corporate_actions(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        """Return deterministic synthetic corporate action rows when enabled, else empty schema."""
        cols = [
            "symbol",
            "exchange",
            "action_type",
            "ex_date",
            "record_date",
            "ratio_numerator",
            "ratio_denominator",
            "cash_amount",
            "notes",
            "is_synthetic",
            "is_official_feed",
            "provenance_tier",
            "source",
        ]
        if not self.include_sample_corporate_actions:
            return pd.DataFrame(columns=cols)

        sym = symbol.strip().upper()
        exch = exchange.strip().upper()
        fixtures: list[dict[str, Any]] = [
            {
                "symbol": "SYNTH_ALPHA",
                "exchange": "NSE",
                "action_type": "SPLIT",
                "ex_date": date(2024, 7, 15),
                "record_date": date(2024, 7, 15),
                "ratio_numerator": Decimal("2.000000"),
                "ratio_denominator": Decimal("1.000000"),
                "cash_amount": None,
                "notes": "Synthetic 2-for-1 split fixture",
                "is_synthetic": True,
                "is_official_feed": False,
                "provenance_tier": "synthetic",
                "source": SYNTHETIC_PROVIDER_SOURCE,
            },
            {
                "symbol": "SYNTH_ALPHA",
                "exchange": "NSE",
                "action_type": "DIVIDEND",
                "ex_date": date(2024, 11, 18),
                "record_date": date(2024, 11, 19),
                "ratio_numerator": None,
                "ratio_denominator": None,
                "cash_amount": Decimal("10.0000"),
                "notes": "Synthetic interim dividend fixture",
                "is_synthetic": True,
                "is_official_feed": False,
                "provenance_tier": "synthetic",
                "source": SYNTHETIC_PROVIDER_SOURCE,
            },
        ]
        filtered = [
            r
            for r in fixtures
            if r["symbol"] == sym
            and r["exchange"] == exch
            and (start_date is None or r["ex_date"] >= start_date)
            and (end_date is None or r["ex_date"] <= end_date)
        ]
        return pd.DataFrame(filtered, columns=cols)

    def get_point_in_time_fundamentals(
        self,
        symbol: str,
        exchange: str = "NSE",
        as_of: date | None = None,
        *,
        is_consolidated: bool = True,
    ) -> pd.DataFrame:
        """Return synthetic revision-aware fundamentals strictly tagged `is_synthetic=True`."""
        from datetime import UTC, datetime

        from backend.app.data.ingestion.fundamental_loader import select_point_in_time_fundamentals

        sym = symbol.strip().upper()
        exch = exchange.strip().upper()
        if (sym, exch) not in self._spec_map:
            return pd.DataFrame()

        sample = [
            {
                "symbol": sym,
                "exchange": exch,
                "fiscal_year": 2024,
                "fiscal_quarter": None,
                "filing_revision": 1,
                "is_consolidated": is_consolidated,
                "is_restated": False,
                "is_synthetic": True,
                "is_official_feed": False,
                "period_end_date": date(2024, 3, 31),
                "published_at": datetime(2024, 5, 16, 11, 0, tzinfo=UTC),
                "revenue": Decimal("42000.00"),
                "gross_profit": Decimal("18000.00"),
                "operating_profit": Decimal("11000.00"),
                "net_profit": Decimal("7800.00"),
                "total_assets": Decimal("62000.00"),
                "current_assets": Decimal("24000.00"),
                "current_liabilities": Decimal("10000.00"),
                "long_term_debt": Decimal("4000.00"),
                "total_liabilities": Decimal("18000.00"),
                "retained_earnings": Decimal("29000.00"),
                "operating_cash_flow": Decimal("9200.00"),
                "shares_outstanding": Decimal("1000000.00"),
                "eps": Decimal("7.8000"),
                "roe": Decimal("17.7300"),
                "pe_ratio": Decimal("21.0000"),
                "source": SYNTHETIC_PROVIDER_SOURCE,
            }
        ]
        cutoff = as_of or self.default_end_date
        selected, _ = select_point_in_time_fundamentals(
            sample,
            cutoff,
            consolidation_mode="consolidated" if is_consolidated else "standalone",
            include_synthetic=True,
        )
        return pd.DataFrame(selected)

    def get_historical_market_cap(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        """Return deterministic synthetic historical shares & INR market cap."""
        px_df = self.get_historical_prices(symbol, exchange, start_date=start_date, end_date=end_date)
        if px_df.empty:
            return pd.DataFrame(
                columns=[
                    "trading_date",
                    "shares_outstanding",
                    "market_cap_inr",
                    "source",
                    "is_synthetic",
                    "is_official_feed",
                ]
            )
        shares = 1_000_000
        rows = [
            {
                "trading_date": row["date"],
                "shares_outstanding": shares,
                "market_cap_inr": (Decimal(str(row["close"])) * Decimal(shares)).quantize(
                    _TURN_Q, rounding=ROUND_HALF_UP
                ),
                "source": SYNTHETIC_PROVIDER_SOURCE,
                "provenance_tier": "synthetic",
                "is_synthetic": True,
                "is_official_feed": False,
            }
            for row in px_df.to_dict(orient="records")
        ]
        return pd.DataFrame(rows)

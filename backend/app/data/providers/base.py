"""StockPile — Market Data Provider Abstractions"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date

import pandas as pd


@dataclass
class ProviderInfo:
    """Metadata about a data provider's capabilities and provenance limitations."""

    name: str
    description: str
    supported_exchanges: list[str]
    has_realtime: bool = False
    has_historical: bool = True
    has_fundamentals: bool = False
    max_history_years: int = 10
    rate_limit_per_minute: int = 60
    is_official_feed: bool = False
    is_synthetic: bool = False
    provenance_tier: str = "local_unverified"
    cost: str = "Free"
    limitations: list[str] = field(default_factory=list)


class MarketDataProvider(ABC):
    """Abstract base for all market data providers.

    Every concrete provider must implement these methods and report
    its capabilities honestly via get_provider_info().
    """

    @abstractmethod
    def get_provider_info(self) -> ProviderInfo:
        """Return provider capabilities, limitations, and data freshness."""
        ...

    @abstractmethod
    def get_historical_prices(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
        interval: str = "1d",
    ) -> pd.DataFrame:
        """Fetch historical OHLCV data.

        Returns DataFrame with columns:
            date, open, high, low, close, volume, adjusted_close
        """
        ...

    @abstractmethod
    def get_index_data(
        self,
        index_name: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        """Fetch historical data for a market index."""
        ...

    @abstractmethod
    def search_instruments(self, query: str, exchange: str = "NSE") -> list[dict]:
        """Search for instruments by name or symbol."""
        ...


class HistoricalUniverseProvider(ABC):
    """Contract for survivorship-aware listed/delisted equity universe metadata."""

    @abstractmethod
    def get_universe_snapshots(
        self,
        as_of: date | None = None,
        include_delisted: bool = True,
    ) -> pd.DataFrame:
        """Return equity universe metadata (symbol, exchange, isin, listing_status, listed_date, delisted_date)."""
        ...


class IndexMembershipProvider(ABC):
    """Contract for point-in-time index constituent membership intervals `[effective_from, effective_to)`."""

    @abstractmethod
    def get_index_constituents(
        self,
        index_name: str,
        as_of: date | None = None,
    ) -> pd.DataFrame:
        """Return constituent membership intervals for an index."""
        ...


class CorporateActionProvider(ABC):
    """Contract for corporate action events."""

    @abstractmethod
    def get_corporate_actions(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        """Return corporate action event schedule (split, bonus, dividend, rights, merger, symbol_change)."""
        ...


class PointInTimeFundamentalProvider(ABC):
    """Contract for revision-aware point-in-time fundamental statements."""

    @abstractmethod
    def get_point_in_time_fundamentals(
        self,
        symbol: str,
        exchange: str = "NSE",
        as_of: date | None = None,
        *,
        is_consolidated: bool = True,
    ) -> pd.DataFrame:
        """Return filing-revision-aware fundamentals strictly visible on or before `as_of`."""
        ...


class HistoricalMarketCapProvider(ABC):
    """Contract for point-in-time historical shares outstanding and INR market cap."""

    @abstractmethod
    def get_historical_market_cap(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        """Return dated `(trading_date, shares_outstanding, market_cap_inr)` records."""
        ...


class FundamentalDataProvider(ABC):
    """Abstract base for fundamental/financial data providers."""

    @abstractmethod
    def get_financial_statements(
        self, symbol: str, exchange: str = "NSE", periods: int = 8
    ) -> dict:
        """Fetch financial statements (income, balance sheet, cash flow)."""
        ...

    @abstractmethod
    def get_key_metrics(self, symbol: str, exchange: str = "NSE") -> dict:
        """Fetch key financial metrics and ratios."""
        ...

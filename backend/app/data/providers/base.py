"""ArthNex AI — Market Data Provider Abstractions"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import pandas as pd


@dataclass
class ProviderInfo:
    """Metadata about a data provider's capabilities and limitations."""
    name: str
    description: str
    supported_exchanges: list[str]
    has_realtime: bool = False
    has_historical: bool = True
    has_fundamentals: bool = False
    max_history_years: int = 10
    rate_limit_per_minute: int = 60
    is_official_feed: bool = False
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
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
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
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """Fetch historical data for a market index."""
        ...

    @abstractmethod
    def search_instruments(self, query: str, exchange: str = "NSE") -> list[dict]:
        """Search for instruments by name or symbol."""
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

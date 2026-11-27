"""ArthNex AI — NSE Data Provider (Bhavcopy / CSV Ingestion)

Provides instrument lists and historical data from publicly available
NSE CSV files. This is a stub that handles bhavcopy-style data loading.
Full live-feed integration requires NSE data licensing.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

import pandas as pd

from .base import MarketDataProvider, ProviderInfo

logger = logging.getLogger(__name__)


class NSEDataProvider(MarketDataProvider):
    """NSE bhavcopy and instrument-list provider.

    Downloads and parses NSE CSV files for instrument discovery and
    end-of-day data. Does NOT provide real-time feeds.
    """

    def get_provider_info(self) -> ProviderInfo:
        return ProviderInfo(
            name="NSE India",
            description="End-of-day data from NSE bhavcopy files",
            supported_exchanges=["NSE"],
            has_realtime=False,
            has_historical=True,
            has_fundamentals=False,
            max_history_years=5,
            rate_limit_per_minute=10,
            is_official_feed=True,
            cost="Free (public data)",
            limitations=[
                "End-of-day only — no intraday data",
                "Requires downloading CSV files from NSE",
                "Subject to NSE data usage policy",
                "Rate limited to avoid overloading NSE servers",
                "Historical bhavcopy availability varies",
            ],
        )

    def get_historical_prices(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        interval: str = "1d",
    ) -> pd.DataFrame:
        """Load prices from stored bhavcopy data.

        In the MVP, this loads from pre-downloaded CSV files.
        A production version would fetch from NSE's archives.
        """
        logger.info(
            f"NSE provider: get_historical_prices for {symbol} "
            f"({start_date} to {end_date}) — stub returning empty"
        )
        # TODO: Implement bhavcopy CSV parsing
        return pd.DataFrame(
            columns=["date", "open", "high", "low", "close", "volume", "source"]
        )

    def get_index_data(
        self,
        index_name: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """Load index data from NSE index archives."""
        logger.info(f"NSE provider: get_index_data for {index_name} — stub")
        return pd.DataFrame(
            columns=["date", "open", "high", "low", "close", "volume"]
        )

    def search_instruments(self, query: str, exchange: str = "NSE") -> list[dict]:
        """Search NSE instrument list."""
        logger.info(f"NSE provider: search_instruments '{query}' — stub")
        return []

    def load_equity_list(self, csv_path: str) -> pd.DataFrame:
        """Load NSE equity list from downloaded CSV.

        The NSE publishes a list of all listed equities at:
        https://www.nseindia.com/market-data/securities-available-for-trading

        Download the CSV and pass the path here.
        """
        try:
            df = pd.read_csv(csv_path)
            # Standardize column names
            col_map = {
                "SYMBOL": "symbol",
                "NAME OF COMPANY": "company_name",
                " NAME OF COMPANY": "company_name",
                "ISIN NUMBER": "isin",
                " ISIN NUMBER": "isin",
                " SERIES": "series",
                "SERIES": "series",
            }
            df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

            # Filter for EQ series
            if "series" in df.columns:
                df = df[df["series"].str.strip() == "EQ"]

            logger.info(f"Loaded {len(df)} instruments from {csv_path}")
            return df
        except Exception as e:
            logger.error(f"Failed to load NSE equity list: {e}")
            return pd.DataFrame()

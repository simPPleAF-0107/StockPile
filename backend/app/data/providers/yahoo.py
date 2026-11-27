"""ArthNex AI — Yahoo Finance Provider (Research & Prototyping ONLY)

WARNING: yfinance is NOT an official NSE/BSE data feed. It should not be
treated as a reliable production data source. Data may be delayed,
incomplete, or unavailable without notice. Use only for research,
backtesting, and prototype development.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Optional

import pandas as pd
import yfinance as yf
from tenacity import retry, stop_after_attempt, wait_exponential

from .base import MarketDataProvider, ProviderInfo

logger = logging.getLogger(__name__)

# Symbol mapping for Indian exchanges
_EXCHANGE_SUFFIX = {"NSE": ".NS", "BSE": ".BO"}

_INDEX_SYMBOLS = {
    "NIFTY_50": "^NSEI",
    "NIFTY_500": "^CRSLDX",
    "SENSEX": "^BSESN",
    "NIFTY_BANK": "^NSEBANK",
    "NIFTY_IT": "^CNXIT",
    "NIFTY_MIDCAP_100": "NIFTY_MIDCAP_100.NS",
    "INDIA_VIX": "^INDIAVIX",
}


class YahooFinanceProvider(MarketDataProvider):
    """Yahoo Finance adapter for research and prototyping.

    Maps NSE/BSE symbols to Yahoo Finance tickers and provides
    standardized OHLCV data. NOT for production use.
    """

    def get_provider_info(self) -> ProviderInfo:
        return ProviderInfo(
            name="Yahoo Finance",
            description="Unofficial historical data for research/prototyping",
            supported_exchanges=["NSE", "BSE"],
            has_realtime=False,
            has_historical=True,
            has_fundamentals=True,
            max_history_years=20,
            rate_limit_per_minute=30,
            is_official_feed=False,
            cost="Free",
            limitations=[
                "NOT an official exchange feed",
                "Data may be delayed or incomplete",
                "No guaranteed uptime or accuracy",
                "Subject to rate limiting",
                "Corporate actions may not be fully adjusted",
                "Should not be used for live trading decisions",
            ],
        )

    def _to_yahoo_symbol(self, symbol: str, exchange: str = "NSE") -> str:
        """Convert NSE/BSE symbol to Yahoo Finance ticker."""
        suffix = _EXCHANGE_SUFFIX.get(exchange.upper(), ".NS")
        # If already has suffix, return as-is
        if symbol.endswith((".NS", ".BO")):
            return symbol
        return f"{symbol}{suffix}"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    def get_historical_prices(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        interval: str = "1d",
    ) -> pd.DataFrame:
        """Fetch historical OHLCV from Yahoo Finance.

        Args:
            symbol: Stock symbol (e.g., 'RELIANCE', 'TCS')
            exchange: 'NSE' or 'BSE'
            start_date: Start date (default: 5 years ago)
            end_date: End date (default: today)
            interval: '1d', '1wk', '1mo'

        Returns:
            DataFrame with: date, open, high, low, close, volume,
                           adjusted_close, source, retrieved_at
        """
        yahoo_symbol = self._to_yahoo_symbol(symbol, exchange)
        ticker = yf.Ticker(yahoo_symbol)

        kwargs = {"interval": interval, "auto_adjust": False}
        if start_date and end_date:
            kwargs["start"] = start_date.isoformat()
            kwargs["end"] = end_date.isoformat()
        else:
            kwargs["period"] = "5y"

        df = ticker.history(**kwargs)

        if df.empty:
            logger.warning(f"No data returned for {yahoo_symbol}")
            return pd.DataFrame()

        df = df.reset_index()

        # Standardize column names
        col_map = {
            "Date": "date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
            "Adj Close": "adjusted_close",
        }
        df = df.rename(columns=col_map)

        # Keep only standard columns
        keep_cols = ["date", "open", "high", "low", "close", "volume", "adjusted_close"]
        available = [c for c in keep_cols if c in df.columns]
        df = df[available]

        # Convert date to date type
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.date

        # Add provenance
        df["source"] = "yfinance"
        df["retrieved_at"] = datetime.now(timezone.utc)
        df["symbol"] = symbol
        df["exchange"] = exchange

        logger.info(
            f"Fetched {len(df)} rows for {yahoo_symbol} "
            f"({df['date'].min()} to {df['date'].max()})"
        )
        return df

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    def get_index_data(
        self,
        index_name: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> pd.DataFrame:
        """Fetch index data (Nifty 50, Sensex, etc.)."""
        yahoo_symbol = _INDEX_SYMBOLS.get(
            index_name.upper().replace(" ", "_"),
            index_name,
        )
        ticker = yf.Ticker(yahoo_symbol)

        kwargs = {"interval": "1d", "auto_adjust": False}
        if start_date and end_date:
            kwargs["start"] = start_date.isoformat()
            kwargs["end"] = end_date.isoformat()
        else:
            kwargs["period"] = "5y"

        df = ticker.history(**kwargs)
        if df.empty:
            return pd.DataFrame()

        df = df.reset_index()
        col_map = {
            "Date": "date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
        df = df.rename(columns=col_map)
        keep = ["date", "open", "high", "low", "close", "volume"]
        df = df[[c for c in keep if c in df.columns]]
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.date

        df["index_name"] = index_name
        df["source"] = "yfinance"
        return df

    def search_instruments(self, query: str, exchange: str = "NSE") -> list[dict]:
        """Basic instrument search using yfinance."""
        try:
            results = []
            # yfinance doesn't have a great search API, try direct lookup
            for suffix in [".NS", ".BO"]:
                try:
                    ticker = yf.Ticker(f"{query}{suffix}")
                    info = ticker.info
                    if info and info.get("symbol"):
                        results.append({
                            "symbol": query,
                            "exchange": "NSE" if suffix == ".NS" else "BSE",
                            "name": info.get("longName", info.get("shortName", query)),
                            "sector": info.get("sector", ""),
                            "industry": info.get("industry", ""),
                            "market_cap": info.get("marketCap", 0),
                        })
                except Exception:
                    continue
            return results
        except Exception as e:
            logger.error(f"Search failed for '{query}': {e}")
            return []

    def get_stock_info(self, symbol: str, exchange: str = "NSE") -> dict:
        """Get detailed stock information including fundamentals."""
        yahoo_symbol = self._to_yahoo_symbol(symbol, exchange)
        try:
            ticker = yf.Ticker(yahoo_symbol)
            info = ticker.info or {}
            return {
                "symbol": symbol,
                "exchange": exchange,
                "name": info.get("longName", ""),
                "sector": info.get("sector", ""),
                "industry": info.get("industry", ""),
                "market_cap": info.get("marketCap"),
                "pe_ratio": info.get("trailingPE"),
                "pb_ratio": info.get("priceToBook"),
                "dividend_yield": info.get("dividendYield"),
                "eps": info.get("trailingEps"),
                "roe": info.get("returnOnEquity"),
                "debt_to_equity": info.get("debtToEquity"),
                "revenue": info.get("totalRevenue"),
                "net_income": info.get("netIncomeToCommon"),
                "free_cash_flow": info.get("freeCashflow"),
                "book_value": info.get("bookValue"),
                "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
                "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
                "source": "yfinance",
                "disclaimer": "Research data only. Not an official exchange feed.",
            }
        except Exception as e:
            logger.error(f"Failed to fetch info for {yahoo_symbol}: {e}")
            return {"symbol": symbol, "exchange": exchange, "error": str(e)}

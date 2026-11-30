"""
StockPile — Offline Local CSV Provider Adapter (Stage 1.1)

Implements the provider interfaces strictly over caller-supplied CSV text or
local file payloads with zero external network calls and explicit `local_unverified`
(`is_official_feed=False`) provenance defaults.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from backend.app.data.ingestion.csv_loader import (
    parse_corporate_actions_csv,
    parse_fundamentals_csv,
    parse_index_constituents_csv,
    parse_index_ohlcv_csv,
    parse_market_cap_csv,
    parse_ohlcv_csv,
    parse_universe_csv,
)
from backend.app.data.ingestion.fundamental_loader import select_point_in_time_fundamentals

from .base import (
    CorporateActionProvider,
    HistoricalMarketCapProvider,
    HistoricalUniverseProvider,
    IndexMembershipProvider,
    MarketDataProvider,
    PointInTimeFundamentalProvider,
    ProviderInfo,
)


class LocalCSVDataProvider(
    MarketDataProvider,
    HistoricalUniverseProvider,
    IndexMembershipProvider,
    CorporateActionProvider,
    PointInTimeFundamentalProvider,
    HistoricalMarketCapProvider,
):
    """Purely local CSV-backed adapter (`is_official_feed=False` unless verified separately)."""

    def __init__(self, source_label: str = "local_csv_unverified"):
        clean = source_label.strip()
        if not clean:
            raise ValueError("source_label must be non-empty")
        self.source_label = clean
        self._universe_csv: str | None = None
        self._constituents_csv: str | None = None
        self._price_csvs: dict[tuple[str, str], str] = {}
        self._index_csv: str | None = None
        self._corporate_actions_csv: str | None = None
        self._fundamentals_csvs: dict[tuple[str, str], str] = {}
        self._market_cap_csvs: dict[tuple[str, str], str] = {}

    def get_provider_info(self) -> ProviderInfo:
        return ProviderInfo(
            name=f"Local CSV Adapter ({self.source_label})",
            description="Offline local CSV file/payload adapter without external HTTP fetching.",
            supported_exchanges=["NSE", "BSE"],
            has_realtime=False,
            has_historical=True,
            has_fundamentals=bool(self._fundamentals_csvs),
            max_history_years=25,
            rate_limit_per_minute=0,
            is_official_feed=False,
            is_synthetic=False,
            provenance_tier="local_unverified",
            cost="Local File",
            limitations=[
                "Local CSV input — not automatically verified as an official exchange feed",
                "Zero external network access",
            ],
        )

    @staticmethod
    def _read_text_or_path(*, csv_text: str | None = None, file_path: str | Path | None = None) -> str:
        if csv_text is not None:
            return csv_text
        if file_path is not None:
            return Path(file_path).read_text(encoding="utf-8")
        raise ValueError("Provide either csv_text or file_path")

    def register_universe_csv(
        self, *, csv_text: str | None = None, file_path: str | Path | None = None
    ) -> None:
        self._universe_csv = self._read_text_or_path(csv_text=csv_text, file_path=file_path)

    def register_constituents_csv(
        self, *, csv_text: str | None = None, file_path: str | Path | None = None
    ) -> None:
        self._constituents_csv = self._read_text_or_path(csv_text=csv_text, file_path=file_path)

    def register_price_csv(
        self,
        symbol: str,
        exchange: str = "NSE",
        *,
        csv_text: str | None = None,
        file_path: str | Path | None = None,
    ) -> None:
        key = (symbol.strip().upper(), exchange.strip().upper())
        self._price_csvs[key] = self._read_text_or_path(csv_text=csv_text, file_path=file_path)

    def register_index_csv(
        self, *, csv_text: str | None = None, file_path: str | Path | None = None
    ) -> None:
        self._index_csv = self._read_text_or_path(csv_text=csv_text, file_path=file_path)

    def register_corporate_actions_csv(
        self, *, csv_text: str | None = None, file_path: str | Path | None = None
    ) -> None:
        self._corporate_actions_csv = self._read_text_or_path(
            csv_text=csv_text, file_path=file_path
        )

    def register_fundamentals_csv(
        self,
        symbol: str,
        exchange: str = "NSE",
        *,
        csv_text: str | None = None,
        file_path: str | Path | None = None,
    ) -> None:
        key = (symbol.strip().upper(), exchange.strip().upper())
        self._fundamentals_csvs[key] = self._read_text_or_path(
            csv_text=csv_text, file_path=file_path
        )

    def register_market_cap_csv(
        self,
        symbol: str,
        exchange: str = "NSE",
        *,
        csv_text: str | None = None,
        file_path: str | Path | None = None,
    ) -> None:
        key = (symbol.strip().upper(), exchange.strip().upper())
        self._market_cap_csvs[key] = self._read_text_or_path(
            csv_text=csv_text, file_path=file_path
        )

    def get_universe_snapshots(
        self,
        as_of: date | None = None,
        include_delisted: bool = True,
    ) -> pd.DataFrame:
        if self._universe_csv is None:
            return pd.DataFrame()
        parsed = parse_universe_csv(self._universe_csv)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        rows = []
        for row in parsed.valid_rows:
            listed = row["listed_date"]
            delisted = row["delisted_date"]
            if as_of is not None:
                if listed is not None and listed > as_of:
                    continue
                if delisted is not None:
                    if delisted < as_of:
                        continue
                elif row["listing_status"].value in {"DELISTED", "MERGED"}:
                    continue
            elif not include_delisted and row["listing_status"].value in {"DELISTED", "MERGED"}:
                continue
            rows.append(
                {
                    **row,
                    "exchange": row["exchange"].value,
                    "listing_status": row["listing_status"].value,
                    "source": self.source_label,
                    "provenance_tier": "local_unverified",
                    "is_official_feed": False,
                    "is_synthetic": False,
                }
            )
        return pd.DataFrame(rows)

    def get_index_constituents(
        self,
        index_name: str,
        as_of: date | None = None,
    ) -> pd.DataFrame:
        if self._constituents_csv is None:
            return pd.DataFrame()
        parsed = parse_index_constituents_csv(self._constituents_csv)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        target = index_name.strip().upper()
        rows = []
        for row in parsed.valid_rows:
            if row["index_name"] != target:
                continue
            eff_from = row["effective_from"]
            eff_to = row["effective_to"]
            if as_of is not None and (eff_from > as_of or (eff_to is not None and as_of >= eff_to)):
                continue
            rows.append(
                {
                    **row,
                    "exchange": row["exchange"].value,
                    "source": self.source_label,
                    "provenance_tier": "local_unverified",
                    "is_official_feed": False,
                    "is_synthetic": False,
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
        raw = self._price_csvs.get((symbol.strip().upper(), exchange.strip().upper()))
        if raw is None:
            return pd.DataFrame()
        parsed = parse_ohlcv_csv(raw)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        rows = [
            row
            for row in parsed.valid_rows
            if (start_date is None or row["date"] >= start_date)
            and (end_date is None or row["date"] <= end_date)
        ]
        return pd.DataFrame(rows)

    def get_index_data(
        self,
        index_name: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        if self._index_csv is None:
            return pd.DataFrame()
        parsed = parse_index_ohlcv_csv(self._index_csv)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        target = index_name.strip().upper()
        rows = [
            row
            for row in parsed.valid_rows
            if row["index_name"] == target
            and (start_date is None or row["date"] >= start_date)
            and (end_date is None or row["date"] <= end_date)
        ]
        return pd.DataFrame(rows)

    def search_instruments(self, query: str, exchange: str = "NSE") -> list[dict]:
        df = self.get_universe_snapshots()
        if df.empty:
            return []
        q = query.strip().upper()
        exch = exchange.strip().upper()
        sub = df[df["exchange"] == exch]
        if q:
            mask = (
                sub["symbol"].str.contains(q, na=False)
                | sub["company_name"].str.upper().str.contains(q, na=False)
                | sub["isin"].str.contains(q, na=False)
            )
            sub = sub[mask]
        return [{str(k): v for k, v in row.items()} for row in sub.to_dict(orient="records")]

    def get_corporate_actions(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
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
            "source",
            "provenance_tier",
            "is_official_feed",
            "is_synthetic",
        ]
        if self._corporate_actions_csv is None:
            return pd.DataFrame(columns=cols)
        parsed = parse_corporate_actions_csv(self._corporate_actions_csv)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        sym = symbol.strip().upper()
        exch = exchange.strip().upper()
        rows = []
        for row in parsed.valid_rows:
            row_sym = row.get("symbol")
            row_exch = row["exchange"].value
            if row_sym is not None and row_sym != sym:
                continue
            if row_exch != exch:
                continue
            ex_d = row["ex_date"]
            if start_date is not None and ex_d < start_date:
                continue
            if end_date is not None and ex_d > end_date:
                continue
            rows.append(
                {
                    "symbol": row_sym or sym,
                    "exchange": row_exch,
                    "action_type": row["action_type"].value,
                    "ex_date": ex_d,
                    "record_date": row["record_date"],
                    "ratio_numerator": row["ratio_numerator"],
                    "ratio_denominator": row["ratio_denominator"],
                    "cash_amount": row["cash_amount"],
                    "notes": row["notes"],
                    "source": self.source_label,
                    "provenance_tier": "local_unverified",
                    "is_official_feed": False,
                    "is_synthetic": False,
                }
            )
        return pd.DataFrame(rows, columns=cols)

    def get_point_in_time_fundamentals(
        self,
        symbol: str,
        exchange: str = "NSE",
        as_of: date | None = None,
        *,
        is_consolidated: bool = True,
    ) -> pd.DataFrame:
        raw = self._fundamentals_csvs.get((symbol.strip().upper(), exchange.strip().upper()))
        if raw is None:
            return pd.DataFrame()
        parsed = parse_fundamentals_csv(raw)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        cutoff = as_of or date.today()
        selected, _ = select_point_in_time_fundamentals(
            parsed.valid_rows,
            cutoff,
            consolidation_mode="consolidated" if is_consolidated else "standalone",
            include_synthetic=False,
        )
        return pd.DataFrame(
            [
                {
                    **row,
                    "source": self.source_label,
                    "provenance_tier": "local_unverified",
                    "is_official_feed": False,
                    "is_synthetic": False,
                }
                for row in selected
            ]
        )

    def get_historical_market_cap(
        self,
        symbol: str,
        exchange: str = "NSE",
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> pd.DataFrame:
        raw = self._market_cap_csvs.get((symbol.strip().upper(), exchange.strip().upper()))
        if raw is None:
            return pd.DataFrame()
        parsed = parse_market_cap_csv(raw)
        if parsed.errors:
            raise ValueError("; ".join(parsed.errors))
        rows = [
            {
                **row,
                "source": self.source_label,
                "provenance_tier": "local_unverified",
                "is_official_feed": False,
                "is_synthetic": False,
            }
            for row in parsed.valid_rows
            if (start_date is None or row["trading_date"] >= start_date)
            and (end_date is None or row["trading_date"] <= end_date)
        ]
        return pd.DataFrame(rows)

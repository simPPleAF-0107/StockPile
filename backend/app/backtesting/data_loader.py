"""
StockPile — Stage 1.3 Point-in-Time Historical Data Loader & Causal Market View

Enforces strict point-in-time data boundaries:
- Simulation trading dates come from observed DB/dataset market sessions
  (never assuming the 2024-2027 NSE holiday list covers all historical years).
- Never filters by current mutable `Instrument.active`; uses historical
  `[listed_date, delisted_date]` lifecycle and `[effective_from, effective_to)`
  index membership intervals.
- Enforces `allow_legacy_without_published_at=False` on fundamental queries.
- Slices prices, corporate actions, market caps, and benchmark series strictly
  at `<= as_of_date`, computing causal split-adjusted `ADV_20[t_k]`.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

import pandas as pd
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.data.ingestion.fundamental_loader import select_point_in_time_fundamentals
from backend.app.data.ingestion.universe import is_instrument_eligible_on_date
from backend.app.data.normalization.adjuster import (
    _FACTOR_Q,
    _PX_DEC_4,
    _TURN_DEC_2,
    NORMALIZATION_METHODOLOGY_VERSION,
    adjust_ohlcv_as_of,
)
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    IndexConstituent,
    Instrument,
    ListingStatus,
)
from backend.app.database.models.market_data import (
    CorporateAction,
    CorporateActionType,
    IngestionBatch,
    MarketCapHistory,
    MarketIndex,
    MarketPrice,
)
from backend.app.portfolio.manager import PRICE_QUANT, quantize_decimal

from .types import (
    BacktestConfig,
    BatchProvenance,
    CorporateActionEvent,
    FundamentalRecord,
    HistoricalDataset,
    IndexBar,
    IndexMembershipInterval,
    InstrumentMeta,
    MarketCapRecord,
    PriceBar,
    UniverseSpec,
)

_CALENDAR = IndianMarketCalendar()
MAX_UNIVERSE_INSTRUMENTS = 500
_BENCHMARK_ALIASES: dict[str, tuple[str, ...]] = {
    "NIFTY 50": ("NIFTY 50", "NIFTY_50", "^NSEI"),
    "NIFTY_50": ("NIFTY 50", "NIFTY_50", "^NSEI"),
    "^NSEI": ("NIFTY 50", "NIFTY_50", "^NSEI"),
    "SENSEX": ("SENSEX", "^BSESN"),
    "^BSESN": ("SENSEX", "^BSESN"),
}
_VIX_ALIASES: tuple[str, ...] = ("INDIA_VIX", "INDIA VIX", "^INDIAVIX")
_FUNDAMENTAL_NUMERIC_COLS: tuple[str, ...] = (
    "revenue",
    "gross_profit",
    "operating_profit",
    "net_profit",
    "eps",
    "total_assets",
    "current_assets",
    "current_liabilities",
    "long_term_debt",
    "total_liabilities",
    "retained_earnings",
    "operating_cash_flow",
    "shares_outstanding",
    "book_value",
    "roe",
    "roce",
    "debt_to_equity",
    "operating_margin",
    "free_cash_flow",
    "promoter_holding_pct",
    "promoter_pledge_pct",
    "dividend_yield",
    "pe_ratio",
    "pb_ratio",
    "ev_ebitda",
    "current_ratio",
    "interest_coverage",
)
_OPTIONAL_EXTENDED_FUND_COLS: tuple[str, ...] = (
    "total_equity",
    "ebit",
    "ebitda",
    "total_debt",
    "cash_and_equivalents",
)


@dataclass(frozen=True)
class BarLiquidityRecord:
    """Supplemental raw liquidity/delivery metrics preserved per `(instrument_id, trading_date)`."""

    turnover_inr: Decimal | None = None
    deliverable_pct: Decimal | None = None


@dataclass(frozen=True)
class ResearchDatasetBundle:
    """Extended DB load bundle adding liquidity/delivery & volatility context onto `HistoricalDataset`."""

    dataset: HistoricalDataset
    bar_liquidity_by_instrument: dict[int, dict[date, BarLiquidityRecord]] = field(default_factory=dict)
    vix_bars: dict[date, IndexBar] = field(default_factory=dict)
    benchmark_return_type: str = "PRI"


def _optional_float(val: Any) -> float | None:
    return float(val) if val is not None else None


def _extract_fundamental_metrics(row: Fundamental) -> dict[str, Any]:
    metrics: dict[str, Any] = {
        col: _optional_float(getattr(row, col, None))
        for col in _FUNDAMENTAL_NUMERIC_COLS
    }
    for opt_col in _OPTIONAL_EXTENDED_FUND_COLS:
        val = getattr(row, opt_col, None)
        if val is not None:
            metrics[opt_col] = float(val)
    metrics["monetary_unit"] = getattr(row, "monetary_unit", None) or "INR"
    metrics["source"] = row.source
    return metrics


def resolve_trading_sessions(
    dataset: HistoricalDataset,
    start_date: date,
    end_date: date,
    universe: UniverseSpec,
) -> tuple[list[date], list[str]]:
    """Derive chronological trading sessions strictly from observed dataset bars.

    Does not inject phantom sessions or omit weekend special sessions (e.g. Muhurat
    Trading) using the bounded 2024-2027 static calendar. Emits auxiliary calendar
    warnings when dates lie outside 2024-2027 or diverge from `IndianMarketCalendar`.
    """
    warnings: list[str] = []
    if start_date > end_date:
        raise ValueError(f"start_date ({start_date}) cannot exceed end_date ({end_date})")

    bench_dates = {
        d
        for d, b in dataset.benchmark_bars.items()
        if start_date <= d <= end_date and (universe.include_synthetic or not b.is_synthetic)
    }

    target_iids = set(universe.instrument_ids) if universe.mode == "explicit_instruments" else None
    equity_dates: set[date] = set()
    for iid, bars in dataset.bars_by_instrument.items():
        if target_iids is not None and iid not in target_iids:
            continue
        meta = dataset.instruments.get(iid)
        if meta is not None and meta.is_synthetic and not universe.include_synthetic:
            continue
        for d, b in bars.items():
            if start_date <= d <= end_date and (universe.include_synthetic or not b.is_synthetic):
                equity_dates.add(d)

    sessions = sorted(bench_dates | equity_dates)
    if start_date < date(2024, 1, 1) or end_date > date(2027, 12, 31):
        warnings.append(
            "Backtest window extends outside NSE_HOLIDAYS 2024-2027; "
            "simulation calendar driven strictly by observed dataset trading sessions"
        )
    non_cal_sessions = [d for d in sessions if not _CALENDAR.is_trading_day(d)]
    if non_cal_sessions:
        warnings.append(
            f"Observed {len(non_cal_sessions)} market session(s) outside static weekday/holiday "
            f"calendar (e.g. special session {non_cal_sessions[0].isoformat()})"
        )
    return sessions, warnings


def find_unsupported_actions_in_window(
    dataset: HistoricalDataset,
    *,
    universe: UniverseSpec,
    window_start: date,
    end_date: date,
) -> list[dict[str, Any]]:
    """Detect any RIGHTS or MERGER events touching instruments in the selected universe."""
    candidate_iids: set[int]
    if universe.mode == "explicit_instruments":
        candidate_iids = set(universe.instrument_ids)
    elif universe.mode == "index_constituents" and universe.index_name:
        clean_idx = universe.index_name.strip().upper()
        candidate_iids = {
            ic.instrument_id
            for ic in dataset.index_constituents
            if ic.index_name.strip().upper() == clean_idx
            and (universe.include_synthetic or not ic.is_synthetic)
            and ic.effective_from <= end_date
            and (ic.effective_to is None or ic.effective_to > window_start)
        }
    else:
        candidate_iids = set(dataset.instruments.keys())

    findings: list[dict[str, Any]] = []
    for iid in sorted(candidate_iids):
        meta = dataset.instruments.get(iid)
        if meta is None:
            continue
        if meta.is_synthetic and not universe.include_synthetic:
            continue
        if meta.delisted_date is not None and meta.delisted_date < window_start:
            continue
        if meta.listed_date is not None and meta.listed_date > end_date:
            continue

        bars = dataset.bars_by_instrument.get(iid, {})
        first_bar_date = min(bars.keys()) if bars else None
        for act in dataset.corporate_actions_by_instrument.get(iid, ()):
            if act.is_synthetic and not universe.include_synthetic:
                continue
            if act.action_type not in (
                CorporateActionType.RIGHTS.value,
                CorporateActionType.MERGER.value,
            ):
                continue
            in_eval_window = window_start <= act.ex_date <= end_date
            in_loaded_warmup = (
                first_bar_date is not None and first_bar_date < act.ex_date < window_start
            )
            if in_eval_window or in_loaded_warmup:
                findings.append(
                    {
                        "instrument_id": iid,
                        "symbol": meta.symbol,
                        "action_type": act.action_type,
                        "ex_date": act.ex_date.isoformat(),
                    }
                )
    return findings


_RAW_OHLCV_COLUMNS = [
    "instrument_id",
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "upper_circuit",
    "lower_circuit",
    "is_suspended",
    "is_synthetic",
    "source",
]


def _bars_to_raw_df(instrument_id: int, bars: list[PriceBar]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame(columns=_RAW_OHLCV_COLUMNS)
    rows = [
        {
            "instrument_id": instrument_id,
            "date": b.trading_date,
            "open": float(b.open),
            "high": float(b.high),
            "low": float(b.low),
            "close": float(b.close),
            "volume": int(b.volume),
            "upper_circuit": float(b.upper_circuit) if b.upper_circuit is not None else None,
            "lower_circuit": float(b.lower_circuit) if b.lower_circuit is not None else None,
            "is_suspended": bool(b.is_suspended),
            "is_synthetic": bool(b.is_synthetic),
            "source": b.source,
        }
        for b in bars
    ]
    return pd.DataFrame(rows)


def _actions_to_payload(actions: list[CorporateActionEvent], first_bar_date: date) -> list[dict[str, Any]]:
    return [
        {
            "instrument_id": act.instrument_id,
            "action_type": act.action_type,
            "ex_date": act.ex_date,
            "record_date": act.record_date,
            "ratio_numerator": act.ratio_numerator,
            "ratio_denominator": act.ratio_denominator,
            "cash_amount": act.cash_amount,
            "notes": act.notes,
            "source": act.source,
            "is_synthetic": act.is_synthetic,
        }
        for act in actions
        if act.ex_date > first_bar_date
    ]


class _CausalBacktestAdjustmentCache:
    """Chronological run-level adjusted OHLCV cache matching fresh `adjust_ohlcv_as_of` bit-for-bit."""

    def __init__(self, dataset: HistoricalDataset, *, include_synthetic: bool) -> None:
        self._include_synthetic = include_synthetic
        self._sorted_dates: dict[int, list[date]] = {}
        self._sorted_bars: dict[int, list[PriceBar]] = {}
        self._sorted_actions: dict[int, list[CorporateActionEvent]] = {}
        self._action_dates: dict[int, list[date]] = {}
        # Cache stores (prev_eval_date, col_lists, cached_df, first_bar_date)
        self._cache: dict[tuple[int, str], tuple[date, dict[str, list[Any]], pd.DataFrame, date | None]] = {}

        for iid, bars_map in dataset.bars_by_instrument.items():
            pairs = sorted(
                (d, b) for d, b in bars_map.items() if include_synthetic or not b.is_synthetic
            )
            self._sorted_dates[iid] = [d for d, _ in pairs]
            self._sorted_bars[iid] = [b for _, b in pairs]

        for iid, acts in dataset.corporate_actions_by_instrument.items():
            filt = sorted(
                (a for a in acts if include_synthetic or not a.is_synthetic),
                key=lambda a: a.ex_date,
            )
            self._sorted_actions[iid] = filt
            self._action_dates[iid] = [a.ex_date for a in filt]

    @staticmethod
    def _build_unadjusted_col_delta(
        instrument_id: int,
        bars: list[PriceBar],
        adj_mode: Literal["split_bonus_only", "total_return"],
    ) -> tuple[dict[str, list[Any]], bool]:
        cols: dict[str, list[Any]] = {
            "instrument_id": [],
            "date": [],
            "open": [],
            "high": [],
            "low": [],
            "close": [],
            "volume": [],
            "upper_circuit": [],
            "lower_circuit": [],
            "is_suspended": [],
            "is_synthetic": [],
            "source": [],
            "raw_open": [],
            "raw_high": [],
            "raw_low": [],
            "raw_close": [],
            "raw_volume": [],
            "split_bonus_factor": [],
            "dividend_factor": [],
            "adjustment_factor": [],
            "adjusted_turnover_inr": [],
            "price_series_type": [],
            "evaluation_date": [],
            "methodology_version": [],
        }
        series_type = "TOTAL_RETURN_ADJUSTED" if adj_mode == "total_return" else "SPLIT_BONUS_ADJUSTED"
        any_synth = False
        f_one = float(Decimal("1").quantize(_FACTOR_Q, rounding=ROUND_HALF_UP))
        for b in bars:
            raw_o = Decimal(str(float(b.open)))
            raw_h = Decimal(str(float(b.high)))
            raw_l = Decimal(str(float(b.low)))
            raw_c = Decimal(str(float(b.close)))
            raw_v = Decimal(int(b.volume))

            o_dec = raw_o.quantize(_PX_DEC_4, rounding=ROUND_HALF_UP)
            c_dec = raw_c.quantize(_PX_DEC_4, rounding=ROUND_HALF_UP)
            h_dec = max(o_dec, c_dec, raw_h.quantize(_PX_DEC_4, rounding=ROUND_HALF_UP))
            l_dec = min(o_dec, c_dec, raw_l.quantize(_PX_DEC_4, rounding=ROUND_HALF_UP))
            turn = (raw_c * raw_v).quantize(_TURN_DEC_2, rounding=ROUND_HALF_UP)

            any_synth = any_synth or bool(b.is_synthetic)
            cols["instrument_id"].append(instrument_id)
            cols["date"].append(b.trading_date)
            cols["open"].append(float(o_dec))
            cols["high"].append(float(h_dec))
            cols["low"].append(float(l_dec))
            cols["close"].append(float(c_dec))
            cols["volume"].append(float(raw_v))
            cols["upper_circuit"].append(float(b.upper_circuit) if b.upper_circuit is not None else None)
            cols["lower_circuit"].append(float(b.lower_circuit) if b.lower_circuit is not None else None)
            cols["is_suspended"].append(bool(b.is_suspended))
            cols["is_synthetic"].append(bool(b.is_synthetic))
            cols["source"].append(b.source)
            cols["raw_open"].append(float(raw_o))
            cols["raw_high"].append(float(raw_h))
            cols["raw_low"].append(float(raw_l))
            cols["raw_close"].append(float(raw_c))
            cols["raw_volume"].append(int(raw_v))
            cols["split_bonus_factor"].append(f_one)
            cols["dividend_factor"].append(f_one)
            cols["adjustment_factor"].append(f_one)
            cols["adjusted_turnover_inr"].append(float(turn))
            cols["price_series_type"].append(series_type)
            cols["evaluation_date"].append(None)
            cols["methodology_version"].append(NORMALIZATION_METHODOLOGY_VERSION)
        return cols, any_synth

    def get_raw_df(self, instrument_id: int, as_of_date: date) -> pd.DataFrame:
        dates = self._sorted_dates.get(instrument_id)
        if not dates:
            return pd.DataFrame(columns=_RAW_OHLCV_COLUMNS)
        end_idx = bisect_right(dates, as_of_date)
        return _bars_to_raw_df(instrument_id, self._sorted_bars[instrument_id][:end_idx])

    def get_adjusted_df(
        self,
        instrument_id: int,
        as_of_date: date,
        mode: str = "split_bonus_only",
    ) -> pd.DataFrame:
        adj_mode: Literal["split_bonus_only", "total_return"] = (
            "total_return" if mode == "total_return" else "split_bonus_only"
        )
        key = (instrument_id, adj_mode)
        cached = self._cache.get(key)
        dates = self._sorted_dates.get(instrument_id, [])
        bars = self._sorted_bars.get(instrument_id, [])

        if cached is not None:
            prev_eval, col_lists, prev_df, prev_first_d = cached
            if as_of_date == prev_eval:
                return prev_df
            if as_of_date > prev_eval:
                act_dates = self._action_dates.get(instrument_id, [])
                has_new_action = (
                    bisect_right(act_dates, as_of_date) > bisect_right(act_dates, prev_eval)
                )
                end_idx = bisect_right(dates, as_of_date)
                start_idx = bisect_right(dates, prev_eval)
                if not prev_df.empty and not has_new_action:
                    if end_idx == start_idx:
                        n_rows = len(prev_df)
                        col_lists["evaluation_date"] = [as_of_date] * n_rows
                        out_df = prev_df.copy()
                        out_df["evaluation_date"] = as_of_date
                        self._cache[key] = (as_of_date, col_lists, out_df, prev_first_d)
                        return out_df
                    delta_cols, delta_synth = self._build_unadjusted_col_delta(
                        instrument_id,
                        bars[start_idx:end_idx],
                        adj_mode,
                    )
                    for col, vals in delta_cols.items():
                        col_lists[col].extend(vals)
                    n_rows = len(col_lists["date"])
                    prev_synth = bool(col_lists["is_synthetic"][0]) if n_rows > len(delta_cols["date"]) else False
                    combined_synth = bool(prev_synth or delta_synth)
                    col_lists["evaluation_date"] = [as_of_date] * n_rows
                    col_lists["is_synthetic"] = [combined_synth] * n_rows
                    out_df = pd.DataFrame(col_lists)
                    self._cache[key] = (as_of_date, col_lists, out_df, prev_first_d)
                    return out_df
                if prev_df.empty and end_idx == 0:
                    self._cache[key] = (as_of_date, col_lists, prev_df, None)
                    return prev_df

        end_idx = bisect_right(dates, as_of_date)
        raw_df = _bars_to_raw_df(instrument_id, bars[:end_idx])
        if raw_df.empty:
            self._cache[key] = (as_of_date, {}, raw_df, None)
            return raw_df

        first_bar_date: date = raw_df["date"].iloc[0]
        acts = self._sorted_actions.get(instrument_id, [])
        act_dates = self._action_dates.get(instrument_id, [])
        act_end = bisect_right(act_dates, as_of_date)
        actions_payload = _actions_to_payload(acts[:act_end], first_bar_date)
        adj_df = adjust_ohlcv_as_of(
            raw_df,
            actions_payload,
            evaluation_date=as_of_date,
            mode=adj_mode,
            return_metadata=False,
        )
        col_lists = {str(c): adj_df[c].tolist() for c in adj_df.columns}
        self._cache[key] = (as_of_date, col_lists, adj_df, first_bar_date)
        return adj_df


class PointInTimeMarketView:
    """Strictly causal market, corporate-action, and fundamental view as of `as_of_date`.

    Strategies receive only this view; future bars, actions, filings, and
    index membership changes strictly after `as_of_date` are inaccessible.
    """

    def __init__(
        self,
        dataset: HistoricalDataset,
        as_of_date: date,
        *,
        config: BacktestConfig,
        sessions_up_to_date: list[date],
        shared_adj_cache: _CausalBacktestAdjustmentCache | None = None,
    ) -> None:
        self._dataset = dataset
        self.as_of_date = as_of_date
        self._config = config
        self._sessions_up_to_date = list(sessions_up_to_date)
        self._session_idx_map = {d: idx for idx, d in enumerate(self._sessions_up_to_date)}
        self._adj_cache: dict[tuple[int, str], pd.DataFrame] = {}
        self._shared_adj_cache = shared_adj_cache

    def get_instrument_meta(self, instrument_id: int) -> InstrumentMeta | None:
        meta = self._dataset.instruments.get(instrument_id)
        if meta is None:
            return None
        if meta.is_synthetic and not self._config.universe.include_synthetic:
            return None
        return meta

    def is_tradable_on_exchange(self, instrument_id: int) -> bool:
        """Check exchange lifecycle eligibility on `as_of_date` ignoring universe filter.

        Used to allow closing/selling held positions after an instrument rotates out of
        an index while remaining actively listed on the exchange.
        """
        meta = self.get_instrument_meta(instrument_id)
        if meta is None:
            return False

        class _EligibilityProxy:
            def __init__(self, m: InstrumentMeta) -> None:
                self.is_synthetic = m.is_synthetic
                self.listed_date = m.listed_date
                self.delisted_date = m.delisted_date
                self.listing_status = m.listing_status

        return is_instrument_eligible_on_date(
            _EligibilityProxy(meta),  # type: ignore[arg-type]
            self.as_of_date,
            include_synthetic=self._config.universe.include_synthetic,
        )

    def is_eligible(self, instrument_id: int) -> bool:
        """Check survivorship-free historical eligibility & universe scope on `as_of_date`."""
        if not self.is_tradable_on_exchange(instrument_id):
            return False
        return self._matches_universe_scope(instrument_id)

    def _matches_universe_scope(self, instrument_id: int) -> bool:
        univ = self._config.universe
        if univ.mode == "explicit_instruments":
            return instrument_id in set(univ.instrument_ids)
        if univ.mode == "index_constituents":
            if not univ.index_name:
                return False
            clean_idx = univ.index_name.strip().upper()
            for iv in self._dataset.index_constituents:
                if (
                    iv.instrument_id == instrument_id
                    and iv.index_name.strip().upper() == clean_idx
                    and (univ.include_synthetic or not iv.is_synthetic)
                    and iv.effective_from <= self.as_of_date
                    and (iv.effective_to is None or self.as_of_date < iv.effective_to)
                ):
                    return True
            return False
        return True

    def eligible_instrument_ids(self) -> list[int]:
        """Return sorted IDs historically eligible on `as_of_date`."""
        return sorted(
            iid for iid in self._dataset.instruments if self.is_eligible(iid)
        )

    def get_raw_bar(self, instrument_id: int, trading_date: date | None = None) -> PriceBar | None:
        """Return raw PriceBar for `trading_date <= as_of_date`, never future bars."""
        target_d = trading_date or self.as_of_date
        if target_d > self.as_of_date:
            raise PermissionError(
                f"Look-ahead violation: requested bar {target_d} after as_of_date {self.as_of_date}"
            )
        bar = self._dataset.bars_by_instrument.get(instrument_id, {}).get(target_d)
        if bar is None:
            return None
        if bar.is_synthetic and not self._config.universe.include_synthetic:
            return None
        return bar

    def get_latest_raw_bar(self, instrument_id: int) -> PriceBar | None:
        """Return most recent raw PriceBar on or before `as_of_date`."""
        bars = self._dataset.bars_by_instrument.get(instrument_id, {})
        include_synth = self._config.universe.include_synthetic
        valid_dates = [
            d
            for d, b in bars.items()
            if d <= self.as_of_date and (include_synth or not b.is_synthetic)
        ]
        if not valid_dates:
            return None
        return bars[max(valid_dates)]

    def get_data_age_sessions(self, instrument_id: int) -> int | None:
        """Observed trading sessions elapsed since latest bar `<= as_of_date`."""
        latest = self.get_latest_raw_bar(instrument_id)
        if latest is None:
            return None
        cur_idx = self._session_idx_map.get(self.as_of_date)
        bar_idx = self._session_idx_map.get(latest.trading_date)
        if cur_idx is not None and bar_idx is not None:
            return max(0, cur_idx - bar_idx)
        return max(0, (self.as_of_date - latest.trading_date).days)

    def get_raw_ohlcv_df(self, instrument_id: int) -> pd.DataFrame:
        """Return raw OHLCV DataFrame strictly sorted ascending for `date <= as_of_date`."""
        if self._shared_adj_cache is not None:
            return self._shared_adj_cache.get_raw_df(instrument_id, self.as_of_date)
        bars = self._dataset.bars_by_instrument.get(instrument_id, {})
        include_synth = self._config.universe.include_synthetic
        filtered = [
            b
            for _, b in sorted(bars.items())
            if _ <= self.as_of_date and (include_synth or not b.is_synthetic)
        ]
        return _bars_to_raw_df(instrument_id, filtered)

    def get_corporate_actions_up_to(self, instrument_id: int) -> list[CorporateActionEvent]:
        """Return corporate actions strictly with `ex_date <= as_of_date`."""
        include_synth = self._config.universe.include_synthetic
        return [
            act
            for act in self._dataset.corporate_actions_by_instrument.get(instrument_id, ())
            if act.ex_date <= self.as_of_date and (include_synth or not act.is_synthetic)
        ]

    def _get_adjusted_df_view(self, instrument_id: int, *, mode: str = "split_bonus_only") -> pd.DataFrame:
        if self._shared_adj_cache is not None:
            return self._shared_adj_cache.get_adjusted_df(instrument_id, self.as_of_date, mode=mode)
        cache_key = (instrument_id, mode)
        if cache_key in self._adj_cache:
            return self._adj_cache[cache_key]

        raw_df = self.get_raw_ohlcv_df(instrument_id)
        if raw_df.empty:
            self._adj_cache[cache_key] = raw_df
            return raw_df

        first_bar_date: date = raw_df["date"].iloc[0]
        actions_payload = _actions_to_payload(
            self.get_corporate_actions_up_to(instrument_id),
            first_bar_date,
        )
        adj_mode: Literal["split_bonus_only", "total_return"] = (
            "total_return" if mode == "total_return" else "split_bonus_only"
        )
        adj_df = adjust_ohlcv_as_of(
            raw_df,
            actions_payload,
            evaluation_date=self.as_of_date,
            mode=adj_mode,
            return_metadata=False,
        )
        self._adj_cache[cache_key] = adj_df
        return adj_df

    def get_adjusted_ohlcv(
        self,
        instrument_id: int,
        *,
        mode: str = "split_bonus_only",
    ) -> pd.DataFrame:
        """Return causally backward-adjusted OHLCV as of `as_of_date`."""
        return self._get_adjusted_df_view(instrument_id, mode=mode).copy()

    def get_causal_adv_20(self, instrument_id: int) -> Decimal | None:
        """Compute causal 20-session average split-adjusted daily volume `<= as_of_date`."""
        adj_df = self._get_adjusted_df_view(instrument_id, mode="split_bonus_only")
        if adj_df.empty or len(adj_df) < 20:
            return None
        tail_vols = pd.to_numeric(adj_df["volume"].iloc[-20:], errors="coerce").dropna()
        if len(tail_vols) < 20:
            return None
        avg_val = float(tail_vols.mean())
        if avg_val <= 0:
            return Decimal("0")
        return quantize_decimal(avg_val, Decimal("0.0001"))

    def get_benchmark_ohlcv_df(self) -> pd.DataFrame:
        """Return benchmark OHLCV DataFrame strictly for `date <= as_of_date`."""
        include_synth = self._config.universe.include_synthetic
        rows = [
            {
                "date": d,
                "open": float(b.open),
                "high": float(b.high),
                "low": float(b.low),
                "close": float(b.close),
                "volume": b.volume,
                "is_synthetic": b.is_synthetic,
                "source": b.source,
            }
            for d, b in sorted(self._dataset.benchmark_bars.items())
            if d <= self.as_of_date and (include_synth or not b.is_synthetic)
        ]
        if not rows:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
        return pd.DataFrame(rows)

    def get_fundamentals(self, instrument_id: int) -> tuple[list[dict[str, Any]], list[str]]:
        """Return point-in-time visible fundamental filings (`allow_legacy_without_published_at=False`)."""
        filings = self._dataset.fundamentals_by_instrument.get(instrument_id, ())
        if not filings:
            return [], []
        payload = [
            {
                "instrument_id": f.instrument_id,
                "fiscal_year": f.fiscal_year,
                "fiscal_quarter": f.fiscal_quarter,
                "filing_revision": f.filing_revision,
                "is_consolidated": f.is_consolidated,
                "is_restated": f.is_restated,
                "is_synthetic": f.is_synthetic,
                "period_end_date": f.period_end_date,
                "published_at": f.published_at,
                **f.metrics,
            }
            for f in filings
        ]
        return select_point_in_time_fundamentals(
            payload,
            self.as_of_date,
            consolidation_mode=self._config.consolidation_mode,
            include_synthetic=self._config.universe.include_synthetic,
            allow_legacy_without_published_at=False,
        )

    def get_market_cap(self, instrument_id: int) -> MarketCapRecord | None:
        """Return latest point-in-time MarketCapRecord with `trading_date <= as_of_date`."""
        include_synth = self._config.universe.include_synthetic
        candidates = [
            mc
            for mc in self._dataset.market_caps_by_instrument.get(instrument_id, ())
            if mc.trading_date <= self.as_of_date and (include_synth or not mc.is_synthetic)
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda r: r.trading_date)


def _derive_dataset_provenance(
    *,
    sources: set[str],
    any_synthetic: bool,
    batches: list[BatchProvenance],
) -> tuple[str, str, bool, bool]:
    clean_sources = sorted(s for s in sources if s and s != "unknown")
    dataset_source = ",".join(clean_sources)[:64] if clean_sources else "postgresql"
    if any_synthetic or any(b.is_synthetic for b in batches):
        return "synthetic", dataset_source, False, True
    covered_sources = {b.source for b in batches}
    if (
        batches
        and clean_sources
        and set(clean_sources).issubset(covered_sources)
        and all(b.is_official_feed for b in batches)
    ):
        return "official_feed", dataset_source, True, False
    return "local_unverified", dataset_source, False, False


async def _load_dataset_core(
    db: AsyncSession,
    config: BacktestConfig,
    *,
    max_instruments: int = MAX_UNIVERSE_INSTRUMENTS,
    load_vix: bool = False,
) -> tuple[HistoricalDataset, dict[int, dict[date, BarLiquidityRecord]], dict[date, IndexBar], str]:
    """Pre-load bounded historical market data from PostgreSQL without look-ahead filtering.

    Enforces `max_instruments <= 500` post-resolution across all universe modes, preserves
    all 27 Fundamental numeric fields plus `turnover_inr`/`deliverable_pct`, and never
    touches mutable `Instrument.active`, `DailyReturn`, or `QuarterlyResult`.
    """
    if max_instruments < 1 or max_instruments > MAX_UNIVERSE_INSTRUMENTS:
        raise ValueError(f"max_instruments must lie in [1, {MAX_UNIVERSE_INSTRUMENTS}], got {max_instruments}")

    warmup_start = config.start_date - timedelta(days=config.warmup_calendar_days)
    univ = config.universe
    include_synth = univ.include_synthetic

    inst_stmt = select(Instrument)
    if univ.mode == "explicit_instruments":
        if not univ.instrument_ids:
            raise ValueError("UniverseSpec(mode='explicit_instruments') requires non-empty instrument_ids")
        inst_stmt = inst_stmt.where(Instrument.id.in_(list(univ.instrument_ids)))
    elif univ.mode == "index_constituents":
        if not univ.index_name or not univ.index_name.strip():
            raise ValueError("UniverseSpec(mode='index_constituents') requires non-empty index_name")
        clean_idx = univ.index_name.strip().upper()
        ic_sub = select(IndexConstituent.instrument_id).where(
            IndexConstituent.index_name == clean_idx,
            IndexConstituent.effective_from <= config.end_date,
            or_(IndexConstituent.effective_to.is_(None), IndexConstituent.effective_to > warmup_start),
        )
        if not include_synth:
            ic_sub = ic_sub.where(IndexConstituent.is_synthetic.is_(False))
        inst_stmt = inst_stmt.where(Instrument.id.in_(ic_sub))

    if not include_synth:
        inst_stmt = inst_stmt.where(Instrument.is_synthetic.is_(False))

    inst_rows = (await db.execute(inst_stmt.order_by(Instrument.id.asc()))).scalars().all()
    if len(inst_rows) > max_instruments:
        raise ValueError(
            f"Resolved universe size ({len(inst_rows)}) exceeds maximum bound "
            f"of {max_instruments} instruments for mode={univ.mode!r}"
        )
    inst_ids = [i.id for i in inst_rows]

    listings_map: dict[int, tuple[str, str]] = {}
    if inst_ids:
        listing_rows = (
            await db.execute(
                select(ExchangeListing)
                .where(ExchangeListing.instrument_id.in_(inst_ids))
                .order_by(ExchangeListing.is_primary.desc(), ExchangeListing.exchange.asc())
            )
        ).scalars().all()
        for lst in listing_rows:
            if lst.instrument_id not in listings_map:
                exch_s = lst.exchange.value if isinstance(lst.exchange, Exchange) else str(lst.exchange)
                listings_map[lst.instrument_id] = (lst.symbol, exch_s)

    instruments: dict[int, InstrumentMeta] = {}
    sources: set[str] = set()
    any_synth = False
    for inst in inst_rows:
        sym, exch = listings_map.get(inst.id, (inst.isin, "NSE"))
        status_s = (
            inst.listing_status.value
            if isinstance(inst.listing_status, ListingStatus)
            else str(inst.listing_status)
        )
        instruments[inst.id] = InstrumentMeta(
            instrument_id=inst.id,
            isin=inst.isin,
            symbol=sym,
            exchange=exch,
            company_name=inst.company_name,
            sector=inst.sector,
            industry=inst.industry,
            listed_date=inst.listed_date,
            delisted_date=inst.delisted_date,
            listing_status=status_s,
            is_synthetic=bool(inst.is_synthetic),
        )
        if inst.is_synthetic:
            any_synth = True

    index_constituents: list[IndexMembershipInterval] = []
    if univ.mode == "index_constituents" and univ.index_name:
        ic_filters = [
            IndexConstituent.index_name == univ.index_name.strip().upper(),
            IndexConstituent.effective_from <= config.end_date,
            or_(IndexConstituent.effective_to.is_(None), IndexConstituent.effective_to > warmup_start),
        ]
        if not include_synth:
            ic_filters.append(IndexConstituent.is_synthetic.is_(False))
        ic_rows = (await db.execute(select(IndexConstituent).where(and_(*ic_filters)))).scalars().all()
        for ic in ic_rows:
            index_constituents.append(
                IndexMembershipInterval(
                    index_name=ic.index_name,
                    instrument_id=ic.instrument_id,
                    effective_from=ic.effective_from,
                    effective_to=ic.effective_to,
                    weight=ic.weight,
                    is_synthetic=bool(ic.is_synthetic),
                )
            )
            sources.add(ic.source)
            any_synth = any_synth or bool(ic.is_synthetic)

    bars_by_instrument: dict[int, dict[date, PriceBar]] = {}
    bar_liquidity_by_instrument: dict[int, dict[date, BarLiquidityRecord]] = {}
    corporate_actions_by_instrument: dict[int, list[CorporateActionEvent]] = {}
    fundamentals_by_instrument: dict[int, list[FundamentalRecord]] = {}
    market_caps_by_instrument: dict[int, list[MarketCapRecord]] = {}

    if inst_ids:
        price_filters = [
            MarketPrice.instrument_id.in_(inst_ids),
            MarketPrice.trading_date >= warmup_start,
            MarketPrice.trading_date <= config.end_date,
        ]
        if not include_synth:
            price_filters.append(MarketPrice.is_synthetic.is_(False))
        price_rows = (
            await db.execute(
                select(MarketPrice)
                .where(and_(*price_filters))
                .order_by(MarketPrice.instrument_id.asc(), MarketPrice.trading_date.asc())
            )
        ).scalars().all()
        for p in price_rows:
            src = p.source or "unknown"
            sources.add(src)
            any_synth = any_synth or bool(p.is_synthetic)
            bars_by_instrument.setdefault(p.instrument_id, {})[p.trading_date] = PriceBar(
                instrument_id=p.instrument_id,
                trading_date=p.trading_date,
                open=quantize_decimal(p.open, PRICE_QUANT),
                high=quantize_decimal(p.high, PRICE_QUANT),
                low=quantize_decimal(p.low, PRICE_QUANT),
                close=quantize_decimal(p.close, PRICE_QUANT),
                volume=int(p.volume),
                upper_circuit=quantize_decimal(p.upper_circuit, PRICE_QUANT) if p.upper_circuit is not None else None,
                lower_circuit=quantize_decimal(p.lower_circuit, PRICE_QUANT) if p.lower_circuit is not None else None,
                is_suspended=bool(p.is_suspended),
                is_synthetic=bool(p.is_synthetic),
                source=src,
            )
            bar_liquidity_by_instrument.setdefault(p.instrument_id, {})[p.trading_date] = BarLiquidityRecord(
                turnover_inr=p.turnover_inr,
                deliverable_pct=p.deliverable_pct,
            )

        ca_filters = [
            CorporateAction.instrument_id.in_(inst_ids),
            CorporateAction.ex_date >= warmup_start,
            CorporateAction.ex_date <= config.end_date,
        ]
        if not include_synth:
            ca_filters.append(CorporateAction.is_synthetic.is_(False))
        ca_rows = (
            await db.execute(
                select(CorporateAction)
                .where(and_(*ca_filters))
                .order_by(CorporateAction.instrument_id.asc(), CorporateAction.ex_date.asc())
            )
        ).scalars().all()
        for ca in ca_rows:
            atype = ca.action_type.value if isinstance(ca.action_type, CorporateActionType) else str(ca.action_type)
            sources.add(ca.source)
            any_synth = any_synth or bool(ca.is_synthetic)
            corporate_actions_by_instrument.setdefault(ca.instrument_id, []).append(
                CorporateActionEvent(
                    instrument_id=ca.instrument_id,
                    action_type=atype,
                    ex_date=ca.ex_date,
                    record_date=ca.record_date,
                    ratio_numerator=ca.ratio_numerator,
                    ratio_denominator=ca.ratio_denominator,
                    cash_amount=ca.cash_amount,
                    notes=ca.notes,
                    source=ca.source,
                    is_synthetic=bool(ca.is_synthetic),
                )
            )

        fund_filters = [Fundamental.instrument_id.in_(inst_ids)]
        if not include_synth:
            fund_filters.append(Fundamental.is_synthetic.is_(False))
        fund_rows = (
            await db.execute(select(Fundamental).where(and_(*fund_filters)))
        ).scalars().all()
        for f in fund_rows:
            if f.source:
                sources.add(f.source)
            any_synth = any_synth or bool(f.is_synthetic)
            fundamentals_by_instrument.setdefault(f.instrument_id, []).append(
                FundamentalRecord(
                    instrument_id=f.instrument_id,
                    fiscal_year=f.fiscal_year,
                    fiscal_quarter=f.fiscal_quarter,
                    filing_revision=f.filing_revision,
                    is_consolidated=bool(f.is_consolidated),
                    is_restated=bool(f.is_restated),
                    is_synthetic=bool(f.is_synthetic),
                    period_end_date=f.period_end_date,
                    published_at=f.published_at,
                    metrics=_extract_fundamental_metrics(f),
                )
            )

        mcap_filters = [
            MarketCapHistory.instrument_id.in_(inst_ids),
            MarketCapHistory.trading_date >= warmup_start,
            MarketCapHistory.trading_date <= config.end_date,
        ]
        if not include_synth:
            mcap_filters.append(MarketCapHistory.is_synthetic.is_(False))
        mcap_rows = (
            await db.execute(select(MarketCapHistory).where(and_(*mcap_filters)))
        ).scalars().all()
        for mc in mcap_rows:
            sources.add(mc.source)
            any_synth = any_synth or bool(mc.is_synthetic)
            market_caps_by_instrument.setdefault(mc.instrument_id, []).append(
                MarketCapRecord(
                    instrument_id=mc.instrument_id,
                    trading_date=mc.trading_date,
                    shares_outstanding=int(mc.shares_outstanding),
                    market_cap_inr=mc.market_cap_inr,
                    is_synthetic=bool(mc.is_synthetic),
                    source=mc.source,
                )
            )

    benchmark_bars: dict[date, IndexBar] = {}
    benchmark_return_type = "PRI"
    if config.benchmark_name:
        aliases = _BENCHMARK_ALIASES.get(
            config.benchmark_name.strip().upper(), (config.benchmark_name.strip(),)
        )
        bm_filters = [
            MarketIndex.name.in_(list(aliases)),
            MarketIndex.date >= warmup_start,
            MarketIndex.date <= config.end_date,
        ]
        if not include_synth:
            bm_filters.append(MarketIndex.is_synthetic.is_(False))
        bm_rows = (
            await db.execute(select(MarketIndex).where(and_(*bm_filters)).order_by(MarketIndex.date.asc()))
        ).scalars().all()
        for b in bm_rows:
            src = b.source or "unknown"
            sources.add(src)
            any_synth = any_synth or bool(b.is_synthetic)
            rt = getattr(b, "return_type", None)
            if isinstance(rt, str) and rt.strip():
                benchmark_return_type = rt.strip().upper()
            benchmark_bars[b.date] = IndexBar(
                name=b.name,
                trading_date=b.date,
                open=quantize_decimal(b.open, PRICE_QUANT),
                high=quantize_decimal(b.high, PRICE_QUANT),
                low=quantize_decimal(b.low, PRICE_QUANT),
                close=quantize_decimal(b.close, PRICE_QUANT),
                volume=int(b.volume) if b.volume is not None else None,
                is_synthetic=bool(b.is_synthetic),
                source=src,
            )

    vix_bars: dict[date, IndexBar] = {}
    if load_vix:
        vix_filters = [
            MarketIndex.name.in_(list(_VIX_ALIASES)),
            MarketIndex.date >= warmup_start,
            MarketIndex.date <= config.end_date,
        ]
        if not include_synth:
            vix_filters.append(MarketIndex.is_synthetic.is_(False))
        vix_rows = (
            await db.execute(select(MarketIndex).where(and_(*vix_filters)).order_by(MarketIndex.date.asc()))
        ).scalars().all()
        for vx in vix_rows:
            src = vx.source or "unknown"
            sources.add(src)
            any_synth = any_synth or bool(vx.is_synthetic)
            vix_bars[vx.date] = IndexBar(
                name=vx.name,
                trading_date=vx.date,
                open=quantize_decimal(vx.open, PRICE_QUANT),
                high=quantize_decimal(vx.high, PRICE_QUANT),
                low=quantize_decimal(vx.low, PRICE_QUANT),
                close=quantize_decimal(vx.close, PRICE_QUANT),
                volume=int(vx.volume) if vx.volume is not None else None,
                is_synthetic=bool(vx.is_synthetic),
                source=src,
            )

    batch_rows = (
        await db.execute(
            select(IngestionBatch)
            .where(IngestionBatch.source.in_(list(sources)))
            .order_by(IngestionBatch.started_at.desc())
        )
    ).scalars().all() if sources else []
    batches = [
        BatchProvenance(
            batch_id=str(b.id),
            dataset_type=b.dataset_type,
            source=b.source,
            provenance_tier=b.provenance_tier,
            is_official_feed=bool(b.is_official_feed),
            is_synthetic=bool(b.is_synthetic),
            checksum_sha256=b.checksum_sha256,
        )
        for b in batch_rows
    ]
    tier, ds_source, official_flag, synth_flag = _derive_dataset_provenance(
        sources=sources, any_synthetic=any_synth, batches=batches
    )

    dataset = HistoricalDataset(
        instruments=instruments,
        bars_by_instrument=bars_by_instrument,
        corporate_actions_by_instrument=corporate_actions_by_instrument,
        index_constituents=index_constituents,
        benchmark_bars=benchmark_bars,
        fundamentals_by_instrument=fundamentals_by_instrument,
        market_caps_by_instrument=market_caps_by_instrument,
        batch_provenance=batches,
        provenance_tier=tier,
        dataset_source=ds_source,
        is_official_feed=official_flag,
        is_synthetic=synth_flag,
    )
    return dataset, bar_liquidity_by_instrument, vix_bars, benchmark_return_type


async def load_historical_dataset_from_db(
    db: AsyncSession,
    config: BacktestConfig,
    *,
    max_instruments: int = MAX_UNIVERSE_INSTRUMENTS,
) -> HistoricalDataset:
    """Pre-load bounded historical market data from PostgreSQL without look-ahead filtering."""
    dataset, _, _, _ = await _load_dataset_core(
        db,
        config,
        max_instruments=max_instruments,
        load_vix=False,
    )
    return dataset


async def load_research_dataset_bundle_from_db(
    db: AsyncSession,
    config: BacktestConfig,
    *,
    max_instruments: int = MAX_UNIVERSE_INSTRUMENTS,
    load_vix: bool = True,
) -> ResearchDatasetBundle:
    """Load `HistoricalDataset` plus Stage 1.4 liquidity/delivery fields and VIX/PRI-TRI context."""
    dataset, liq_map, vix_bars, bm_rt = await _load_dataset_core(
        db,
        config,
        max_instruments=max_instruments,
        load_vix=load_vix,
    )
    return ResearchDatasetBundle(
        dataset=dataset,
        bar_liquidity_by_instrument=liq_map,
        vix_bars=vix_bars,
        benchmark_return_type=bm_rt,
    )

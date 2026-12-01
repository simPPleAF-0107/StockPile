"""
StockPile — Phase 1 Stage 1.4 Point-in-Time Research Panel Builder

Executes the deterministic 12-step per-date cross-sectional panel pipeline approved
in `PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md`:
- Rejects dynamic expressions, log returns, mutable `Instrument.active`, `DailyReturn`,
  and `QuarterlyResult`.
- Enforces `<= 500` instrument bound post-resolution across all universe modes.
- Isolates signal-time (`<= t`) corporate actions & single-track PIT fundamentals from
  forward realized corporate actions (`t+1 < ex_date <= t_exit`).
- Computes clean causal slices with chronological caching verified bit-identical to
  fresh per-date `adjust_ohlcv_clean_slice_as_of`.
- Keeps raw atomic scores strictly separated from clipped/ranked/neutralized vectors.
- Produces explicit missingness, quarantine, delisting, stress-scenario, provenance,
  and deterministic SHA-256 reproducibility metadata (capped at `L1_TECHNICAL` on synthetic).
"""
from __future__ import annotations

import hashlib
import json
import math
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

import numpy as np
import pandas as pd

from backend.app.backtesting.data_loader import (
    MAX_UNIVERSE_INSTRUMENTS,
    ResearchDatasetBundle,
    resolve_trading_sessions,
)
from backend.app.backtesting.types import (
    CorporateActionEvent,
    HistoricalDataset,
    IndexMembershipInterval,
    InstrumentMeta,
    MarketCapRecord,
    PriceBar,
    UniverseSpec,
)
from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.data.ingestion.fundamental_loader import (
    _normalize_observed_sessions,
    _resolve_pub_date_precomputed,
)
from backend.app.data.ingestion.universe import is_instrument_eligible_on_date
from backend.app.database.models.market_data import CorporateActionType

from .corporate_actions import CleanCASliceResult, adjust_ohlcv_clean_slice_as_of
from .factors import (
    CleanSeriesBuffers,
    compute_atomic_factor_for_instrument,
    evaluate_upstream_liquidity_gate,
    validate_return_convention,
)
from .forward_returns import (
    ExitConvention,
    ForwardReturnObservation,
    compute_forward_return_for_instrument,
)
from .fundamentals import PITFundamentalSnapshot, aggregate_pit_ttm_fundamentals
from .processor import (
    NeutralizationMode,
    ProcessedCrossSectionDate,
    process_cross_section_date,
)
from .specs import FactorSpec, MissingReason, RegisteredFactor, get_factor_spec

RESEARCH_PANEL_METHODOLOGY_VERSION = "stage14-ws2-panel-v1.0"
_CA_CACHE_AFFECTING_TYPES = frozenset(
    {
        CorporateActionType.SPLIT.value,
        CorporateActionType.BONUS.value,
        CorporateActionType.DIVIDEND.value,
        CorporateActionType.RIGHTS.value,
        CorporateActionType.MERGER.value,
    }
)


@dataclass(frozen=True)
class PITPanelConfig:
    """Immutable configuration controlling deterministic Stage 1.4 PIT panel generation."""

    start_date: date
    end_date: date
    factor_codes: tuple[str, ...]
    factor_version: str = "1.0.0"
    horizons: tuple[int, ...] = (20,)
    universe: UniverseSpec = field(default_factory=UniverseSpec)
    exit_convention: ExitConvention = "next_open_to_next_open"
    consolidation_mode: Literal[
        "consolidated_first_single_track",
        "consolidated",
        "standalone",
    ] = "consolidated_first_single_track"
    neutralization_mode: NeutralizationMode = "none"
    return_convention: str = "simple"
    min_adv_20: float = 10_000.0
    min_adtv_20_inr: float = 0.0
    max_instruments: int = MAX_UNIVERSE_INSTRUMENTS
    max_exit_wait_sessions: int = 10
    ic_min_n: int = 20
    quintile_min_n: int = 25
    require_explicit_inr_unit: bool = False
    max_fundamental_age_override: int | None = None

    def __post_init__(self) -> None:
        if self.start_date > self.end_date:
            raise ValueError(f"start_date ({self.start_date}) > end_date ({self.end_date})")
        if not self.factor_codes:
            raise ValueError("factor_codes must be non-empty")
        if not self.horizons or any(h < 1 for h in self.horizons):
            raise ValueError(f"horizons must contain positive integers, got {self.horizons!r}")
        if self.max_instruments < 1 or self.max_instruments > MAX_UNIVERSE_INSTRUMENTS:
            raise ValueError(
                f"max_instruments must lie in [1, {MAX_UNIVERSE_INSTRUMENTS}], got {self.max_instruments}"
            )
        validate_return_convention(self.return_convention)
        for code in self.factor_codes:
            get_factor_spec(code, self.factor_version)


@dataclass(frozen=True)
class DelistingExposureSummary:
    """Explicit ledger record of delisting/suspension & action quarantines across the panel."""

    forced_delistings_count: int
    unresolved_delistings_count: int
    unresolved_suspensions_count: int
    extended_exits_count: int
    quarantined_action_count: int
    unresolved_exposures: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class PITPanel:
    """Complete immutable PIT factor, forward-return, missingness, and provenance bundle."""

    config: PITPanelConfig
    sessions: tuple[date, ...]
    evaluation_dates: tuple[date, ...]
    master_instrument_ids: tuple[int, ...]
    provenance_tier: str
    is_synthetic: bool
    is_official_feed: bool
    epistemic_cap: Literal["L1_TECHNICAL", "UNRESTRICTED"]
    benchmark_return_type: str
    factor_specs: dict[str, FactorSpec]
    factor_code_hashes: dict[str, str]

    # Raw & processed cross-sectional panels keyed by factor_code -> trading_date
    raw_factors: dict[str, dict[date, dict[int, float | None]]]
    processed_factors: dict[str, dict[date, ProcessedCrossSectionDate]]

    # Forward observations keyed by horizon -> trading_date -> instrument_id
    forward_returns: dict[int, dict[date, dict[int, ForwardReturnObservation]]]
    stress_minus_100_returns: dict[int, dict[date, dict[int, float]]]

    # Ledgers & warnings
    missing_summary_by_factor: dict[str, dict[str, int]]
    delisting_summary_by_horizon: dict[int, DelistingExposureSummary]
    warnings: tuple[str, ...]
    reproducibility_hash: str
    methodology_version: str = RESEARCH_PANEL_METHODOLOGY_VERSION


@dataclass(frozen=True)
class _CachedSliceOutput:
    buffers: CleanSeriesBuffers
    latest_unsupported_ex_date: date | None
    sliced_from_date: date | None
    quarantined_events: tuple[dict[str, Any], ...]
    session_indices: np.ndarray | None = None
    non_suspended_flags: np.ndarray | None = None


def _ro_view(arr: np.ndarray, n: int) -> np.ndarray:
    """Return a zero-copy read-only NumPy slice view over `arr[:n]`."""
    view = arr[:n].view()
    view.setflags(write=False)
    return view


def _grow_buf(arr: np.ndarray, min_cap: int) -> np.ndarray:
    new_cap = max(128, arr.shape[0] * 2, min_cap)
    out = np.empty(new_cap, dtype=arr.dtype)
    if arr.shape[0] > 0:
        out[: arr.shape[0]] = arr
    return out


class _CausalCleanSliceCache:
    """Maintains chronological per-instrument CA array slices exact to `adjust_ohlcv_clean_slice_as_of`."""

    def __init__(
        self,
        *,
        sorted_bar_dates: dict[int, list[date]],
        sorted_bars: dict[int, list[PriceBar]],
        raw_bars_by_iid: dict[int, dict[date, PriceBar]],
        session_idx_map: dict[date, int],
        sorted_actions: dict[int, tuple[CorporateActionEvent, ...]],
        include_synthetic: bool,
    ) -> None:
        self._bar_dates = sorted_bar_dates
        self._bars = sorted_bars
        self._raw_bars = raw_bars_by_iid
        self._session_idx_map = session_idx_map
        self._actions = sorted_actions
        self._include_synthetic = include_synthetic
        self._last_eval: dict[tuple[int, str], date] = {}
        self._last_out: dict[tuple[int, str], _CachedSliceOutput] = {}
        # State: (d_list, d_tup, n_cur, c_buf, v_buf, act_buf, ns_buf, sidx_buf, latest_unsup, q_events)
        self._state: dict[
            tuple[int, str],
            tuple[
                list[date],
                tuple[date, ...],
                int,
                np.ndarray,
                np.ndarray,
                np.ndarray,
                np.ndarray,
                np.ndarray,
                date | None,
                tuple[dict[str, Any], ...],
            ],
        ] = {}

    @staticmethod
    def _build_output(
        *,
        d_tup: tuple[date, ...],
        n_cur: int,
        c_buf: np.ndarray,
        v_buf: np.ndarray,
        act_buf: np.ndarray,
        ns_buf: np.ndarray,
        sidx_buf: np.ndarray,
        latest_unsup: date | None,
        sliced_from_date: date | None,
        q_events: tuple[dict[str, Any], ...],
    ) -> _CachedSliceOutput:
        buf = CleanSeriesBuffers(
            dates=d_tup,
            closes=_ro_view(c_buf, n_cur),
            volumes=_ro_view(v_buf, n_cur),
            active_cumsum=_ro_view(act_buf, n_cur),
        )
        return _CachedSliceOutput(
            buffers=buf,
            latest_unsupported_ex_date=latest_unsup,
            sliced_from_date=sliced_from_date,
            quarantined_events=q_events,
            session_indices=_ro_view(sidx_buf, n_cur),
            non_suspended_flags=_ro_view(ns_buf, n_cur),
        )

    def get_clean_buffers(
        self,
        instrument_id: int,
        *,
        as_of_date: date,
        mode: Literal["split_bonus_only", "total_return"],
    ) -> _CachedSliceOutput:
        b_dates = self._bar_dates.get(instrument_id, ())
        b_list = self._bars.get(instrument_id, ())
        all_actions = self._actions.get(instrument_id, ())
        actions_le = [a for a in all_actions if a.ex_date <= as_of_date]

        key = (instrument_id, mode)
        prev_eval = self._last_eval.get(key)
        need_recompute = prev_eval is None or as_of_date < prev_eval

        if not need_recompute and prev_eval is not None:
            if any(
                a.action_type in _CA_CACHE_AFFECTING_TYPES and prev_eval < a.ex_date <= as_of_date
                for a in actions_le
            ):
                need_recompute = True

        if need_recompute:
            end_pos = bisect_right(b_dates, as_of_date)
            raw_rows = [
                {
                    "instrument_id": instrument_id,
                    "date": b.trading_date,
                    "open": float(b.open),
                    "high": float(b.high),
                    "low": float(b.low),
                    "close": float(b.close),
                    "volume": int(b.volume),
                    "is_suspended": bool(b.is_suspended),
                    "is_synthetic": bool(b.is_synthetic),
                    "source": b.source,
                }
                for b in b_list[:end_pos]
            ]
            raw_df = (
                pd.DataFrame(raw_rows)
                if raw_rows
                else pd.DataFrame(columns=["instrument_id", "date", "open", "high", "low", "close", "volume"])
            )
            res = adjust_ohlcv_clean_slice_as_of(
                raw_df,
                actions_le,
                evaluation_date=as_of_date,
                mode=mode,
                include_synthetic=self._include_synthetic,
                lookback_bars_needed=1,
                lookback_start_date=None,
                forward_exit_date=None,
            )
            adj_df = res.adjusted_df
            d_list: list[date] = adj_df["date"].tolist() if not adj_df.empty else []
            n_cur = len(d_list)
            cap = max(128, n_cur + 64)
            c_buf = np.empty(cap, dtype=np.float64)
            v_buf = np.empty(cap, dtype=np.float64)
            act_buf = np.empty(cap, dtype=np.int64)
            ns_buf = np.empty(cap, dtype=bool)
            sidx_buf = np.empty(cap, dtype=np.int64)
            if n_cur > 0:
                c_buf[:n_cur] = adj_df["close"].to_numpy(dtype=np.float64)
                v_buf[:n_cur] = adj_df["volume"].to_numpy(dtype=np.float64)
                raw_bars_dict = self._raw_bars.get(instrument_id, {})
                running_act = 0
                for idx_i, d_val in enumerate(d_list):
                    b_raw = raw_bars_dict.get(d_val)
                    non_susp = b_raw is not None and not b_raw.is_suspended
                    if non_susp and b_raw is not None and b_raw.volume > 0:
                        running_act += 1
                    act_buf[idx_i] = running_act
                    ns_buf[idx_i] = non_susp
                    sidx_buf[idx_i] = self._session_idx_map.get(d_val, -1)

            d_tup = tuple(d_list)
            self._last_eval[key] = as_of_date
            self._state[key] = (
                d_list,
                d_tup,
                n_cur,
                c_buf,
                v_buf,
                act_buf,
                ns_buf,
                sidx_buf,
                res.latest_unsupported_ex_date,
                res.quarantined_events,
            )
            out = self._build_output(
                d_tup=d_tup,
                n_cur=n_cur,
                c_buf=c_buf,
                v_buf=v_buf,
                act_buf=act_buf,
                ns_buf=ns_buf,
                sidx_buf=sidx_buf,
                latest_unsup=res.latest_unsupported_ex_date,
                sliced_from_date=res.sliced_from_date,
                q_events=res.quarantined_events,
            )
            self._last_out[key] = out
            return out

        (
            d_list,
            d_tup,
            n_cur,
            c_buf,
            v_buf,
            act_buf,
            ns_buf,
            sidx_buf,
            latest_unsup,
            q_events,
        ) = self._state[key]
        assert prev_eval is not None
        start_pos = bisect_right(b_dates, prev_eval)
        end_pos = bisect_right(b_dates, as_of_date)
        appended = False
        running_act = int(act_buf[n_cur - 1]) if n_cur > 0 else 0
        for b in b_list[start_pos:end_pos]:
            if (latest_unsup is None or b.trading_date > latest_unsup) and (
                self._include_synthetic or not b.is_synthetic
            ):
                if n_cur >= c_buf.shape[0]:
                    need = n_cur + 1
                    c_buf = _grow_buf(c_buf, need)
                    v_buf = _grow_buf(v_buf, need)
                    act_buf = _grow_buf(act_buf, need)
                    ns_buf = _grow_buf(ns_buf, need)
                    sidx_buf = _grow_buf(sidx_buf, need)
                d_list.append(b.trading_date)
                c_buf[n_cur] = float(b.close)
                v_buf[n_cur] = float(b.volume)
                non_susp = not b.is_suspended
                if non_susp and b.volume > 0:
                    running_act += 1
                act_buf[n_cur] = running_act
                ns_buf[n_cur] = non_susp
                sidx_buf[n_cur] = self._session_idx_map.get(b.trading_date, -1)
                n_cur += 1
                appended = True

        self._last_eval[key] = as_of_date
        if not appended and key in self._last_out:
            return self._last_out[key]

        d_tup = tuple(d_list)
        self._state[key] = (
            d_list,
            d_tup,
            n_cur,
            c_buf,
            v_buf,
            act_buf,
            ns_buf,
            sidx_buf,
            latest_unsup,
            q_events,
        )
        out = self._build_output(
            d_tup=d_tup,
            n_cur=n_cur,
            c_buf=c_buf,
            v_buf=v_buf,
            act_buf=act_buf,
            ns_buf=ns_buf,
            sidx_buf=sidx_buf,
            latest_unsup=latest_unsup,
            sliced_from_date=d_tup[0] if d_tup else None,
            q_events=q_events,
        )
        self._last_out[key] = out
        return out


def _universe_matches_on_date(
    *,
    constituents_by_iid: dict[int, list[IndexMembershipInterval]],
    meta: InstrumentMeta | None,
    instrument_id: int,
    as_of_date: date,
    universe: UniverseSpec,
    explicit_ids: set[int] | None,
) -> bool:
    if meta is None:
        return False
    if meta.is_synthetic and not universe.include_synthetic:
        return False

    class _Proxy:
        def __init__(self, m: InstrumentMeta) -> None:
            self.is_synthetic = m.is_synthetic
            self.listed_date = m.listed_date
            self.delisted_date = m.delisted_date
            self.listing_status = m.listing_status

    if not is_instrument_eligible_on_date(
        _Proxy(meta),  # type: ignore[arg-type]
        as_of_date,
        include_synthetic=universe.include_synthetic,
    ):
        return False

    if universe.mode == "explicit_instruments":
        return explicit_ids is not None and instrument_id in explicit_ids
    if universe.mode == "index_constituents":
        for iv in constituents_by_iid.get(instrument_id, ()):
            if iv.effective_from <= as_of_date and (iv.effective_to is None or as_of_date < iv.effective_to):
                return True
        return False
    return True


def _apply_mom_sector_rel_centering(
    raw_by_instrument: dict[int, float | None],
    missing_reasons: dict[int, MissingReason],
    sectors_by_instrument: dict[int, str | None],
) -> dict[int, float | None]:
    """Center raw mom_12_1 values by cross-sectional sector median (pooling < 5 to OTHER)."""
    valid_iids = [iid for iid, v in raw_by_instrument.items() if v is not None and math.isfinite(v)]
    if not valid_iids:
        return dict(raw_by_instrument)

    sec_counts: dict[str, int] = {}
    for iid in valid_iids:
        s_name = (sectors_by_instrument.get(iid) or "OTHER").strip() or "OTHER"
        sec_counts[s_name] = sec_counts.get(s_name, 0) + 1

    pooled: dict[int, str] = {}
    pooled_counts: dict[str, int] = {}
    for iid in valid_iids:
        raw_s = (sectors_by_instrument.get(iid) or "OTHER").strip() or "OTHER"
        eff_s = raw_s if sec_counts[raw_s] >= 5 else "OTHER"
        pooled[iid] = eff_s
        pooled_counts[eff_s] = pooled_counts.get(eff_s, 0) + 1

    sector_medians: dict[str, float] = {}
    for sec_name, cnt in pooled_counts.items():
        if cnt >= 5:
            vals = [float(raw_by_instrument[iid]) for iid in valid_iids if pooled[iid] == sec_name]  # type: ignore[arg-type]
            sector_medians[sec_name] = float(np.median(vals))

    centered: dict[int, float | None] = dict(raw_by_instrument)
    for iid in valid_iids:
        sec_name = pooled[iid]
        med = sector_medians.get(sec_name)
        if med is None:
            centered[iid] = None
            missing_reasons[iid] = MissingReason.UNSUPPORTED_ACCOUNTING
        else:
            centered[iid] = float(raw_by_instrument[iid]) - med  # type: ignore[arg-type]
    return centered


def _compute_panel_reproducibility_hash(
    *,
    config: PITPanelConfig,
    factor_code_hashes: dict[str, str],
    evaluation_dates: tuple[date, ...],
    processed_factors: dict[str, dict[date, ProcessedCrossSectionDate]],
    forward_returns: dict[int, dict[date, dict[int, ForwardReturnObservation]]],
) -> str:
    summary_payload: dict[str, Any] = {
        "methodology": RESEARCH_PANEL_METHODOLOGY_VERSION,
        "start_date": config.start_date.isoformat(),
        "end_date": config.end_date.isoformat(),
        "universe": {
            "mode": config.universe.mode,
            "index_name": config.universe.index_name,
            "instrument_ids": list(config.universe.instrument_ids),
            "include_synthetic": config.universe.include_synthetic,
        },
        "factor_codes": list(config.factor_codes),
        "factor_version": config.factor_version,
        "factor_hashes": factor_code_hashes,
        "horizons": list(config.horizons),
        "exit_convention": config.exit_convention,
        "consolidation_mode": config.consolidation_mode,
        "neutralization_mode": config.neutralization_mode,
        "return_convention": config.return_convention,
        "min_adv_20": float(config.min_adv_20),
        "min_adtv_20_inr": float(config.min_adtv_20_inr),
        "ic_min_n": int(config.ic_min_n),
        "quintile_min_n": int(config.quintile_min_n),
        "max_exit_wait_sessions": int(config.max_exit_wait_sessions),
        "require_explicit_inr_unit": bool(config.require_explicit_inr_unit),
        "max_fundamental_age_override": config.max_fundamental_age_override,
        "eval_dates": [d.isoformat() for d in evaluation_dates],
        "factor_vectors": {
            code: {
                d.isoformat(): [
                    [iid, round(val, 10)]
                    for iid, val in sorted(processed_factors[code][d].uniform_ranks.items())
                ]
                for d in evaluation_dates
                if d in processed_factors[code]
            }
            for code in sorted(processed_factors.keys())
        },
        "forward_totals": {
            str(h): {
                d.isoformat(): [
                    [iid, obs.status, round(obs.return_tot, 10) if obs.return_tot is not None else None]
                    for iid, obs in sorted(forward_returns[h][d].items())
                ]
                for d in evaluation_dates
                if d in forward_returns[h]
            }
            for h in sorted(forward_returns.keys())
        },
    }
    encoded = json.dumps(summary_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class PITPanelBuilder:
    """Stateless orchestrator converting historical datasets into causal Stage 1.4 PIT panels."""

    def build(
        self,
        source_data: HistoricalDataset | ResearchDatasetBundle,
        config: PITPanelConfig,
    ) -> PITPanel:
        """Build a strictly causal, provenance-tagged PIT panel across `[start_date, end_date]`."""
        if isinstance(source_data, ResearchDatasetBundle):
            dataset = source_data.dataset
            liq_map = source_data.bar_liquidity_by_instrument
            benchmark_return_type = source_data.benchmark_return_type
        else:
            dataset = source_data
            liq_map = {}
            benchmark_return_type = "PRI"

        include_synth = config.universe.include_synthetic
        if dataset.is_synthetic and not include_synth:
            raise ValueError("Dataset contains synthetic provenance but universe.include_synthetic=False")
        if dataset.is_synthetic and dataset.is_official_feed:
            raise ValueError("Dataset provenance invariant violated: synthetic and official_feed cannot both be True")

        # Determine master universe IDs matching configured mode (without using Instrument.active!)
        explicit_ids = set(config.universe.instrument_ids) if config.universe.mode == "explicit_instruments" else None
        if config.universe.mode == "explicit_instruments":
            master_ids = tuple(sorted(explicit_ids or ()))
        elif config.universe.mode == "index_constituents":
            clean_idx = (config.universe.index_name or "").strip().upper()
            idx_iids = {
                ic.instrument_id
                for ic in dataset.index_constituents
                if ic.index_name.strip().upper() == clean_idx
                and (include_synth or not ic.is_synthetic)
                and ic.effective_from <= config.end_date
                and (ic.effective_to is None or ic.effective_to > config.start_date)
            }
            master_ids = tuple(
                sorted(
                    iid
                    for iid in idx_iids
                    if (meta := dataset.instruments.get(iid)) is not None
                    and (include_synth or not meta.is_synthetic)
                )
            )
        else:
            master_ids = tuple(
                sorted(
                    iid
                    for iid, meta in dataset.instruments.items()
                    if include_synth or not meta.is_synthetic
                )
            )

        if len(master_ids) > config.max_instruments:
            raise ValueError(
                f"Resolved universe size ({len(master_ids)}) exceeds max_instruments={config.max_instruments} "
                f"for mode={config.universe.mode!r}"
            )

        from backend.app.backtesting.types import BacktestConfig

        # Collect ALL observed sessions across warmup + evaluation + exit horizon
        warmup_min = date(1990, 1, 1)
        all_bar_dates: set[date] = set()
        for d, bm in dataset.benchmark_bars.items():
            if include_synth or not bm.is_synthetic:
                all_bar_dates.add(d)
        for iid in master_ids:
            for d, pb in dataset.bars_by_instrument.get(iid, {}).items():
                if include_synth or not pb.is_synthetic:
                    all_bar_dates.add(d)
        sorted_all_dates = sorted(d for d in all_bar_dates if d >= warmup_min)
        session_cfg = BacktestConfig(
            strategy_name="pit_panel_sessions",
            start_date=sorted_all_dates[0] if sorted_all_dates else config.start_date,
            end_date=sorted_all_dates[-1] if sorted_all_dates else config.end_date,
            universe=config.universe,
            benchmark_name=None,
        )
        all_sessions, cal_warnings = resolve_trading_sessions(
            dataset,
            session_cfg.start_date,
            session_cfg.end_date,
            config.universe,
        )
        session_idx_map = {d: idx for idx, d in enumerate(all_sessions)}

        eval_dates = tuple(d for d in all_sessions if config.start_date <= d <= config.end_date)

        registered: dict[str, RegisteredFactor] = {
            code: get_factor_spec(code, config.factor_version) for code in config.factor_codes
        }
        specs: dict[str, FactorSpec] = {c: r.spec for c, r in registered.items()}
        code_hashes: dict[str, str] = {c: r.code_sha256 for c, r in registered.items()}

        any_requires_fund = any(s.max_fundamental_age_sessions is not None for s in specs.values())
        any_requires_beta = "beta_252d" in specs

        cal = IndianMarketCalendar()
        session_grid = _normalize_observed_sessions(all_sessions)

        # Pre-index per-instrument collections ONCE before date loop (O(N T log T), zero O(T^2) scans)
        sorted_bar_dates: dict[int, list[date]] = {}
        sorted_bars: dict[int, list[PriceBar]] = {}
        sorted_actions: dict[int, tuple[CorporateActionEvent, ...]] = {}
        sorted_mcaps: dict[int, list[MarketCapRecord]] = {}
        sorted_mcap_dates: dict[int, list[date]] = {}
        constituents_by_iid: dict[int, list[IndexMembershipInterval]] = {}
        filing_eff_dates_by_iid: dict[int, list[date]] = {}

        if config.universe.mode == "index_constituents" and config.universe.index_name:
            clean_idx = config.universe.index_name.strip().upper()
            for iv in dataset.index_constituents:
                if iv.index_name.strip().upper() == clean_idx and (include_synth or not iv.is_synthetic):
                    constituents_by_iid.setdefault(iv.instrument_id, []).append(iv)

        for iid in master_ids:
            items = [
                (d, b)
                for d, b in sorted(dataset.bars_by_instrument.get(iid, {}).items())
                if include_synth or not b.is_synthetic
            ]
            sorted_bar_dates[iid] = [d for d, _ in items]
            sorted_bars[iid] = [b for _, b in items]
            sorted_actions[iid] = tuple(
                sorted(
                    (a for a in dataset.corporate_actions_by_instrument.get(iid, ()) if include_synth or not a.is_synthetic),
                    key=lambda a: a.ex_date,
                )
            )
            mc_sorted = sorted(
                (mc for mc in dataset.market_caps_by_instrument.get(iid, []) if include_synth or not mc.is_synthetic),
                key=lambda r: r.trading_date,
            )
            sorted_mcaps[iid] = mc_sorted
            sorted_mcap_dates[iid] = [mc.trading_date for mc in mc_sorted]

            eff_set: set[date] = set()
            for fl in dataset.fundamentals_by_instrument.get(iid, ()):
                if (include_synth or not fl.is_synthetic) and fl.published_at is not None:
                    eff_set.add(_resolve_pub_date_precomputed(fl.published_at, cal, session_grid))
            filing_eff_dates_by_iid[iid] = sorted(eff_set)

        slice_cache_tr = _CausalCleanSliceCache(
            sorted_bar_dates=sorted_bar_dates,
            sorted_bars=sorted_bars,
            raw_bars_by_iid=dataset.bars_by_instrument,
            session_idx_map=session_idx_map,
            sorted_actions=sorted_actions,
            include_synthetic=include_synth,
        )
        slice_cache_split = _CausalCleanSliceCache(
            sorted_bar_dates=sorted_bar_dates,
            sorted_bars=sorted_bars,
            raw_bars_by_iid=dataset.bars_by_instrument,
            session_idx_map=session_idx_map,
            sorted_actions=sorted_actions,
            include_synthetic=include_synth,
        )

        # Precompute consecutive-session benchmark returns once for vectorized beta estimation
        n_all_sess = len(all_sessions)
        bm_ret_by_idx = np.full(n_all_sess, np.nan, dtype=np.float64)
        for k_sess in range(1, n_all_sess):
            bm0 = dataset.benchmark_bars.get(all_sessions[k_sess - 1])
            bm1 = dataset.benchmark_bars.get(all_sessions[k_sess])
            if (
                bm0 is not None
                and bm1 is not None
                and (include_synth or (not bm0.is_synthetic and not bm1.is_synthetic))
                and bm0.close > 0
                and bm1.close > 0
            ):
                bm_ret_by_idx[k_sess] = (float(bm1.close) / float(bm0.close)) - 1.0

        raw_factors: dict[str, dict[date, dict[int, float | None]]] = {c: {} for c in config.factor_codes}
        processed_factors: dict[str, dict[date, ProcessedCrossSectionDate]] = {c: {} for c in config.factor_codes}
        forward_returns: dict[int, dict[date, dict[int, ForwardReturnObservation]]] = {h: {} for h in config.horizons}
        stress_returns: dict[int, dict[date, dict[int, float]]] = {h: {} for h in config.horizons}
        missing_totals: dict[str, dict[str, int]] = {
            c: {r.value: 0 for r in MissingReason} for c in config.factor_codes
        }

        delisting_counters: dict[int, dict[str, Any]] = {
            h: {
                "forced": 0,
                "unresolved_delisting": 0,
                "unresolved_suspension": 0,
                "extended": 0,
                "quarantined_ca": 0,
                "exposures": [],
            }
            for h in config.horizons
        }

        sectors_map: dict[int, str | None] = {
            iid: (dataset.instruments[iid].sector if iid in dataset.instruments else None)
            for iid in master_ids
        }
        panel_warnings: list[str] = list(cal_warnings)
        if dataset.is_synthetic:
            panel_warnings.append("SYNTHETIC_RESEARCH_DATA")
        if benchmark_return_type.upper() == "PRI" and dataset.benchmark_bars:
            panel_warnings.append("PRI_VS_TRI_NOTE")

        last_fund_state: dict[int, tuple[int, PITFundamentalSnapshot]] = {}

        def _get_fund_snapshot(iid: int, date_t: date, idx_t: int) -> PITFundamentalSnapshot:
            prev_entry = last_fund_state.get(iid)
            if prev_entry is not None:
                prev_idx, prev_snap = prev_entry
                if idx_t == prev_idx + 1:
                    eff_dates = filing_eff_dates_by_iid[iid]
                    prev_d = prev_snap.as_of_date
                    # If zero filings became visible in (prev_d, date_t], snapshot only ages by +1 session
                    if bisect_right(eff_dates, prev_d) == bisect_right(eff_dates, date_t):
                        bumped = replace(
                            prev_snap,
                            as_of_date=date_t,
                            pnl_age_sessions=(prev_snap.pnl_age_sessions + 1)
                            if prev_snap.pnl_age_sessions is not None
                            else None,
                            bs_age_sessions=(prev_snap.bs_age_sessions + 1)
                            if prev_snap.bs_age_sessions is not None
                            else None,
                            bs_prev_1y_age_sessions=(prev_snap.bs_prev_1y_age_sessions + 1)
                            if prev_snap.bs_prev_1y_age_sessions is not None
                            else None,
                            cf_age_sessions=(prev_snap.cf_age_sessions + 1)
                            if prev_snap.cf_age_sessions is not None
                            else None,
                            piotroski_age_sessions=(prev_snap.piotroski_age_sessions + 1)
                            if prev_snap.piotroski_age_sessions is not None
                            else None,
                        )
                        last_fund_state[iid] = (idx_t, bumped)
                        return bumped

            meta = dataset.instruments.get(iid)
            filings = dataset.fundamentals_by_instrument.get(iid, ())
            snap = aggregate_pit_ttm_fundamentals(
                filings,
                date_t,
                sector=meta.sector if meta else None,
                industry=meta.industry if meta else None,
                consolidation_mode=config.consolidation_mode,
                include_synthetic=include_synth,
                observed_sessions=all_sessions,
                calendar=cal,
                require_explicit_inr_unit=config.require_explicit_inr_unit,
            )
            last_fund_state[iid] = (idx_t, snap)
            return snap

        _dummy_df = pd.DataFrame()

        # ── Execute Deterministic 12-Step Loop Chronologically Across Eval Dates ──
        for date_t in eval_dates:
            idx_t = session_idx_map[date_t]
            clean_tr_by_iid: dict[int, _CachedSliceOutput] = {}
            clean_split_by_iid: dict[int, _CachedSliceOutput] = {}
            liq_gate_by_iid: dict[int, Any] = {}
            fund_by_iid: dict[int, PITFundamentalSnapshot] = {}
            beta_by_iid: dict[int, float | None] = {}
            log_mcap_by_iid: dict[int, float | None] = {}
            eligible_flags: dict[int, bool] = {}
            n_eligible_t = 0

            # Pre-compute causal views per master instrument strictly <= date_t
            for iid in master_ids:
                meta = dataset.instruments.get(iid)
                elig = _universe_matches_on_date(
                    constituents_by_iid=constituents_by_iid,
                    meta=meta,
                    instrument_id=iid,
                    as_of_date=date_t,
                    universe=config.universe,
                    explicit_ids=explicit_ids,
                )
                eligible_flags[iid] = elig
                if not elig:
                    continue
                n_eligible_t += 1

                bars_i = dataset.bars_by_instrument.get(iid, {})
                mcaps_i = sorted_mcaps[iid]
                mcap_dates_i = sorted_mcap_dates[iid]
                liq_i = liq_map.get(iid)

                clean_tr = slice_cache_tr.get_clean_buffers(iid, as_of_date=date_t, mode="total_return")
                clean_split = slice_cache_split.get_clean_buffers(iid, as_of_date=date_t, mode="split_bonus_only")
                clean_tr_by_iid[iid] = clean_tr
                clean_split_by_iid[iid] = clean_split

                raw_tail: list[date] | None = None
                if len(clean_split.buffers.dates) < 20:
                    b_dates_i = sorted_bar_dates[iid]
                    end_p_i = bisect_right(b_dates_i, date_t)
                    raw_tail = b_dates_i[max(0, end_p_i - 20) : end_p_i]

                liq_gate_by_iid[iid] = evaluate_upstream_liquidity_gate(
                    clean_bars_df=clean_split.buffers,
                    raw_bars_by_date=bars_i,
                    bar_liquidity_by_date=liq_i,
                    as_of_date=date_t,
                    min_adv_20=config.min_adv_20,
                    min_adtv_20_inr=config.min_adtv_20_inr,
                    min_active_ratio=0.75,
                    lookback_window_for_activity=20,
                    session_index_map=session_idx_map,
                    raw_tail_dates=raw_tail,
                    include_synthetic=include_synth,
                )

                if any_requires_fund:
                    fund_by_iid[iid] = _get_fund_snapshot(iid, date_t, idx_t)

                if any_requires_beta or config.horizons:
                    buf_tr = clean_tr.buffers
                    s_idx_arr = clean_tr.session_indices
                    ns_arr = clean_tr.non_suspended_flags
                    start_b = max(0, idx_t - 252)
                    lookback_start_b = all_sessions[start_b]
                    unsup_in_beta_win = (
                        clean_tr.latest_unsupported_ex_date is not None
                        and clean_tr.latest_unsupported_ex_date >= lookback_start_b
                    )
                    if (
                        idx_t >= 120
                        and not unsup_in_beta_win
                        and len(buf_tr.dates) >= 121
                        and s_idx_arr is not None
                        and ns_arr is not None
                    ):
                        tail_n = min(len(buf_tr.closes), 255)
                        s_sub = s_idx_arr[-tail_n:]
                        c_sub = buf_tr.closes[-tail_n:]
                        ns_sub = ns_arr[-tail_n:]
                        valid_mask = (
                            (s_sub[1:] >= start_b + 1)
                            & (s_sub[:-1] == s_sub[1:] - 1)
                            & (c_sub[:-1] > 0.0)
                            & (c_sub[1:] > 0.0)
                            & ns_sub[1:]
                        )
                        idx_v = np.flatnonzero(valid_mask)
                        if len(idx_v) >= 120:
                            bm_v = bm_ret_by_idx[s_sub[idx_v + 1]]
                            fin_bm = np.isfinite(bm_v)
                            if int(np.count_nonzero(fin_bm)) >= 120:
                                idx_f = idx_v[fin_bm]
                                x_b = bm_v[fin_bm]
                                y_b = (c_sub[idx_f + 1] / c_sub[idx_f]) - 1.0
                                var_x = float(np.var(x_b, ddof=1))
                                if math.isfinite(var_x) and var_x > 1e-14:
                                    cov_xy = float(np.cov(y_b, x_b, ddof=1)[0, 1])
                                    beta_by_iid[iid] = (cov_xy / var_x) if math.isfinite(cov_xy) else None
                                else:
                                    beta_by_iid[iid] = None
                            else:
                                beta_by_iid[iid] = None
                        else:
                            beta_by_iid[iid] = None
                    else:
                        beta_by_iid[iid] = None

                if config.neutralization_mode == "sector_and_size_ols":
                    mc_idx = bisect_right(mcap_dates_i, date_t) - 1
                    if mc_idx >= 0:
                        mc_rec = mcaps_i[mc_idx]
                        mc_d_idx = session_idx_map.get(mc_rec.trading_date)
                        mc_age = (
                            (idx_t - mc_d_idx)
                            if mc_d_idx is not None
                            else (date_t - mc_rec.trading_date).days
                        )
                        mc_val = float(mc_rec.market_cap_inr)
                        if mc_age <= 5 and math.isfinite(mc_val) and mc_val > 0:
                            log_mcap_by_iid[iid] = math.log(mc_val)

            # Evaluate each requested factor across master universe
            for code in config.factor_codes:
                spec = specs[code]
                raw_map: dict[int, float | None] = {}
                miss_map: dict[int, MissingReason] = {}

                for iid in master_ids:
                    elig = eligible_flags[iid]
                    if not elig:
                        raw_map[iid] = None
                        miss_map[iid] = MissingReason.INELIGIBLE_SECURITY
                        continue

                    meta = dataset.instruments.get(iid)
                    bars_i = dataset.bars_by_instrument.get(iid, {})
                    actions_i = sorted_actions[iid]
                    mcaps_i = sorted_mcaps[iid]
                    mcap_dates_i = sorted_mcap_dates[iid]
                    liq_i = liq_map.get(iid)

                    c_tr = clean_tr_by_iid[iid]
                    c_sp = clean_split_by_iid[iid]
                    lb_span = max(
                        spec.lookback_sessions,
                        (spec.min_history_bars - 1) if spec.min_history_bars > 1 else 0,
                    )
                    lb_start_f = (
                        all_sessions[max(0, idx_t - lb_span)]
                        if lb_span > 0
                        else date_t
                    )

                    def _wrap_quarantine(cached: _CachedSliceOutput) -> CleanCASliceResult:
                        q_reasons: list[str] = []
                        if cached.latest_unsupported_ex_date is not None:
                            if cached.latest_unsupported_ex_date >= lb_start_f:
                                q_reasons.append("LOOKBACK_UNSUPPORTED_ACTION")
                            if len(cached.buffers.dates) < spec.min_history_bars:
                                q_reasons.append("INSUFFICIENT_CLEAN_HISTORY_POST_ACTION")
                        return CleanCASliceResult(
                            adjusted_df=_dummy_df,
                            sliced_from_date=cached.sliced_from_date,
                            latest_unsupported_ex_date=cached.latest_unsupported_ex_date,
                            quarantined_window=bool(q_reasons),
                            quarantine_reasons=tuple(q_reasons),
                            quarantined_events=cached.quarantined_events,
                            warnings=(),
                        )

                    res = compute_atomic_factor_for_instrument(
                        instrument_id=iid,
                        factor_code=code,
                        version=config.factor_version,
                        as_of_date=date_t,
                        listed_date=meta.listed_date if meta else None,
                        eligible_in_universe=True,
                        liquidity_gate=liq_gate_by_iid[iid],
                        clean_tr_slice=_wrap_quarantine(c_tr),
                        clean_split_slice=_wrap_quarantine(c_sp),
                        raw_bars_by_date=bars_i,
                        bar_liquidity_by_date=liq_i,
                        actions=actions_i,
                        market_caps=mcaps_i,
                        fund_snapshot=fund_by_iid.get(iid),
                        causal_beta=beta_by_iid.get(iid),
                        include_synthetic=include_synth,
                        session_index_map=session_idx_map,
                        return_convention=config.return_convention,
                        clean_tr_buffers=c_tr.buffers,
                        clean_split_buffers=c_sp.buffers,
                        sorted_mcap_dates=mcap_dates_i,
                        max_fundamental_age_override=config.max_fundamental_age_override,
                    )
                    raw_map[iid] = res.value
                    if res.missing_reason is not None:
                        miss_map[iid] = res.missing_reason

                if code == "mom_sector_rel":
                    raw_map = _apply_mom_sector_rel_centering(raw_map, miss_map, sectors_map)

                raw_factors[code][date_t] = raw_map
                processed = process_cross_section_date(
                    trading_date=date_t,
                    factor_code=code,
                    raw_by_instrument=raw_map,
                    missing_reason_by_instrument=miss_map,
                    sectors_by_instrument=sectors_map,
                    log_mcaps_by_instrument=log_mcap_by_iid,
                    n_master=len(master_ids),
                    n_eligible=n_eligible_t,
                    neutralization_mode=config.neutralization_mode,
                    ic_min_n=config.ic_min_n,
                    quintile_min_n=config.quintile_min_n,
                )
                processed_factors[code][date_t] = processed
                for reason_k, cnt in processed.missing_counts.items():
                    missing_totals[code][reason_k] += cnt

            # Compute causal forward returns per horizon for eligible names on `date_t`
            for h in config.horizons:
                fwd_map: dict[int, ForwardReturnObservation] = {}
                stress_map: dict[int, float] = {}
                dc = delisting_counters[h]
                for iid in master_ids:
                    if not eligible_flags[iid]:
                        continue
                    obs = compute_forward_return_for_instrument(
                        dataset,
                        iid,
                        sessions=all_sessions,
                        idx_t=idx_t,
                        horizon_sessions=h,
                        exit_convention=config.exit_convention,
                        include_synthetic=include_synth,
                        max_exit_wait_sessions=config.max_exit_wait_sessions,
                        causal_beta=beta_by_iid.get(iid),
                    )
                    fwd_map[iid] = obs
                    if obs.stress_minus_100_return is not None:
                        stress_map[iid] = obs.stress_minus_100_return
                    if obs.status == "FORCED_DELISTING":
                        dc["forced"] += 1
                    elif obs.status == "UNRESOLVED_DELISTING":
                        dc["unresolved_delisting"] += 1
                        dc["exposures"].append(
                            {
                                "instrument_id": iid,
                                "signal_date": date_t.isoformat(),
                                "pre_halt_entry_open": obs.pre_halt_exposure_px,
                            }
                        )
                    elif obs.status == "UNRESOLVED_SUSPENSION":
                        dc["unresolved_suspension"] += 1
                    elif obs.status == "EXTENDED_SUSPENSION_EXIT":
                        dc["extended"] += 1
                    elif obs.status == "QUARANTINED_ACTION":
                        dc["quarantined_ca"] += 1

                forward_returns[h][date_t] = fwd_map
                stress_returns[h][date_t] = stress_map

        delisting_summary: dict[int, DelistingExposureSummary] = {
            h: DelistingExposureSummary(
                forced_delistings_count=dc["forced"],
                unresolved_delistings_count=dc["unresolved_delisting"],
                unresolved_suspensions_count=dc["unresolved_suspension"],
                extended_exits_count=dc["extended"],
                quarantined_action_count=dc["quarantined_ca"],
                unresolved_exposures=tuple(dc["exposures"][:50]),
            )
            for h, dc in delisting_counters.items()
        }

        repro_hash = _compute_panel_reproducibility_hash(
            config=config,
            factor_code_hashes=code_hashes,
            evaluation_dates=eval_dates,
            processed_factors=processed_factors,
            forward_returns=forward_returns,
        )

        epistemic_cap: Literal["L1_TECHNICAL", "UNRESTRICTED"] = (
            "L1_TECHNICAL" if dataset.is_synthetic else "UNRESTRICTED"
        )

        return PITPanel(
            config=config,
            sessions=tuple(all_sessions),
            evaluation_dates=eval_dates,
            master_instrument_ids=master_ids,
            provenance_tier=dataset.provenance_tier,
            is_synthetic=dataset.is_synthetic,
            is_official_feed=dataset.is_official_feed,
            epistemic_cap=epistemic_cap,
            benchmark_return_type=benchmark_return_type,
            factor_specs=specs,
            factor_code_hashes=code_hashes,
            raw_factors=raw_factors,
            processed_factors=processed_factors,
            forward_returns=forward_returns,
            stress_minus_100_returns=stress_returns,
            missing_summary_by_factor=missing_totals,
            delisting_summary_by_horizon=delisting_summary,
            warnings=tuple(dict.fromkeys(panel_warnings)),
            reproducibility_hash=repro_hash,
        )

"""
StockPile — Phase 1 Stage 1.4 Single-Track PIT Fundamental & SEBI LODR TTM Engine

Implements deterministic accounting aggregation per Owner Decisions 3 & 4 and WS1 Sec 4.2:
- Strictly `allow_legacy_without_published_at=False` and zero `QuarterlyResult` usage.
- Strict company-level consolidation track isolation (no consolidated/standalone stitching).
- Normalized INR monetary units only (rejects/quarantines Lakhs/Crores/foreign units).
- Total-INR P&L TTM summation (excluding per-share `eps`), SEBI LODR Q4 synthesis
  `Q4 = FY - (Q1 + Q2 + Q3)` with restatement drift safeguard, half-yearly `Q2` rolling
  OCF/FCF (`H1_curr + H2_prev`), latest BS snapshot (`BookEquity = total_equity` else
  `total_assets - total_liabilities` on same filing), and Piotroski `>= 5` criteria.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from backend.app.backtesting.types import FundamentalRecord
from backend.app.core.market_calendar import IndianMarketCalendar
from backend.app.data.ingestion.fundamental_loader import (
    _normalize_observed_sessions,
    _resolve_pub_date_precomputed,
    select_point_in_time_fundamentals,
    validate_inr_monetary_unit,
)
from backend.app.engines.fundamental.engine import _is_financial_sector, piotroski_f_score_detailed

_UNIT_FIELDS = ("monetary_unit", "currency_unit", "unit", "scale", "reporting_unit")
_PNL_TOTAL_FLOW_KEYS = ("revenue", "gross_profit", "operating_profit", "ebit", "net_profit")


@dataclass(frozen=True)
class PITFundamentalSnapshot:
    """Point-in-time aggregated fundamental snapshot strictly available `<= as_of_date`."""

    as_of_date: date
    consolidation_track: str | None
    is_financial_sector: bool
    is_synthetic: bool
    has_invalid_unit: bool
    unit_error: str | None
    warnings: tuple[str, ...]

    # Trailing 12M INR P&L flows (never raw per-share EPS)
    revenue_ttm: float | None
    gross_profit_ttm: float | None
    operating_profit_ttm: float | None
    ebit_ttm: float | None
    net_profit_ttm: float | None
    pnl_method: str | None
    pnl_age_sessions: int | None
    is_annual_fallback: bool

    # Latest point-in-time Balance Sheet snapshot & 1-year prior BS snapshot
    total_assets: float | None
    total_equity: float | None
    book_equity_pit: float | None
    book_equity_source: str | None
    current_assets: float | None
    current_liabilities: float | None
    total_liabilities: float | None
    long_term_debt: float | None
    total_debt: float | None
    cash_and_equivalents: float | None
    shares_outstanding: float | None
    bs_age_sessions: int | None
    total_assets_prev_1y: float | None
    total_equity_prev_1y: float | None
    book_equity_prev_1y: float | None
    bs_prev_1y_age_sessions: int | None

    # Trailing 12M Cash Flow (annual or semi-annual H1_curr + H2_prev)
    operating_cash_flow_ttm: float | None
    free_cash_flow_ttm: float | None
    cf_method: str | None
    cf_age_sessions: int | None

    # Piotroski F-Score (normalized 0-100 requiring >= 5 evaluable criteria)
    piotroski_score_0_100: float | None
    piotroski_evaluable_criteria: int
    piotroski_age_sessions: int | None
    has_any_filings: bool = False
    has_pit_excluded_filings: bool = False
    has_null_published_at_filings: bool = False
    has_pit_excluded_annual_filings: bool = False


def is_financial_company(sector: str | None, industry: str | None = None) -> bool:
    """Return True if sector/industry classifies company inside Financial Services."""
    return _is_financial_sector(sector or "") or _is_financial_sector(industry or "")


def _finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _filing_to_dict(row: FundamentalRecord | dict[str, Any]) -> dict[str, Any]:
    if isinstance(row, FundamentalRecord):
        out = {
            "instrument_id": row.instrument_id,
            "fiscal_year": row.fiscal_year,
            "fiscal_quarter": row.fiscal_quarter,
            "filing_revision": row.filing_revision,
            "is_consolidated": bool(row.is_consolidated),
            "is_restated": bool(row.is_restated),
            "is_synthetic": bool(row.is_synthetic),
            "period_end_date": row.period_end_date,
            "published_at": row.published_at,
        }
        out.update(row.metrics)
        return out
    return dict(row)


def _check_filing_inr_unit(filing: dict[str, Any], *, require_explicit: bool = False) -> tuple[bool, str | None]:
    explicit_found = False
    for uk in _UNIT_FIELDS:
        raw_u = filing.get(uk)
        if raw_u is not None and str(raw_u).strip():
            explicit_found = True
            try:
                validate_inr_monetary_unit(raw_u, field_context=f"filing({uk})")
            except ValueError as exc:
                return False, str(exc)
    if require_explicit and not explicit_found:
        return False, "Missing explicit monetary_unit='INR' when require_explicit_inr_unit=True"
    return True, None


def _trading_session_age(
    pub_at: datetime,
    as_of_date: date,
    *,
    session_grid: tuple[list[date], set[date]] | None,
    calendar: IndianMarketCalendar | None,
) -> int:
    cal = calendar or IndianMarketCalendar()
    eff_date = _resolve_pub_date_precomputed(pub_at, cal, session_grid)
    if eff_date >= as_of_date:
        return 0
    if session_grid is not None:
        ordered, _ = session_grid
        asof_idx = bisect_right(ordered, as_of_date) - 1
        if asof_idx < 0:
            return 0
        if eff_date >= ordered[0]:
            pub_idx = bisect_right(ordered, eff_date) - 1
            return max(0, asof_idx - max(0, pub_idx))
        cal_days_before = (ordered[0] - eff_date).days
        est_prior_sessions = max(1, (cal_days_before * 252) // 365)
        return asof_idx + est_prior_sessions
    cal_days = max(0, (as_of_date - eff_date).days)
    return (cal_days * 252) // 365


def select_single_track_pit_fundamentals(
    filings: Sequence[FundamentalRecord | dict[str, Any]],
    as_of_date: date,
    *,
    consolidation_mode: Literal[
        "consolidated_first_single_track",
        "consolidated",
        "standalone",
    ] = "consolidated_first_single_track",
    include_synthetic: bool = False,
    observed_sessions: Sequence[date] | None = None,
    calendar: IndianMarketCalendar | None = None,
    require_explicit_inr_unit: bool = False,
) -> tuple[list[dict[str, Any]], str | None, bool, str | None, list[str]]:
    """Select PIT-visible filings strictly isolating a single consolidation track per company."""
    normalized = [_filing_to_dict(r) for r in filings]
    warnings: list[str] = []

    if consolidation_mode == "consolidated":
        chosen_track = "consolidated"
    elif consolidation_mode == "standalone":
        chosen_track = "standalone"
    elif consolidation_mode == "consolidated_first_single_track":
        consol_visible, w_c = select_point_in_time_fundamentals(
            normalized,
            as_of_date,
            consolidation_mode="consolidated",
            include_synthetic=include_synthetic,
            allow_legacy_without_published_at=False,
            calendar=calendar,
            observed_sessions=observed_sessions,
        )
        if consol_visible:
            chosen_track = "consolidated"
            selected_raw, warnings = consol_visible, w_c
        else:
            chosen_track = "standalone"
            selected_raw, warnings = select_point_in_time_fundamentals(
                normalized,
                as_of_date,
                consolidation_mode="standalone",
                include_synthetic=include_synthetic,
                allow_legacy_without_published_at=False,
                calendar=calendar,
                observed_sessions=observed_sessions,
            )
    else:
        raise ValueError(f"Unsupported consolidation_mode={consolidation_mode!r}")

    if consolidation_mode != "consolidated_first_single_track":
        selected_raw, warnings = select_point_in_time_fundamentals(
            normalized,
            as_of_date,
            consolidation_mode=chosen_track,  # type: ignore[arg-type]
            include_synthetic=include_synthetic,
            allow_legacy_without_published_at=False,
            calendar=calendar,
            observed_sessions=observed_sessions,
        )

    valid_rows: list[dict[str, Any]] = []
    for row in selected_raw:
        ok, err = _check_filing_inr_unit(row, require_explicit=require_explicit_inr_unit)
        if not ok:
            return [], chosen_track, True, err, warnings
        valid_rows.append(row)

    return valid_rows, (chosen_track if valid_rows else None), False, None, warnings


def _prev_fiscal_quarter(fy: int, fq: int) -> tuple[int, int]:
    if fq > 1:
        return fy, fq - 1
    return fy - 1, 4


def _book_equity_from_filing(filing: dict[str, Any]) -> tuple[float | None, str | None]:
    """Ratified Decision 4: use `total_equity` else `total_assets - total_liabilities` on same INR filing."""
    ok, _ = _check_filing_inr_unit(filing, require_explicit=False)
    if not ok:
        return None, None
    te = _finite_float(filing.get("total_equity"))
    if te is not None:
        return te, "total_equity"
    ta = _finite_float(filing.get("total_assets"))
    tl = _finite_float(filing.get("total_liabilities"))
    if ta is not None and tl is not None:
        return ta - tl, "assets_minus_liabilities"
    return None, None


def _pick_effective_pub_dt(filing: dict[str, Any]) -> datetime:
    pub = filing.get("published_at")
    if isinstance(pub, datetime):
        return pub
    return datetime.min.replace(tzinfo=UTC)


def aggregate_pit_ttm_fundamentals(
    filings: Sequence[FundamentalRecord | dict[str, Any]],
    as_of_date: date,
    *,
    sector: str | None = None,
    industry: str | None = None,
    consolidation_mode: Literal[
        "consolidated_first_single_track",
        "consolidated",
        "standalone",
    ] = "consolidated_first_single_track",
    include_synthetic: bool = False,
    observed_sessions: Sequence[date] | None = None,
    calendar: IndianMarketCalendar | None = None,
    require_explicit_inr_unit: bool = False,
) -> PITFundamentalSnapshot:
    """Compute PIT single-track TTM P&L, latest BS snapshot, rolling CF, and Piotroski `<= as_of_date`."""
    calendar_eff = calendar or IndianMarketCalendar()
    session_grid = _normalize_observed_sessions(observed_sessions)
    any_filings = False
    any_pit_excluded = False
    any_null_pub = False
    any_pit_excluded_annual = False
    for fl in filings:
        if isinstance(fl, dict):
            is_syn = bool(fl.get("is_synthetic", False))
            pub_at = fl.get("published_at")
            pe_d = fl.get("period_end_date")
            fq_raw = fl.get("fiscal_quarter")
        else:
            is_syn = bool(getattr(fl, "is_synthetic", False))
            pub_at = getattr(fl, "published_at", None)
            pe_d = getattr(fl, "period_end_date", None)
            fq_raw = getattr(fl, "fiscal_quarter", None)
        if not include_synthetic and is_syn:
            continue
        period_reached = pe_d is None or pe_d <= as_of_date
        if not period_reached:
            continue
        any_filings = True
        if pub_at is None:
            any_null_pub = True
            any_pit_excluded = True
            if fq_raw is None:
                any_pit_excluded_annual = True
        else:
            eff_pub = _resolve_pub_date_precomputed(pub_at, calendar_eff, session_grid)
            if eff_pub > as_of_date:
                any_pit_excluded = True
                if fq_raw is None:
                    any_pit_excluded_annual = True

    selected, track, has_bad_unit, unit_err, warnings = select_single_track_pit_fundamentals(
        filings,
        as_of_date,
        consolidation_mode=consolidation_mode,
        include_synthetic=include_synthetic,
        observed_sessions=observed_sessions,
        calendar=calendar_eff,
        require_explicit_inr_unit=require_explicit_inr_unit,
    )
    is_fin = is_financial_company(sector, industry)
    any_synth = any(bool(r.get("is_synthetic")) for r in selected)

    if has_bad_unit or not selected:
        return PITFundamentalSnapshot(
            as_of_date=as_of_date,
            consolidation_track=track,
            is_financial_sector=is_fin,
            is_synthetic=any_synth,
            has_invalid_unit=has_bad_unit,
            unit_error=unit_err,
            warnings=tuple(warnings),
            revenue_ttm=None,
            gross_profit_ttm=None,
            operating_profit_ttm=None,
            ebit_ttm=None,
            net_profit_ttm=None,
            pnl_method=None,
            pnl_age_sessions=None,
            is_annual_fallback=False,
            total_assets=None,
            total_equity=None,
            book_equity_pit=None,
            book_equity_source=None,
            current_assets=None,
            current_liabilities=None,
            total_liabilities=None,
            long_term_debt=None,
            total_debt=None,
            cash_and_equivalents=None,
            shares_outstanding=None,
            bs_age_sessions=None,
            total_assets_prev_1y=None,
            total_equity_prev_1y=None,
            book_equity_prev_1y=None,
            bs_prev_1y_age_sessions=None,
            operating_cash_flow_ttm=None,
            free_cash_flow_ttm=None,
            cf_method=None,
            cf_age_sessions=None,
            piotroski_score_0_100=None,
            piotroski_evaluable_criteria=0,
            piotroski_age_sessions=None,
            has_any_filings=any_filings,
            has_pit_excluded_filings=any_pit_excluded,
            has_null_published_at_filings=any_null_pub,
            has_pit_excluded_annual_filings=any_pit_excluded_annual,
        )

    quarters: dict[tuple[int, int], dict[str, Any]] = {}
    annuals: dict[int, dict[str, Any]] = {}
    for row in selected:
        fy = int(row["fiscal_year"])
        fq = row.get("fiscal_quarter")
        if fq is None:
            annuals[fy] = row
        else:
            quarters[(fy, int(fq))] = row

    # Synthesize Q4 = FY - (Q1 + Q2 + Q3) when Q4 absent and Q1..Q3 + FY match same track
    q4_synth_flags: set[int] = set()
    skipped_q4_fys: set[int] = set()
    for fy, fy_row in sorted(annuals.items()):
        if (fy, 4) in quarters:
            continue
        q1, q2, q3 = quarters.get((fy, 1)), quarters.get((fy, 2)), quarters.get((fy, 3))
        if q1 is None or q2 is None or q3 is None:
            continue

        fy_rev = int(fy_row.get("filing_revision") or 1)
        max_q_rev = max(
            int(q1.get("filing_revision") or 1),
            int(q2.get("filing_revision") or 1),
            int(q3.get("filing_revision") or 1),
        )
        drift_suspicious = fy_rev > max_q_rev and bool(fy_row.get("is_restated"))
        if fy_rev > max_q_rev:
            warnings.append(
                f"RESTATEMENT_DRIFT_WARNING: FY{fy} revision={fy_rev} exceeds interim Q1-Q3 revisions ({max_q_rev})"
            )

        synth_q4: dict[str, Any] = {
            "instrument_id": fy_row["instrument_id"],
            "fiscal_year": fy,
            "fiscal_quarter": 4,
            "filing_revision": fy_rev,
            "is_consolidated": fy_row.get("is_consolidated"),
            "is_restated": fy_row.get("is_restated"),
            "is_synthetic": fy_row.get("is_synthetic"),
            "period_end_date": fy_row["period_end_date"],
            "published_at": max(
                _pick_effective_pub_dt(fy_row),
                _pick_effective_pub_dt(q1),
                _pick_effective_pub_dt(q2),
                _pick_effective_pub_dt(q3),
            ),
            "_synthesized_q4": True,
        }
        inconsistent_rev = False
        for metric_k in _PNL_TOTAL_FLOW_KEYS:
            vf = _finite_float(fy_row.get(metric_k))
            v1 = _finite_float(q1.get(metric_k))
            v2 = _finite_float(q2.get(metric_k))
            v3 = _finite_float(q3.get(metric_k))
            if vf is not None and v1 is not None and v2 is not None and v3 is not None:
                q4_val = vf - (v1 + v2 + v3)
                if metric_k == "revenue" and vf >= 0 and q4_val < -1e-6:
                    inconsistent_rev = True
                synth_q4[metric_k] = q4_val
            else:
                synth_q4[metric_k] = None
        if drift_suspicious and inconsistent_rev:
            warnings.append(
                f"Skipped inconsistent Q4 synthesis for restated FY{fy}; annual fallback preferred"
            )
            skipped_q4_fys.add(fy)
            continue
        quarters[(fy, 4)] = synth_q4
        q4_synth_flags.add(fy)

    # ── 1. P&L TTM Flows (total INR only; NEVER raw per-share eps) ──────────────
    pnl_ttm: dict[str, float | None] = {k: None for k in _PNL_TOTAL_FLOW_KEYS}
    pnl_method: str | None = None
    pnl_age: int | None = None
    is_annual_fallback = False

    latest_annual_fy = max(annuals.keys()) if annuals else None
    latest_annual_pe = annuals[latest_annual_fy].get("period_end_date") if latest_annual_fy is not None else None

    if quarters:
        latest_fy_q = max(quarters.keys())
        chain: list[dict[str, Any]] = []
        cur_key = latest_fy_q
        for _ in range(4):
            item = quarters.get(cur_key)
            if item is None:
                break
            chain.append(item)
            cur_key = _prev_fiscal_quarter(*cur_key)
        if len(chain) == 4:
            pe_dates = [c["period_end_date"] for c in chain if c.get("period_end_date") is not None]
            chain_fys = [int(c["fiscal_year"]) for c in chain if c.get("fiscal_year") is not None]
            stale_vs_annual = (
                latest_annual_fy is not None
                and (
                    any(fy_c in skipped_q4_fys for fy_c in chain_fys)
                    or (
                        latest_annual_fy in skipped_q4_fys
                        and (not chain_fys or max(chain_fys) <= latest_annual_fy)
                    )
                    or (latest_annual_pe is not None and pe_dates and latest_annual_pe > max(pe_dates))
                )
            )
            if len(pe_dates) == 4 and (max(pe_dates) - min(pe_dates)).days <= 420 and not stale_vs_annual:
                latest_q = chain[0]
                pnl_age = _trading_session_age(
                    _pick_effective_pub_dt(latest_q),
                    as_of_date,
                    session_grid=session_grid,
                    calendar=calendar_eff,
                )
                for metric_k in _PNL_TOTAL_FLOW_KEYS:
                    vals = [_finite_float(c.get(metric_k)) for c in chain]
                    if all(v is not None for v in vals):
                        pnl_ttm[metric_k] = float(sum(v for v in vals if v is not None))
                if any(pnl_ttm[k] is not None for k in ("revenue", "net_profit", "operating_profit", "ebit")):
                    pnl_method = (
                        "quarterly_ttm_with_synthesized_q4"
                        if any(c.get("_synthesized_q4") for c in chain)
                        else "quarterly_ttm"
                    )
                    if pnl_ttm["ebit"] is None and pnl_ttm["operating_profit"] is not None:
                        pnl_ttm["ebit"] = pnl_ttm["operating_profit"]

    # Fill missing P&L flows or full fallback from latest annual FY when quarterly chain unavailable
    if annuals:
        latest_fy = max(annuals.keys())
        fy_row = annuals[latest_fy]
        fy_age = _trading_session_age(
            _pick_effective_pub_dt(fy_row),
            as_of_date,
            session_grid=session_grid,
            calendar=calendar_eff,
        )
        if pnl_method is None:
            is_annual_fallback = True
            pnl_method = "annual_fallback"
            pnl_age = fy_age
            for metric_k in _PNL_TOTAL_FLOW_KEYS:
                pnl_ttm[metric_k] = _finite_float(fy_row.get(metric_k))
            if pnl_ttm["ebit"] is None and pnl_ttm["operating_profit"] is not None:
                pnl_ttm["ebit"] = pnl_ttm["operating_profit"]
        elif pnl_ttm["net_profit"] is None or pnl_ttm["gross_profit"] is None:
            # Do not mix partial annual values into quarterly sums; fall back cleanly if primary metric missing
            pass

    if pnl_ttm["ebit"] is None and pnl_ttm["operating_profit"] is not None:
        pnl_ttm["ebit"] = pnl_ttm["operating_profit"]

    # ── 2. Balance Sheet Point-in-Time Snapshot (never summed across quarters) ─
    bs_candidates = [
        r
        for r in selected
        if (
            _finite_float(r.get("total_assets")) is not None
            or _finite_float(r.get("total_equity")) is not None
        )
        and (r.get("fiscal_quarter") is None or int(r["fiscal_quarter"]) in (2, 4))
    ]
    if not bs_candidates:
        bs_candidates = [
            r
            for r in selected
            if (
                _finite_float(r.get("total_assets")) is not None
                or _finite_float(r.get("total_equity")) is not None
            )
        ]

    bs_latest = bs_candidates[0] if bs_candidates else None
    total_assets = _finite_float(bs_latest.get("total_assets")) if bs_latest else None
    total_equity_raw = _finite_float(bs_latest.get("total_equity")) if bs_latest else None
    book_equity_pit, book_equity_source = _book_equity_from_filing(bs_latest) if bs_latest else (None, None)
    current_assets = _finite_float(bs_latest.get("current_assets")) if bs_latest else None
    current_liabilities = _finite_float(bs_latest.get("current_liabilities")) if bs_latest else None
    total_liabilities = _finite_float(bs_latest.get("total_liabilities")) if bs_latest else None
    long_term_debt = _finite_float(bs_latest.get("long_term_debt")) if bs_latest else None
    total_debt = _finite_float(bs_latest.get("total_debt")) if bs_latest else None
    cash_and_equiv = _finite_float(bs_latest.get("cash_and_equivalents")) if bs_latest else None
    shares_out = _finite_float(bs_latest.get("shares_outstanding")) if bs_latest else None
    bs_age = (
        _trading_session_age(
            _pick_effective_pub_dt(bs_latest),
            as_of_date,
            session_grid=session_grid,
            calendar=calendar_eff,
        )
        if bs_latest is not None
        else None
    )

    total_assets_prev_1y: float | None = None
    total_equity_prev_1y: float | None = None
    book_equity_prev_1y: float | None = None
    bs_prev_1y_age: int | None = None
    if bs_latest is not None and bs_latest.get("period_end_date") is not None:
        latest_pe = bs_latest["period_end_date"]
        prior_candidates = [
            r
            for r in bs_candidates[1:]
            if r.get("period_end_date") is not None
            and 300 <= (latest_pe - r["period_end_date"]).days <= 430
        ]
        if prior_candidates:
            prev_bs = min(prior_candidates, key=lambda r: abs((latest_pe - r["period_end_date"]).days - 365))
            total_assets_prev_1y = _finite_float(prev_bs.get("total_assets"))
            total_equity_prev_1y = _finite_float(prev_bs.get("total_equity"))
            book_equity_prev_1y, _ = _book_equity_from_filing(prev_bs)
            bs_prev_1y_age = _trading_session_age(
                _pick_effective_pub_dt(prev_bs),
                as_of_date,
                session_grid=session_grid,
                calendar=calendar_eff,
            )

    # ── 3. Cash Flow TTM (FY direct OR rolling Q2 H1_curr + (FY_prev - Q2_prev)) ──
    ocf_ttm: float | None = None
    fcf_ttm: float | None = None
    cf_method: str | None = None
    cf_age: int | None = None

    cf_candidates = [
        r
        for r in selected
        if (
            _finite_float(r.get("operating_cash_flow")) is not None
            or _finite_float(r.get("free_cash_flow")) is not None
        )
        and (r.get("fiscal_quarter") is None or int(r["fiscal_quarter"]) in (2, 4))
    ]
    if cf_candidates:
        latest_cf = cf_candidates[0]
        latest_cf_fq = latest_cf.get("fiscal_quarter")
        latest_cf_fy = int(latest_cf["fiscal_year"])
        if latest_cf_fq is None:
            ocf_ttm = _finite_float(latest_cf.get("operating_cash_flow"))
            fcf_ttm = _finite_float(latest_cf.get("free_cash_flow"))
            cf_method = "annual_fy"
            cf_age = _trading_session_age(
                _pick_effective_pub_dt(latest_cf),
                as_of_date,
                session_grid=session_grid,
                calendar=calendar_eff,
            )
        elif int(latest_cf_fq) == 2:
            fy_prev = annuals.get(latest_cf_fy - 1)
            q2_prev = quarters.get((latest_cf_fy - 1, 2))
            if (
                fy_prev is not None
                and q2_prev is not None
                and latest_cf.get("period_end_date") is not None
                and q2_prev.get("period_end_date") is not None
                and (latest_cf["period_end_date"] - q2_prev["period_end_date"]).days <= 420
            ):
                ocf_h1 = _finite_float(latest_cf.get("operating_cash_flow"))
                ocf_fy_p = _finite_float(fy_prev.get("operating_cash_flow"))
                ocf_q2_p = _finite_float(q2_prev.get("operating_cash_flow"))
                if ocf_h1 is not None and ocf_fy_p is not None and ocf_q2_p is not None:
                    ocf_ttm = ocf_h1 + (ocf_fy_p - ocf_q2_p)

                fcf_h1 = _finite_float(latest_cf.get("free_cash_flow"))
                fcf_fy_p = _finite_float(fy_prev.get("free_cash_flow"))
                fcf_q2_p = _finite_float(q2_prev.get("free_cash_flow"))
                if fcf_h1 is not None and fcf_fy_p is not None and fcf_q2_p is not None:
                    fcf_ttm = fcf_h1 + (fcf_fy_p - fcf_q2_p)

                if ocf_ttm is not None or fcf_ttm is not None:
                    cf_method = "rolling_semi_annual"
                    cf_age = _trading_session_age(
                        _pick_effective_pub_dt(latest_cf),
                        as_of_date,
                        session_grid=session_grid,
                        calendar=calendar_eff,
                    )

        if cf_method is None and annuals:
            latest_fy_cf_key = max(
                (
                    fy
                    for fy, row in annuals.items()
                    if _finite_float(row.get("operating_cash_flow")) is not None
                    or _finite_float(row.get("free_cash_flow")) is not None
                ),
                default=None,
            )
            if latest_fy_cf_key is not None:
                fy_cf_row = annuals[latest_fy_cf_key]
                ocf_ttm = _finite_float(fy_cf_row.get("operating_cash_flow"))
                fcf_ttm = _finite_float(fy_cf_row.get("free_cash_flow"))
                cf_method = "annual_fallback"
                cf_age = _trading_session_age(
                    _pick_effective_pub_dt(fy_cf_row),
                    as_of_date,
                    session_grid=session_grid,
                    calendar=calendar_eff,
                )

    # ── 4. Piotroski F-Score across 2 consecutive annual FY filings (>= 5 criteria) ──
    piotroski_norm: float | None = None
    piotroski_eval = 0
    piotroski_age: int | None = None
    fy_years_desc = sorted(annuals.keys(), reverse=True)
    if len(fy_years_desc) >= 2:
        curr_fy_yr = fy_years_desc[0]
        if (curr_fy_yr - 1) in annuals:
            curr_fy_d = dict(annuals[curr_fy_yr])
            prev_fy_d = dict(annuals[curr_fy_yr - 1])
            curr_be, _ = _book_equity_from_filing(curr_fy_d)
            prev_be, _ = _book_equity_from_filing(prev_fy_d)
            if curr_be is not None:
                curr_fy_d["total_equity"] = curr_be
            if prev_be is not None:
                prev_fy_d["total_equity"] = prev_be
            p_res = piotroski_f_score_detailed(curr_fy_d, prev_fy_d)
            piotroski_eval = p_res.evaluable_criteria
            piotroski_age = _trading_session_age(
                _pick_effective_pub_dt(curr_fy_d),
                as_of_date,
                session_grid=session_grid,
                calendar=calendar_eff,
            )
            if not p_res.insufficient_evidence and p_res.evaluable_criteria >= 5:
                piotroski_norm = p_res.normalized_score_0_100

    return PITFundamentalSnapshot(
        as_of_date=as_of_date,
        consolidation_track=track,
        is_financial_sector=is_fin,
        is_synthetic=any_synth,
        has_invalid_unit=False,
        unit_error=None,
        warnings=tuple(warnings),
        revenue_ttm=pnl_ttm["revenue"],
        gross_profit_ttm=pnl_ttm["gross_profit"],
        operating_profit_ttm=pnl_ttm["operating_profit"],
        ebit_ttm=pnl_ttm["ebit"],
        net_profit_ttm=pnl_ttm["net_profit"],
        pnl_method=pnl_method,
        pnl_age_sessions=pnl_age,
        is_annual_fallback=is_annual_fallback,
        total_assets=total_assets,
        total_equity=total_equity_raw,
        book_equity_pit=book_equity_pit,
        book_equity_source=book_equity_source,
        current_assets=current_assets,
        current_liabilities=current_liabilities,
        total_liabilities=total_liabilities,
        long_term_debt=long_term_debt,
        total_debt=total_debt,
        cash_and_equivalents=cash_and_equiv,
        shares_outstanding=shares_out,
        bs_age_sessions=bs_age,
        total_assets_prev_1y=total_assets_prev_1y,
        total_equity_prev_1y=total_equity_prev_1y,
        book_equity_prev_1y=book_equity_prev_1y,
        bs_prev_1y_age_sessions=bs_prev_1y_age,
        operating_cash_flow_ttm=ocf_ttm,
        free_cash_flow_ttm=fcf_ttm,
        cf_method=cf_method,
        cf_age_sessions=cf_age,
        piotroski_score_0_100=piotroski_norm,
        piotroski_evaluable_criteria=piotroski_eval,
        piotroski_age_sessions=piotroski_age,
        has_any_filings=any_filings,
        has_pit_excluded_filings=any_pit_excluded,
        has_null_published_at_filings=any_null_pub,
        has_pit_excluded_annual_filings=any_pit_excluded_annual,
    )

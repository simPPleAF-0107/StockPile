"""
Test-Only Stage 1.4 Level-1 Synthetic Market & Fundamental Panel Generator

Produces deterministic synthetic NSE-shaped fixtures (`N = 36`, `T = 1,008`) strictly tagged
`is_synthetic=True, provenance_tier='synthetic'` for technical pipeline verification only.
Never claim real Indian-market alpha, execution edge, or profitability from this fixture.
Leaves Stage 1.1's `SyntheticResearchProvider` backward-compatible and untouched.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np

from backend.app.backtesting.data_loader import BarLiquidityRecord, ResearchDatasetBundle
from backend.app.backtesting.types import (
    BatchProvenance,
    CorporateActionEvent,
    FundamentalRecord,
    HistoricalDataset,
    IndexBar,
    IndexMembershipInterval,
    InstrumentMeta,
    MarketCapRecord,
    PriceBar,
)

_IST = ZoneInfo("Asia/Kolkata")
_PX_Q = Decimal("0.0001")
_PAISE_Q = Decimal("0.01")
SYNTH_WS2_SOURCE = "synthetic_stage14_ws2_level1"

SECTORS_6: tuple[str, ...] = (
    "Information Technology",
    "Financial Services",
    "Healthcare",
    "Industrials",
    "Consumer Staples",
    "Energy",
)


def generate_observed_weekday_sessions(start_year: int = 2019, count: int = 1008) -> list[date]:
    """Generate `count` deterministic weekday market sessions (including pre-2024 years)."""
    days: list[date] = []
    cur = date(start_year, 1, 2)
    # Include special NSE Muhurat Sunday session to validate observed-session calendar handling
    muhurat_special = date(2020, 11, 14)
    while len(days) < count:
        if cur.weekday() < 5 or cur == muhurat_special:
            # Skip Jan 26 & Aug 15 fixed non-weekend dates so pre-2024 holidays appear cleanly
            if not ((cur.month == 1 and cur.day == 26) or (cur.month == 8 and cur.day == 15)):
                days.append(cur)
        cur += timedelta(days=1)
    return days


def build_stage14_level1_synthetic_bundle(
    *,
    mode: Literal["planted_alpha", "pure_noise"] = "planted_alpha",
    seed: int = 1402,
    n_sessions: int = 1008,
    benchmark_return_type: str = "PRI",
) -> tuple[ResearchDatasetBundle, list[date]]:
    """Build deterministic N=36, T=1,008 synthetic L1 technical-validation bundle."""
    if n_sessions < 756:
        raise ValueError(f"WS1 Level-1 synthetic fixture requires T >= 756 sessions, got {n_sessions}")
    rng = np.random.default_rng(seed)
    sessions = generate_observed_weekday_sessions(2019, n_sessions)

    instruments: dict[int, InstrumentMeta] = {}
    bars_by_instrument: dict[int, dict[date, PriceBar]] = {}
    liq_by_instrument: dict[int, dict[date, BarLiquidityRecord]] = {}
    actions_by_instrument: dict[int, list[CorporateActionEvent]] = {}
    fundamentals_by_instrument: dict[int, list[FundamentalRecord]] = {}
    market_caps_by_instrument: dict[int, list[MarketCapRecord]] = {}
    index_constituents: list[IndexMembershipInterval] = []

    # 30 active (5 per sector across 6 sectors) + 2 forced delisted + 2 unresolved delisted + 2 RIGHTS/MERGER = 36
    # IDs 1..30 active, 31..32 forced delisted, 33..34 unresolved delisted, 35 RIGHTS, 36 MERGER
    mid_idx = n_sessions // 2
    delist_idx_1 = int(n_sessions * 0.72)
    delist_idx_2 = int(n_sessions * 0.82)
    rights_idx = int(n_sessions * 0.55)
    merger_idx = int(n_sessions * 0.62)
    split_idx_1 = int(n_sessions * 0.45)
    div_after_split_idx = split_idx_1 + 3
    same_day_split_div_idx = int(n_sessions * 0.65)
    bonus_idx = int(n_sessions * 0.38)

    for iid in range(1, 37):
        sector = SECTORS_6[(iid - 1) % 6]
        is_fin = sector == "Financial Services"
        isin = f"IN9999W2{iid:04d}"
        sym = f"SYN14_{iid:02d}"
        listed_d = sessions[0] - timedelta(days=400)
        delisted_d: date | None = None
        status = "ACTIVE"
        if iid in (31, 33):
            delisted_d = sessions[delist_idx_1]
            status = "DELISTED"
        elif iid in (32, 34):
            delisted_d = sessions[delist_idx_2]
            status = "DELISTED"

        instruments[iid] = InstrumentMeta(
            instrument_id=iid,
            isin=isin,
            symbol=sym,
            exchange="NSE",
            company_name=f"Synthetic Stage14 {sym}",
            sector=sector,
            industry=sector,
            listed_date=listed_d,
            delisted_date=delisted_d,
            listing_status=status,
            is_synthetic=True,
        )

        # Dynamic index membership transitions (half-open)
        if iid <= 28:
            index_constituents.append(
                IndexMembershipInterval(
                    index_name="SYNTH_NIFTY_36",
                    instrument_id=iid,
                    effective_from=sessions[0],
                    effective_to=None,
                    weight=Decimal("3.0000"),
                    is_synthetic=True,
                )
            )
        elif iid in (29, 30):
            # Rotates out during middle of sample, then re-enters
            index_constituents.append(
                IndexMembershipInterval(
                    index_name="SYNTH_NIFTY_36",
                    instrument_id=iid,
                    effective_from=sessions[0],
                    effective_to=sessions[mid_idx],
                    weight=Decimal("2.0000"),
                    is_synthetic=True,
                )
            )
            index_constituents.append(
                IndexMembershipInterval(
                    index_name="SYNTH_NIFTY_36",
                    instrument_id=iid,
                    effective_from=sessions[mid_idx + 120],
                    effective_to=None,
                    weight=Decimal("2.0000"),
                    is_synthetic=True,
                )
            )
        else:
            index_constituents.append(
                IndexMembershipInterval(
                    index_name="SYNTH_NIFTY_36",
                    instrument_id=iid,
                    effective_from=sessions[0],
                    effective_to=delisted_d + timedelta(days=1) if delisted_d else None,
                    weight=Decimal("1.5000"),
                    is_synthetic=True,
                )
            )

    # Benchmark NIFTY 50 & INDIA_VIX spanning BULL, BEAR, SIDEWAYS, CRISIS episodes
    bm_bars: dict[date, IndexBar] = {}
    vix_bars: dict[date, IndexBar] = {}
    bm_px = 12_000.0
    bm_rets = np.zeros(n_sessions, dtype=np.float64)
    for t in range(n_sessions):
        if 350 <= t < 410:
            # Sharp CRISIS drawdown (> 20% drop) & recovery after 430
            r_bm = -0.0085 + float(rng.normal(0.0, 0.014))
            vix_lvl = 34.5 + float(rng.uniform(-2.0, 4.0))
        elif 410 <= t < 500:
            r_bm = 0.0045 + float(rng.normal(0.0, 0.011))
            vix_lvl = 24.0 + float(rng.uniform(-2.0, 2.0))
        elif 650 <= t < 760:
            r_bm = -0.0012 + float(rng.normal(0.0, 0.009))
            vix_lvl = 19.5 + float(rng.uniform(-1.5, 1.5))
        else:
            r_bm = 0.00045 + float(rng.normal(0.0, 0.0075))
            vix_lvl = 14.0 + float(rng.uniform(-1.5, 2.0))
        bm_rets[t] = r_bm
        bm_px = max(2000.0, bm_px * (1.0 + r_bm))
        o_bm = Decimal(str(round(bm_px * (1.0 - r_bm * 0.3), 4))).quantize(_PX_Q, rounding=ROUND_HALF_UP)
        c_bm = Decimal(str(round(bm_px, 4))).quantize(_PX_Q, rounding=ROUND_HALF_UP)
        hi_bm = max(o_bm, c_bm) + Decimal("25.0000")
        lo_bm = max(Decimal("100.0000"), min(o_bm, c_bm) - Decimal("25.0000"))
        d = sessions[t]
        bm_bars[d] = IndexBar(
            name="NIFTY 50",
            trading_date=d,
            open=o_bm,
            high=hi_bm,
            low=lo_bm,
            close=c_bm,
            volume=200_000_000,
            is_synthetic=True,
            source=SYNTH_WS2_SOURCE,
        )
        vix_dec = Decimal(str(round(vix_lvl, 4))).quantize(_PX_Q, rounding=ROUND_HALF_UP)
        # Close-only normalized VIX: open=high=low=close satisfying ck_market_indices_valid_ohlc
        vix_bars[d] = IndexBar(
            name="INDIA_VIX",
            trading_date=d,
            open=vix_dec,
            high=vix_dec,
            low=vix_dec,
            close=vix_dec,
            volume=None,
            is_synthetic=True,
            source=SYNTH_WS2_SOURCE,
        )

    # Generate OHLCV, Corporate Actions, MarketCaps & PIT Fundamentals per stock
    for iid in range(1, 37):
        base_px = 180.0 + (iid * 17.5)
        beta_i = 0.65 + 0.025 * ((iid - 1) % 20)
        quality_score = float(rng.uniform(0.5, 1.5)) if mode == "planted_alpha" else 1.0
        base_shares = int(5_000_000 + iid * 350_000)

        acts: list[CorporateActionEvent] = []
        # Instrument 1: 2:1 split -> dividend 3 sessions later
        if iid == 1:
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="SPLIT",
                    ex_date=sessions[split_idx_1],
                    record_date=sessions[split_idx_1 + 1],
                    ratio_numerator=Decimal("2"),
                    ratio_denominator=Decimal("1"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="DIVIDEND",
                    ex_date=sessions[div_after_split_idx],
                    record_date=sessions[div_after_split_idx + 1],
                    cash_amount=Decimal("6.5000"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
        # Instrument 2: Same-day split + dividend
        elif iid == 2:
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="SPLIT",
                    ex_date=sessions[same_day_split_div_idx],
                    record_date=sessions[same_day_split_div_idx + 1],
                    ratio_numerator=Decimal("2"),
                    ratio_denominator=Decimal("1"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="DIVIDEND",
                    ex_date=sessions[same_day_split_div_idx],
                    record_date=sessions[same_day_split_div_idx + 1],
                    cash_amount=Decimal("8.0000"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
        # Instrument 3: 1:1 bonus + annual dividend (first-bar dividend edge on idx=10)
        elif iid == 3:
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="BONUS",
                    ex_date=sessions[bonus_idx],
                    record_date=sessions[bonus_idx + 1],
                    ratio_numerator=Decimal("2"),
                    ratio_denominator=Decimal("1"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="DIVIDEND",
                    ex_date=sessions[bonus_idx + 30],
                    record_date=sessions[bonus_idx + 31],
                    cash_amount=Decimal("4.0000"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
        # Regular dividends on even active stocks 4..20 (odd active 5..29 pay 0 dividends for 0.0 test!)
        elif 4 <= iid <= 20 and iid % 2 == 0:
            for d_off in (200, 450, 700, 920):
                if d_off < n_sessions:
                    acts.append(
                        CorporateActionEvent(
                            instrument_id=iid,
                            action_type="DIVIDEND",
                            ex_date=sessions[d_off],
                            record_date=sessions[d_off + 1] if d_off + 1 < n_sessions else None,
                            cash_amount=Decimal("3.2500"),
                            source=SYNTH_WS2_SOURCE,
                            is_synthetic=True,
                        )
                    )
        # Instrument 35: RIGHTS contamination + clean post-action DIVIDEND
        elif iid == 35:
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="RIGHTS",
                    ex_date=sessions[rights_idx],
                    notes="Synthetic 1:5 rights issue",
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
            # First-bar dividend right after RIGHTS ex_date (edge test!)
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="DIVIDEND",
                    ex_date=sessions[rights_idx + 1],
                    record_date=sessions[rights_idx + 2],
                    cash_amount=Decimal("2.0000"),
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )
        # Instrument 36: MERGER contamination
        elif iid == 36:
            acts.append(
                CorporateActionEvent(
                    instrument_id=iid,
                    action_type="MERGER",
                    ex_date=sessions[merger_idx],
                    notes="Synthetic merger conversion event",
                    source=SYNTH_WS2_SOURCE,
                    is_synthetic=True,
                )
            )

        actions_by_instrument[iid] = sorted(acts, key=lambda a: a.ex_date)
        split_ex_map: dict[date, Decimal] = {}
        for act in acts:
            if act.action_type in ("SPLIT", "BONUS") and act.ratio_numerator and act.ratio_denominator:
                split_ex_map[act.ex_date] = act.ratio_numerator / act.ratio_denominator

        bars: dict[date, PriceBar] = {}
        liq_recs: dict[date, BarLiquidityRecord] = {}
        mcap_recs: list[MarketCapRecord] = []

        # Determine end session & suspension window for delisting/illiquid testing
        max_bar_idx = n_sessions - 1
        unresolved_halt_start: int | None = None
        if iid == 31:
            max_bar_idx = delist_idx_1
        elif iid == 32:
            max_bar_idx = delist_idx_2
        elif iid == 33:
            max_bar_idx = delist_idx_1
            unresolved_halt_start = delist_idx_1 - 5
        elif iid == 34:
            max_bar_idx = delist_idx_2
            unresolved_halt_start = delist_idx_2 - 5

        cur_px = base_px
        cur_shares = base_shares
        planted_momentum_state = (0.0005 if iid % 2 == 0 else -0.0002) if mode == "planted_alpha" else 0.0

        for t in range(max_bar_idx + 1):
            d = sessions[t]
            if d in split_ex_map:
                ratio_f = float(split_ex_map[d])
                cur_px = cur_px / ratio_f
                cur_shares = int(round(cur_shares * ratio_f))

            if mode == "planted_alpha":
                alpha_drift = 0.00025 * (quality_score - 1.0) + planted_momentum_state * (1 if t % 200 < 100 else -0.5)
            else:
                alpha_drift = 0.0
            r_idio = float(rng.normal(alpha_drift, 0.0125))
            r_tot = beta_i * bm_rets[t] + r_idio
            open_raw = max(5.0, cur_px * (1.0 + 0.25 * r_tot))
            close_raw = max(5.0, cur_px * (1.0 + r_tot))
            cur_px = close_raw

            is_susp = False
            vol = int(45_000 + iid * 1_800 + int(rng.integers(0, 15_000)))
            if unresolved_halt_start is not None and t >= unresolved_halt_start:
                is_susp = True
                vol = 0
                open_raw = close_raw
            # Brief 2-day suspension rollover test case on active instrument 12 at t=800..801
            if iid == 12 and t in (800, 801):
                is_susp = True
                vol = 0
                open_raw = close_raw

            o_dec = Decimal(str(round(open_raw, 4))).quantize(_PX_Q, rounding=ROUND_HALF_UP)
            c_dec = Decimal(str(round(close_raw, 4))).quantize(_PX_Q, rounding=ROUND_HALF_UP)
            h_dec = max(o_dec, c_dec) + Decimal("1.5000")
            l_dec = max(Decimal("0.0500"), min(o_dec, c_dec) - Decimal("1.5000"))

            bars[d] = PriceBar(
                instrument_id=iid,
                trading_date=d,
                open=o_dec,
                high=h_dec,
                low=l_dec,
                close=c_dec,
                volume=vol,
                upper_circuit=(c_dec * Decimal("1.20")).quantize(_PX_Q, rounding=ROUND_HALF_UP),
                lower_circuit=(c_dec * Decimal("0.80")).quantize(_PX_Q, rounding=ROUND_HALF_UP),
                is_suspended=is_susp,
                is_synthetic=True,
                source=SYNTH_WS2_SOURCE,
            )
            turn_dec = (c_dec * Decimal(vol)).quantize(_PAISE_Q, rounding=ROUND_HALF_UP)
            liq_recs[d] = BarLiquidityRecord(
                turnover_inr=turn_dec,
                deliverable_pct=Decimal("58.50") if vol > 0 else Decimal("0.00"),
            )
            mcap_dec = (c_dec * Decimal(cur_shares)).quantize(_PAISE_Q, rounding=ROUND_HALF_UP)
            mcap_recs.append(
                MarketCapRecord(
                    instrument_id=iid,
                    trading_date=d,
                    shares_outstanding=cur_shares,
                    market_cap_inr=mcap_dec,
                    is_synthetic=True,
                    source=SYNTH_WS2_SOURCE,
                )
            )

        bars_by_instrument[iid] = bars
        liq_by_instrument[iid] = liq_recs
        market_caps_by_instrument[iid] = mcap_recs

        # Build 4 annual + 16 quarterly Indian FY filings (FY2019..FY2022)
        funds: list[FundamentalRecord] = []
        sector = instruments[iid].sector or ""
        is_fin = sector == "Financial Services"
        # Base INR scale ~ INR 200-800 Cr proportional to market cap
        scale_inr = float(base_shares) * base_px
        use_standalone_only = iid in (11, 21)  # verify standalone-only vs consolidated isolation

        for fy in (2019, 2020, 2021, 2022):
            # Instrument 14 tests loss-maker negative NetProfit / FCF preserved at bottom rank
            profit_sign = -1.0 if iid == 14 else 1.0
            # Instrument 15 tests negative book equity denominator handling in qual_roe_ttm
            neg_te_year = iid == 15 and fy == 2021
            q_scale = scale_inr * (1.0 + 0.06 * (fy - 2019)) * quality_score
            fy_rev = round(q_scale * 0.85, 2)
            fy_gp = None if is_fin else round(fy_rev * 0.42, 2)
            fy_ebit = round(fy_rev * 0.19, 2)
            fy_np = round(profit_sign * fy_rev * 0.11, 2)
            fy_ocf = round(fy_rev * (0.14 if iid != 14 else -0.02), 2)
            fy_fcf = None if is_fin else (0.0 if iid == 9 else round(fy_ocf * 0.65, 2))
            fy_ta = round(scale_inr * (1.20 + 0.05 * (fy - 2019)), 2)
            fy_te = round(-0.10 * fy_ta if neg_te_year else 0.52 * fy_ta, 2)
            fy_tl = round(fy_ta - fy_te, 2)
            fy_cl = round(0.18 * fy_ta, 2)
            fy_ca = round(0.35 * fy_ta, 2)
            fy_ltd = round(0.16 * fy_ta, 2)

            q_pe_dates = (
                date(fy - 1, 6, 30),
                date(fy - 1, 9, 30),
                date(fy - 1, 12, 31),
                date(fy, 3, 31),
            )
            for fq_idx, pe_d in enumerate(q_pe_dates, start=1):
                # Alternate before and after 15:30 IST cutoff
                pub_hour = 16 if (iid + fq_idx) % 2 == 0 else 11
                pub_dt = datetime(pe_d.year, pe_d.month, pe_d.day, pub_hour, 15, tzinfo=_IST) + timedelta(days=32)
                if pe_d > sessions[-1]:
                    continue
                is_bs_q = fq_idx in (2, 4)
                w = (0.23, 0.25, 0.26, 0.26)[fq_idx - 1]
                # Emit quarterly row on selected single consolidation track
                # Leave Q4 missing for iid == 7 in FY2021 to exercise Q4 synthesis Q4 = FY - (Q1+Q2+Q3)
                if not (iid == 7 and fy == 2021 and fq_idx == 4):
                    funds.append(
                        FundamentalRecord(
                            instrument_id=iid,
                            fiscal_year=fy,
                            fiscal_quarter=fq_idx,
                            filing_revision=1,
                            is_consolidated=not use_standalone_only,
                            is_restated=False,
                            is_synthetic=True,
                            period_end_date=pe_d,
                            published_at=pub_dt.astimezone(UTC),
                            metrics={
                                "monetary_unit": "INR",
                                "revenue": round(fy_rev * w, 2),
                                "gross_profit": round(fy_gp * w, 2) if fy_gp is not None else None,
                                "operating_profit": round(fy_ebit * w, 2),
                                "ebit": round(fy_ebit * w, 2),
                                "net_profit": round(fy_np * w, 2),
                                "eps": round((fy_np * w) / max(1, cur_shares), 4),
                                "total_assets": fy_ta if is_bs_q else None,
                                "total_equity": None if (iid == 8 or not is_bs_q) else fy_te,
                                "total_liabilities": fy_tl if is_bs_q else None,
                                "current_assets": fy_ca if is_bs_q else None,
                                "current_liabilities": fy_cl if is_bs_q else None,
                                "long_term_debt": fy_ltd if is_bs_q else None,
                                # Semi-annual Q2 CF reported (1H of FY CF)
                                "operating_cash_flow": round(fy_ocf * 0.48, 2) if fq_idx == 2 else None,
                                "free_cash_flow": (0.0 if iid == 9 else round(fy_fcf * 0.48, 2))
                                if (fq_idx == 2 and fy_fcf is not None)
                                else None,
                                "shares_outstanding": float(cur_shares) if is_bs_q else None,
                                "source": SYNTH_WS2_SOURCE,
                            },
                        )
                    )
                # Deliberately add a *divergent* standalone filing on iid == 6 to verify zero cross-track stitching
                if iid == 6:
                    funds.append(
                        FundamentalRecord(
                            instrument_id=iid,
                            fiscal_year=fy,
                            fiscal_quarter=fq_idx,
                            filing_revision=1,
                            is_consolidated=False,
                            is_restated=False,
                            is_synthetic=True,
                            period_end_date=pe_d,
                            published_at=pub_dt.astimezone(UTC),
                            metrics={
                                "monetary_unit": "INR",
                                "revenue": round(fy_rev * w * 0.5, 2),
                                "net_profit": round(fy_np * w * 0.5, 2),
                                "total_assets": round(fy_ta * 0.5, 2) if is_bs_q else None,
                                "total_liabilities": round(fy_tl * 0.5, 2) if is_bs_q else None,
                                "source": SYNTH_WS2_SOURCE,
                            },
                        )
                    )

            # Annual FY filing (published 50 days post Mar-31 at 16:00 IST)
            fy_pe = date(fy, 3, 31)
            fy_pub = datetime(fy, 5, 20, 16, 0, tzinfo=_IST).astimezone(UTC)
            funds.append(
                FundamentalRecord(
                    instrument_id=iid,
                    fiscal_year=fy,
                    fiscal_quarter=None,
                    filing_revision=1,
                    is_consolidated=not use_standalone_only,
                    is_restated=False,
                    is_synthetic=True,
                    period_end_date=fy_pe,
                    published_at=fy_pub,
                    metrics={
                        "monetary_unit": "INR",
                        "revenue": fy_rev,
                        "gross_profit": fy_gp,
                        "operating_profit": fy_ebit,
                        "ebit": fy_ebit,
                        "net_profit": fy_np,
                        "eps": round(fy_np / max(1, cur_shares), 4),
                        "total_assets": fy_ta,
                        "total_equity": None if iid == 8 else fy_te,
                        "total_liabilities": fy_tl,
                        "current_assets": fy_ca,
                        "current_liabilities": fy_cl,
                        "long_term_debt": fy_ltd,
                        "current_ratio": round(fy_ca / max(1.0, fy_cl), 4),
                        "operating_cash_flow": fy_ocf,
                        "free_cash_flow": fy_fcf,
                        "shares_outstanding": float(cur_shares),
                        "source": SYNTH_WS2_SOURCE,
                    },
                )
            )
            # Add restatement revision=2 on iid == 10 FY2021 published later (PIT visibility test!)
            if iid == 10 and fy == 2021:
                funds.append(
                    FundamentalRecord(
                        instrument_id=iid,
                        fiscal_year=2021,
                        fiscal_quarter=None,
                        filing_revision=2,
                        is_consolidated=True,
                        is_restated=True,
                        is_synthetic=True,
                        period_end_date=fy_pe,
                        published_at=datetime(2021, 11, 15, 16, 15, tzinfo=_IST).astimezone(UTC),
                        metrics={
                            "monetary_unit": "INR",
                            "revenue": round(fy_rev * 0.92, 2),
                            "gross_profit": round(fy_gp * 0.92, 2) if fy_gp is not None else None,
                            "operating_profit": round(fy_ebit * 0.90, 2),
                            "ebit": round(fy_ebit * 0.90, 2),
                            "net_profit": round(fy_np * 0.85, 2),
                            "total_assets": fy_ta,
                            "total_equity": fy_te,
                            "total_liabilities": fy_tl,
                            "current_assets": fy_ca,
                            "current_liabilities": fy_cl,
                            "long_term_debt": fy_ltd,
                            "operating_cash_flow": round(fy_ocf * 0.88, 2),
                            "free_cash_flow": round(fy_fcf * 0.88, 2) if fy_fcf is not None else None,
                            "shares_outstanding": float(cur_shares),
                            "source": SYNTH_WS2_SOURCE,
                        },
                    )
                )

        fundamentals_by_instrument[iid] = funds

    dataset = HistoricalDataset(
        instruments=instruments,
        bars_by_instrument=bars_by_instrument,
        corporate_actions_by_instrument=actions_by_instrument,
        index_constituents=index_constituents,
        benchmark_bars=bm_bars,
        fundamentals_by_instrument=fundamentals_by_instrument,
        market_caps_by_instrument=market_caps_by_instrument,
        batch_provenance=[
            BatchProvenance(
                batch_id="00000000-0000-4000-8000-000000000014",
                dataset_type="synthetic_level1_bundle",
                source=SYNTH_WS2_SOURCE,
                provenance_tier="synthetic",
                is_official_feed=False,
                is_synthetic=True,
                checksum_sha256="a" * 64,
            )
        ],
        provenance_tier="synthetic",
        dataset_source=SYNTH_WS2_SOURCE,
        is_official_feed=False,
        is_synthetic=True,
    )
    bundle = ResearchDatasetBundle(
        dataset=dataset,
        bar_liquidity_by_instrument=liq_by_instrument,
        vix_bars=vix_bars,
        benchmark_return_type=benchmark_return_type,
    )
    return bundle, sessions

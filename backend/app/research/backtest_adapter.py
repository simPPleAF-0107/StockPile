"""
StockPile — Phase 1 Stage 1.4 Level 3 BacktestEngine Adapter (Workstream 3)

Bridges causal `PITPanel` factor signals into the canonical Stage 1.3 `BacktestEngine` via
`FactorQuintileStrategy` without mutating Stage 1.3 execution semantics:
- Dual execution:
  * `L3a` (`INR 10,00,000` unconstrained research feasibility, `enforce_risk_gates=False`) vs
    an Equal-Weight universe baseline to isolate selection alpha from equal-weight drift.
  * `L3b` (`INR 5,000` paper-trading retail feasibility, `enforce_risk_gates=True`, whole-share
    affordability & DP-charge sensitivity stress).
- Explicit non-annualized periodic Deflated Sharpe Ratio across `{1, M_family, M_global}`.
- Explicit `COST_ASSUMPTION_NOTICE` (`is_verified_exchange_tariff=False`) and `PRI_VS_TRI_NOTE`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Literal

import numpy as np

from backend.app.backtesting.costs import CostSchedule
from backend.app.backtesting.data_loader import find_unsupported_actions_in_window
from backend.app.backtesting.engine import BacktestEngine
from backend.app.backtesting.strategies import FactorQuintileStrategy
from backend.app.backtesting.types import (
    BacktestConfig,
    BacktestRunResult,
    CostConfig,
    HistoricalDataset,
    RunStatus,
    SlippageConfig,
    UniverseSpec,
)

from .panel import PITPanel
from .stats import (
    COST_ASSUMPTION_NOTICE,
    PRI_VS_TRI_NOTE,
    DeflatedSharpeResult,
    compute_dsr_across_trial_scales,
)


@dataclass(frozen=True)
class Level3BacktestComparison:
    """Consolidated L3a (research) + L3b (retail INR 5,000) BacktestEngine validation output."""

    factor_code: str
    start_date: date
    end_date: date
    rebalance_every_sessions: int
    target_quintile: int
    epistemic_cap: Literal["L1_TECHNICAL", "UNRESTRICTED"]
    is_synthetic: bool
    excluded_unsupported_ca_instruments: tuple[int, ...]
    l3a_result: BacktestRunResult
    l3a_equal_weight_result: BacktestRunResult
    l3b_baseline_result: BacktestRunResult
    l3b_dp_stress_result: BacktestRunResult
    l3a_daily_dsr: dict[str, DeflatedSharpeResult]
    l3a_excess_daily_dsr: dict[str, DeflatedSharpeResult]
    l3a_net_cagr: float | None
    l3a_ew_net_cagr: float | None
    l3a_excess_cagr_over_ew: float | None
    l3a_total_charges_inr: Decimal
    l3a_total_slippage_inr: Decimal
    l3b_physical_executability_pct: float | None
    l3b_dp_drag_pct: float | None
    max_aum_capacity_1pct_adv_inr: float | None
    cost_schedule_version: str
    is_verified_exchange_tariff: bool
    notices: tuple[str, ...]


def _extract_daily_returns(res: BacktestRunResult) -> list[float]:
    if len(res.equity_curve) < 2:
        return []
    out: list[float] = []
    for idx in range(1, len(res.equity_curve)):
        prev = float(res.equity_curve[idx - 1].portfolio_value)
        cur = float(res.equity_curve[idx].portfolio_value)
        if prev > 0.0 and math.isfinite(prev) and math.isfinite(cur):
            out.append((cur / prev) - 1.0)
    return out


def _estimate_1pct_adv_capacity_inr(
    dataset: HistoricalDataset,
    panel: PITPanel,
    *,
    factor_code: str,
    target_quintile: int,
    eval_dates: list[date],
    rebalance_step: int,
    include_synthetic: bool,
) -> float | None:
    rebal_dates = eval_dates[::rebalance_step]
    slot_capacities: list[float] = []
    all_sessions = list(panel.sessions)
    sess_idx = {d: i for i, d in enumerate(all_sessions)}

    for d_r in rebal_dates:
        proc = panel.processed_factors[factor_code].get(d_r)
        if proc is None or not proc.quintile_buckets:
            continue
        targets = [iid for iid, q in proc.quintile_buckets.items() if q == target_quintile]
        if not targets:
            continue
        idx_r = sess_idx.get(d_r)
        if idx_r is None:
            continue
        win_start = all_sessions[max(0, idx_r - 19)]
        basket_adv_rs: list[float] = []
        for iid in targets:
            bars = dataset.bars_by_instrument.get(iid, {})
            turnovers = [
                float(b.close) * float(b.volume)
                for d_b, b in bars.items()
                if win_start <= d_b <= d_r
                and (include_synthetic or not b.is_synthetic)
                and not b.is_suspended
                and b.volume > 0
            ]
            if turnovers:
                basket_adv_rs.append(float(np.mean(turnovers)))
        if basket_adv_rs:
            # At 1% single-day ADTV participation per leg across equal-weight basket slots
            slot_capacities.append(float(np.median(basket_adv_rs)) * 0.01 * float(len(basket_adv_rs)))
    return float(np.median(slot_capacities)) if slot_capacities else None


def run_level3_factor_backtest(
    dataset: HistoricalDataset,
    panel: PITPanel,
    *,
    factor_code: str,
    rebalance_every_sessions: int = 20,
    target_quintile: int = 5,
    research_capital_inr: Decimal = Decimal("1000000.00"),
    retail_capital_inr: Decimal = Decimal("5000.00"),
    l3b_dp_charge_per_sell_inr: Decimal = Decimal("15.93"),
    cost_config: CostConfig | None = None,
    slippage_config: SlippageConfig | None = None,
    m_family: int = 5,
    m_global: int = 5,
    benchmark_name: str | None = "NIFTY_50_SYNTH",
    exclude_unsupported_ca_instruments: bool = True,
) -> Level3BacktestComparison:
    """Run causal L3a (research) + EqualWeight + L3b (INR 5,000 retail + DP stress) via BacktestEngine."""
    if factor_code not in panel.processed_factors:
        raise KeyError(f"factor_code={factor_code!r} not found in PITPanel")
    eval_dates = list(panel.evaluation_dates)
    if len(eval_dates) < 2:
        raise ValueError("PITPanel must have >= 2 evaluation_dates for Level 3 backtesting")

    start_d = eval_dates[0]
    end_d = eval_dates[-1]

    # Build causal per-date score and quintile maps directly from processed panel
    signals_by_date: dict[date, dict[int, float]] = {}
    quintiles_by_date: dict[date, dict[int, int]] = {}
    for d_t in eval_dates:
        proc = panel.processed_factors[factor_code][d_t]
        active_ranks = proc.neutralized_ranks if proc.neutralized_ranks else proc.uniform_ranks
        if not proc.zero_variance and active_ranks:
            signals_by_date[d_t] = dict(active_ranks)
            quintiles_by_date[d_t] = dict(proc.quintile_buckets)

    # Identify tradable universe consistent with BacktestEngine RIGHTS/MERGER fail-closed rules
    all_iids = sorted(panel.master_instrument_ids)
    excluded_ca: list[int] = []
    if exclude_unsupported_ca_instruments:
        probe_univ = UniverseSpec(
            mode="explicit_instruments",
            instrument_ids=tuple(all_iids),
            include_synthetic=panel.config.universe.include_synthetic,
        )
        findings = find_unsupported_actions_in_window(
            dataset,
            universe=probe_univ,
            window_start=start_d,
            end_date=end_d,
        )
        bad_ids = {int(f["instrument_id"]) for f in findings}
        excluded_ca = sorted(bad_ids)
        tradable_ids = tuple(iid for iid in all_iids if iid not in bad_ids)
    else:
        tradable_ids = tuple(all_iids)

    if panel.config.universe.mode == "index_constituents":
        tradable_univ = panel.config.universe
    else:
        tradable_univ = UniverseSpec(
            mode="explicit_instruments",
            instrument_ids=tradable_ids,
            include_synthetic=panel.config.universe.include_synthetic,
        )
    if exclude_unsupported_ca_instruments:
        tradable_set = set(tradable_ids)
        exec_dataset = replace(
            dataset,
            instruments={k: v for k, v in dataset.instruments.items() if k in tradable_set},
            index_constituents=[
                ic for ic in dataset.index_constituents if ic.instrument_id in tradable_set
            ],
            bars_by_instrument={k: v for k, v in dataset.bars_by_instrument.items() if k in tradable_set},
            corporate_actions_by_instrument={
                k: v for k, v in dataset.corporate_actions_by_instrument.items() if k in tradable_set
            },
            fundamentals_by_instrument={
                k: v for k, v in dataset.fundamentals_by_instrument.items() if k in tradable_set
            },
            market_caps_by_instrument={
                k: v for k, v in dataset.market_caps_by_instrument.items() if k in tradable_set
            },
        )
    else:
        exec_dataset = dataset

    eff_bm = benchmark_name if exec_dataset.benchmark_bars else None
    cfg_cost = cost_config or CostConfig(preset="india_delivery_configurable_v1")
    cfg_slip = slippage_config or SlippageConfig(
        model="volume_impact",
        base_bps=Decimal("5.0"),
        impact_coeff_bps=Decimal("20.0"),
    )
    sched = CostSchedule.from_config(cfg_cost)

    engine = BacktestEngine()

    # 1) L3a Research Q5 run (INR 10,00,000 unconstrained risk gates, preserving ADV/participation & impact slippage)
    cfg_l3a = BacktestConfig(
        strategy_name="factor_quintile",
        start_date=start_d,
        end_date=end_d,
        initial_capital=research_capital_inr,
        universe=tradable_univ,
        benchmark_name=eff_bm,
        cost_config=cfg_cost,
        slippage_config=cfg_slip,
        enforce_risk_gates=False,
        min_adv_shares=10_000,
        max_participation_rate=Decimal("0.05"),
        settlement_lag_days=1,
    )
    strat_l3a = FactorQuintileStrategy(
        {
            "mode": "quintile",
            "signals_by_date": signals_by_date,
            "quintiles_by_date": quintiles_by_date,
            "target_quintile": target_quintile,
            "rebalance_every_sessions": rebalance_every_sessions,
            "stop_loss_pct": None,
            "cash_buffer_pct": 0.02,
        }
    )
    res_l3a = engine.run(exec_dataset, cfg_l3a, strategy=strat_l3a)

    # 2) L3a Equal-Weight Baseline (same capital, friction, rebalance schedule)
    strat_ew = FactorQuintileStrategy(
        {
            "mode": "equal_weight_all",
            "signals_by_date": signals_by_date,
            "rebalance_every_sessions": rebalance_every_sessions,
            "stop_loss_pct": None,
            "cash_buffer_pct": 0.02,
        }
    )
    res_ew = engine.run(exec_dataset, cfg_l3a, strategy=strat_ew)

    # 3) L3b Retail Paper Feasibility (INR 5,000 + RiskEngine active, DP=0 baseline)
    cfg_l3b_base = replace(
        cfg_l3a,
        initial_capital=retail_capital_inr,
        enforce_risk_gates=True,
    )
    strat_l3b_base = FactorQuintileStrategy(
        {
            "mode": "quintile",
            "signals_by_date": signals_by_date,
            "quintiles_by_date": quintiles_by_date,
            "target_quintile": target_quintile,
            "rebalance_every_sessions": rebalance_every_sessions,
            "stop_loss_pct": 0.025,
            "cash_buffer_pct": 0.02,
        }
    )
    res_l3b_base = engine.run(exec_dataset, cfg_l3b_base, strategy=strat_l3b_base)

    # 4) L3b Retail Paper DP Charge Stress (CDSL/NSDL per-sell debit + 18% GST)
    cfg_dp_cost = replace(
        cfg_cost,
        dp_charge_per_sell_inr=l3b_dp_charge_per_sell_inr,
        dp_charge_subject_to_gst=True,
    )
    cfg_l3b_dp = replace(cfg_l3b_base, cost_config=cfg_dp_cost)
    strat_l3b_dp = FactorQuintileStrategy(
        {
            "mode": "quintile",
            "signals_by_date": signals_by_date,
            "quintiles_by_date": quintiles_by_date,
            "target_quintile": target_quintile,
            "rebalance_every_sessions": rebalance_every_sessions,
            "stop_loss_pct": 0.025,
            "cash_buffer_pct": 0.02,
        }
    )
    res_l3b_dp = engine.run(exec_dataset, cfg_l3b_dp, strategy=strat_l3b_dp)

    # DSR on non-annualized daily L3a portfolio & active excess returns
    r_l3a = _extract_daily_returns(res_l3a)
    r_ew = _extract_daily_returns(res_ew)
    r_excess = [a - b for a, b in zip(r_l3a, r_ew)] if len(r_l3a) == len(r_ew) else []
    dsr_l3a = compute_dsr_across_trial_scales(
        r_l3a,
        m_family=m_family,
        m_global=m_global,
        risk_free_rate_annual=cfg_l3a.risk_free_rate,
        periods_per_year=252.0,
    )
    dsr_ex = compute_dsr_across_trial_scales(
        r_excess,
        m_family=m_family,
        m_global=m_global,
        risk_free_rate_annual=0.0,
        periods_per_year=252.0,
    )

    cagr_l3a = res_l3a.metrics.get("cagr") if res_l3a.status == RunStatus.COMPLETED else None
    cagr_ew = res_ew.metrics.get("cagr") if res_ew.status == RunStatus.COMPLETED else None
    ex_cagr = (
        round(float(cagr_l3a) - float(cagr_ew), 4)
        if cagr_l3a is not None and cagr_ew is not None
        else None
    )

    filled_buys_l3b = sum(
        1 for ev in res_l3b_base.order_events if ev.side == "BUY" and ev.status == "FILLED"
    )
    req_slots = strat_l3b_base.requested_buy_slots_count
    exec_pct = (
        round(min(100.0, (float(filled_buys_l3b) / float(req_slots)) * 100.0), 2)
        if req_slots > 0
        else None
    )

    r_base = res_l3b_base.metrics.get("total_return")
    r_dp = res_l3b_dp.metrics.get("total_return")
    dp_drag = (
        round((float(r_base) - float(r_dp)) * 100.0, 4)
        if r_base is not None and r_dp is not None and math.isfinite(float(r_base)) and math.isfinite(float(r_dp))
        else None
    )

    cap_inr = _estimate_1pct_adv_capacity_inr(
        dataset,
        panel,
        factor_code=factor_code,
        target_quintile=target_quintile,
        eval_dates=eval_dates,
        rebalance_step=rebalance_every_sessions,
        include_synthetic=panel.config.universe.include_synthetic,
    )

    any_synth = bool(dataset.is_synthetic or panel.is_synthetic)
    notices = [COST_ASSUMPTION_NOTICE, PRI_VS_TRI_NOTE]
    if any_synth:
        notices.append(
            "L1_TECHNICAL_ONLY: Executed on synthetic prices/fundamentals; demonstrates software & accounting validity only."
        )
    if excluded_ca:
        notices.append(
            f"EXCLUDED_UNSUPPORTED_CA_INSTRUMENTS:{len(excluded_ca)} (RIGHTS/MERGER in backtest window)"
        )

    charges_dec = (
        Decimal(str(res_l3a.metrics.get("total_charges", 0.0)))
        if res_l3a.metrics
        else Decimal("0")
    )
    slip_dec = (
        Decimal(str(res_l3a.metrics.get("total_slippage", 0.0)))
        if res_l3a.metrics
        else Decimal("0")
    )

    return Level3BacktestComparison(
        factor_code=factor_code,
        start_date=start_d,
        end_date=end_d,
        rebalance_every_sessions=rebalance_every_sessions,
        target_quintile=target_quintile,
        epistemic_cap="L1_TECHNICAL" if any_synth else "UNRESTRICTED",
        is_synthetic=any_synth,
        excluded_unsupported_ca_instruments=tuple(excluded_ca),
        l3a_result=res_l3a,
        l3a_equal_weight_result=res_ew,
        l3b_baseline_result=res_l3b_base,
        l3b_dp_stress_result=res_l3b_dp,
        l3a_daily_dsr=dsr_l3a,
        l3a_excess_daily_dsr=dsr_ex,
        l3a_net_cagr=cagr_l3a,
        l3a_ew_net_cagr=cagr_ew,
        l3a_excess_cagr_over_ew=ex_cagr,
        l3a_total_charges_inr=charges_dec,
        l3a_total_slippage_inr=slip_dec,
        l3b_physical_executability_pct=exec_pct,
        l3b_dp_drag_pct=dp_drag,
        max_aum_capacity_1pct_adv_inr=cap_inr,
        cost_schedule_version=sched.version,
        is_verified_exchange_tariff=sched.is_verified_exchange_tariff,
        notices=tuple(notices),
    )

"""
StockPile — Phase 1 Stage 1.4 Workstream 3 Comprehensive Statistical & Level 3 Suite

Tests (strictly L1_TECHNICAL on synthetic data; zero DB mutations):
1. Guaranteed-PSD `1/T` Bartlett HAC vs finite-sample `1/(T-j)` negative-variance counterexample,
   approved bandwidth `q`, ordered-grid missing-IC gap handling (`>10%` -> UNDERPOWERED),
   `VIF`, `T_eff`, `t_{df=max(2, T_eff-1)}`, zero-variance guard.
2. Non-overlapping `h`-step IC (`T_indep >= 12`, `T/q >= 5`), phase stability, residual lag-1
   autocorrelation diagnostic, `ICIR * sqrt(252/h)`, conservative `p_cons = max(p_nonov, p_hac_2h)`.
3. Multi-seed Monte Carlo Type-I size calibration across i.i.d., MA(h-1), AR(1)+MA(h-1), and
   <=10% random missing gaps.
4. Daily Rank IC decay curve, baseline vs `-100%` stress segregation, Jegadeesh-Titman
   `K`-tranche overlapping portfolios (`1/K` turnover dampening, costs, breakeven bps, disclosures).
5. Tier A Holm-Bonferroni (`M=5`), Tier B/global Benjamini-Yekutieli preserving all trials
   (including failed/underpowered runs), and exact periodic Bailey-Lopez de Prado DSR.
6. Continuous-series lagged regime-dummy OLS + PSD matrix Fejér HAC (`T_indep,r < 3`
   suppression), future-truncation regime invariance, Track A/Track B purged/embargoed
   splits & one-shot sealed holdout lock.
7. Causal `_CausalBacktestAdjustmentCache` bit-identity + speedup vs fresh `adjust_ohlcv_as_of`,
   `FactorQuintileStrategy` T+1 two-step rebalance without `INSUFFICIENT_CASH`, dual `L3a` vs
   `EqualWeight` vs `L3b` (`INR 5,000`, `enforce_risk_gates=True`, whole-share executability & DP stress).
"""
from __future__ import annotations

import math
import time
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from scipy.stats import false_discovery_control

from backend.app.backtesting import (
    UniverseSpec,
)
from backend.app.backtesting.data_loader import _CausalBacktestAdjustmentCache
from backend.app.backtesting.types import RunStatus
from backend.app.data.normalization.adjuster import adjust_ohlcv_as_of
from backend.app.research import (
    COST_ASSUMPTION_NOTICE,
    PRI_VS_TRI_NOTE,
    HoldoutLockRegistry,
    HoldoutSealedViolationError,
    PITPanelBuilder,
    PITPanelConfig,
    TrialCounterLedger,
    apply_benjamini_yekutieli,
    apply_holm_bonferroni,
    assert_fold_causality,
    compute_bartlett_bandwidth,
    compute_bartlett_hac_mean_test,
    compute_deflated_sharpe_ratio,
    compute_dsr_across_trial_scales,
    compute_ic_decay_curve,
    compute_non_overlapping_ic_analysis,
    evaluate_panel_factor_statistics,
    evaluate_regime_dummy_hac,
    expected_max_standard_normal_order_stat,
    generate_chronological_splits,
    label_causal_market_regimes,
    run_bartlett_hac_monte_carlo_calibration,
    run_level3_factor_backtest,
    simulate_jt_tranche_quintiles,
)
from tests.fixtures.stage14_synthetic_fixture import (
    build_stage14_level1_synthetic_bundle,
)


class TestBartlettHACAndPSD:
    def test_unbiased_one_over_t_minus_j_can_go_negative_while_one_over_t_remains_psd(self):
        # Classic Newey-West PSD counterexample: finite sample where 1/(T-j) scaling at q < T-1
        # violates positive semi-definiteness while 1/T Fejer-kernel Bartlett stays strictly >= 0.
        x = np.array(
            [-0.155, 0.725, 0.697, -1.503, -0.344, 0.431, 0.857, 1.344, -1.939, -0.113],
            dtype=np.float64,
        )
        u = x - np.mean(x)
        t_len = len(u)
        q = 4

        # Naive non-PSD 1/(T - j) Bartlett variance:
        omega_non_psd = float(np.dot(u, u) / t_len)
        for j in range(1, q + 1):
            w = 1.0 - float(j) / float(q + 1)
            gam_unbiased = float(np.dot(u[j:], u[:-j]) / float(t_len - j))
            omega_non_psd += 2.0 * w * gam_unbiased
        assert omega_non_psd < 0.0  # Proves 1/(T-j) violates positive semi-definiteness!

        # Guaranteed-PSD 1/T Bartlett estimator:
        omega_psd = float(np.dot(u, u) / t_len)
        for j in range(1, q + 1):
            w = 1.0 - float(j) / float(q + 1)
            gam_psd = float(np.dot(u[j:], u[:-j]) / float(t_len))
            omega_psd += 2.0 * w * gam_psd
        assert omega_psd >= 0.0

        # Also test direct API helper across oscillatory & gap grids
        vals = [10.0 if i % 2 == 0 else -10.0 for i in range(250)]
        res = compute_bartlett_hac_mean_test(vals, horizon_sessions=1)
        assert res.omega_hac is not None and res.omega_hac >= 0.0
        assert res.vif is not None and res.vif >= 1.0

    def test_bandwidth_formula_power_guards_and_gap_grid_handling(self):
        assert compute_bartlett_bandwidth(60, 1) == 3
        assert compute_bartlett_bandwidth(500, 20) == 40
        assert compute_bartlett_bandwidth(1008, 20) == 40
        assert compute_bartlett_bandwidth(30, 20) == 10  # floor(30/3) caps 2h

        rng = np.random.default_rng(7)
        base = rng.normal(0.05, 0.1, 300).tolist()

        # >10% missing gaps must NEVER linearly interpolate -> triggers UNDERPOWERED
        too_sparse: list[float | None] = [
            None if i % 8 == 0 else float(v) for i, v in enumerate(base)
        ]  # ~12.7% missing
        res_sparse = compute_bartlett_hac_mean_test(too_sparse, horizon_sessions=20)
        assert res_sparse.status == "UNDERPOWERED"
        assert res_sparse.p_value_hac is None
        assert any("MISSING_IC_EXCEEDS_LIMIT" in w for w in res_sparse.warnings)

        # <=10% missing preserves calendar grid cleanly
        mild_gaps: list[float | None] = [
            None if i in (10, 50, 100, 150, 200) else float(v) for i, v in enumerate(base)
        ]
        res_ok = compute_bartlett_hac_mean_test(mild_gaps, horizon_sessions=20)
        assert res_ok.status == "OK"
        assert res_ok.t_grid == 300
        assert res_ok.t_obs == 295
        assert res_ok.p_value_hac is not None and math.isfinite(res_ok.p_value_hac)
        assert res_ok.t_eff is not None and res_ok.df is not None and res_ok.df >= 2.0

        # T / q < 5 / T_indep < 12 guard for short overlapping horizon series
        short_h20 = rng.normal(0.02, 0.1, 120).tolist()
        res_short = compute_bartlett_hac_mean_test(short_h20, horizon_sessions=20)
        assert res_short.status == "UNDERPOWERED"
        assert res_short.p_value_hac is None

        # Zero variance -> safe ZERO_VARIANCE (no NaN/ZeroDivision)
        res_zv = compute_bartlett_hac_mean_test([0.04] * 300, horizon_sessions=20)
        assert res_zv.status == "ZERO_VARIANCE"
        assert res_zv.p_value_hac is None
        assert res_zv.t_stat_hac is None


class TestNonOverlappingICAndMonteCarloCalibration:
    def test_non_overlapping_ic_icir_phase_and_residual_autocorr(self):
        rng = np.random.default_rng(42)
        h = 20
        # Build genuine AR(1) on non-overlapping blocks to test lag-1 autocorr flag
        n_total = 600
        ar_block = np.zeros(n_total // h, dtype=np.float64)
        for k in range(1, len(ar_block)):
            ar_block[k] = 0.72 * ar_block[k - 1] + 0.05 * rng.standard_normal()
        vals = np.repeat(ar_block, h).tolist()

        nonov = compute_non_overlapping_ic_analysis(vals, horizon_sessions=h)
        assert nonov.status == "OK"
        assert nonov.n_nonov_obs == 30
        assert nonov.icir_periodic is not None and nonov.icir_annualized is not None
        assert nonov.icir_annualized == pytest.approx(
            nonov.icir_periodic * math.sqrt(252.0 / float(h)), rel=1e-12
        )
        assert nonov.residual_lag1_autocorr is not None and nonov.residual_lag1_autocorr > 0.35
        assert "NONOV_RESIDUAL_AUTOCORR" in nonov.warnings

        # Verify naive sqrt(252) daily overlapping inflation is blocked and smaller by sqrt(h) ratio
        naive_inflated = (float(np.mean(vals)) / float(np.std(vals, ddof=1))) * math.sqrt(252.0)
        assert abs(nonov.icir_annualized) < abs(naive_inflated)

    def test_multi_seed_monte_carlo_bartlett_type1_calibration(self):
        # Verify multi-seed empirical Type-I calibration across T=500 and T=1,008:
        # naive overlapping t-test explodes (>45-65%) while p_cons = max(p_nonov, p_hac_2h)
        # holds Type-I error near 5% despite MA(h-1) / AR(1)+MA(h-1) / missing gaps.
        for mc_seed in (2026, 2027):
            reports_500 = run_bartlett_hac_monte_carlo_calibration(
                t_sessions=500,
                horizon_sessions=20,
                n_replications=250,
                alpha=0.05,
                seed=mc_seed,
            )
            by_500 = {r.scenario: r for r in reports_500}
            assert by_500["iid"].hac_type1_rate <= 0.10
            assert by_500["ma_h_minus_1"].naive_type1_rate >= 0.45
            assert by_500["ma_h_minus_1"].hac_type1_rate <= 0.16
            assert by_500["ma_h_minus_1"].p_cons_type1_rate <= 0.095
            assert by_500["ma_with_8pct_gaps"].naive_type1_rate >= 0.45
            assert by_500["ma_with_8pct_gaps"].hac_type1_rate <= 0.16
            assert by_500["ma_with_8pct_gaps"].p_cons_type1_rate <= 0.095
            assert by_500["ar1_05_plus_ma"].naive_type1_rate >= 0.60
            assert by_500["ar1_05_plus_ma"].p_cons_type1_rate <= 0.16

        reports_1008 = run_bartlett_hac_monte_carlo_calibration(
            t_sessions=1008,
            horizon_sessions=20,
            n_replications=200,
            alpha=0.05,
            seed=2026,
        )
        by_1008 = {r.scenario: r for r in reports_1008}
        assert by_1008["iid"].hac_type1_rate <= 0.08
        assert by_1008["ma_h_minus_1"].p_cons_type1_rate <= 0.085
        assert by_1008["ar1_05_plus_ma"].p_cons_type1_rate <= 0.08

    def test_decay_curve_p_cons_and_delisting_stress_segregation(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(
            mode="planted_alpha", seed=1402, n_sessions=1008
        )
        cfg = PITPanelConfig(
            start_date=sessions[320],
            end_date=sessions[880],
            factor_codes=("mom_12_1", "val_ep_ttm"),
            horizons=(5, 20, 40, 60),
            universe=UniverseSpec(
                mode="index_constituents",
                index_name="SYNTH_NIFTY_36",
                include_synthetic=True,
            ),
        )
        panel = PITPanelBuilder().build(bundle, cfg)
        ev_base = evaluate_panel_factor_statistics(
            panel, factor_code="mom_12_1", horizon_sessions=20, scenario="baseline_observed"
        )
        ev_stress = evaluate_panel_factor_statistics(
            panel, factor_code="mom_12_1", horizon_sessions=20, scenario="stress_minus_100"
        )
        assert ev_base.status == "OK"
        assert ev_base.p_cons == max(
            ev_base.non_overlapping.p_value_nonov,  # type: ignore[arg-type]
            ev_base.hac_2h_floor_result.p_value_hac,  # type: ignore[arg-type]
        )
        assert ev_base.delisting_disclosure is not None
        assert ev_base.delisting_disclosure.unresolved_delistings_count > 0
        assert ev_stress.mean_daily_ic != ev_base.mean_daily_ic  # stress scenario explicitly separated!

        decay = compute_ic_decay_curve(panel, factor_code="mom_12_1")
        assert [pt.horizon_sessions for pt in decay] == [5, 20, 40, 60]
        by_h = {pt.horizon_sessions: pt for pt in decay}
        assert by_h[5].status == "OK" and by_h[20].status == "OK" and by_h[40].status == "OK"
        # Over 561 sessions, h=60 has T_indep=10 < 12 and T/q=4.68 < 5 -> power guard enforces UNDERPOWERED!
        assert by_h[60].status == "UNDERPOWERED" and by_h[60].p_cons is None


class TestJTTranchesAndMultipleTestingAndDSR:
    def test_jt_overlapping_k_tranche_turnover_reduction_and_disclosures(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(
            mode="planted_alpha", seed=1402, n_sessions=1008
        )
        cfg = PITPanelConfig(
            start_date=sessions[320],
            end_date=sessions[880],
            factor_codes=("mom_12_1",),
            horizons=(20,),
            universe=UniverseSpec(
                mode="index_constituents",
                index_name="SYNTH_NIFTY_36",
                include_synthetic=True,
            ),
        )
        panel = PITPanelBuilder().build(bundle, cfg)

        jt_k1 = simulate_jt_tranche_quintiles(
            panel,
            bundle.dataset,
            factor_code="mom_12_1",
            horizon_sessions=20,
            rebalance_sessions=20,
        )
        jt_k4 = simulate_jt_tranche_quintiles(
            panel,
            bundle.dataset,
            factor_code="mom_12_1",
            horizon_sessions=20,
            rebalance_sessions=5,
        )
        assert jt_k1.n_tranches_k == 1
        assert jt_k4.n_tranches_k == 4
        assert jt_k4.is_verified_exchange_tariff is False
        assert COST_ASSUMPTION_NOTICE in jt_k4.notices
        assert PRI_VS_TRI_NOTE in jt_k4.notices
        assert jt_k1.mean_one_way_turnover_q5 is not None and jt_k4.mean_one_way_turnover_q5 is not None
        # Staggered K=4 tranches significantly dampen single-step rebalance turnover
        assert jt_k4.mean_one_way_turnover_q5 < jt_k1.mean_one_way_turnover_q5
        assert jt_k4.effective_one_way_cost_bps > 15.0  # statutory + 10bps slippage default

    def test_holm_benjamini_yekutieli_and_exact_periodic_dsr(self):
        # 1. Tier A Holm preserves M_TierA = 5 even with failed/underpowered None p-values
        holm = apply_holm_bonferroni(
            {"f1": 0.008, "f2": 0.020, "f3": 0.045, "f4": None},
            m_total=5,
            alpha=0.05,
        )
        by_id = {e.trial_id: e for e in holm.entries}
        assert holm.m_trials == 5
        assert by_id["f1"].adjusted_p_value == pytest.approx(0.040)
        assert by_id["f1"].rejected is True
        assert by_id["f2"].adjusted_p_value == pytest.approx(0.080)
        assert by_id["f2"].rejected is False
        assert by_id["f4"].adjusted_p_value == 1.0 and by_id["f4"].rejected is False

        # 2. Benjamini-Yekutieli matches SciPy & TrialCounterLedger preserves failed trials
        ledger = TrialCounterLedger()
        m_fam, m_glob = ledger.record_trials("VALUE", 4)
        assert (m_fam, m_glob) == (4, 4)
        m_fam2, m_glob2 = ledger.record_trials("VALUE", 6)
        assert (m_fam2, m_glob2) == (10, 10)  # prior failed/underpowered trials permanently counted

        p_dict = {"v1": 0.001, "v2": 0.015, "v3": None, "v4": 0.40}
        by_res = apply_benjamini_yekutieli(p_dict, m_total=m_glob2, alpha=0.05)
        expected_scipy = false_discovery_control([0.001, 0.015, 1.0, 0.40, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0], method="by")
        assert by_res.m_trials == 10
        assert by_res.entries[0].adjusted_p_value == pytest.approx(float(expected_scipy[0]))
        assert by_res.entries[1].adjusted_p_value == pytest.approx(float(expected_scipy[1]))

        # 3. Exact Z_0(M) order statistics & periodic DSR across trial scales
        assert expected_max_standard_normal_order_stat(1) == 0.0
        assert expected_max_standard_normal_order_stat(50) == pytest.approx(2.2763, abs=1e-4)

        rng = np.random.default_rng(123)
        rets = (0.0015 + rng.normal(0.0, 0.01, 252)).tolist()
        dsr_scales = compute_dsr_across_trial_scales(rets, m_family=10, m_global=50)
        p1 = dsr_scales["m_single"].dsr_probability
        p10 = dsr_scales["m_family"].dsr_probability
        p50 = dsr_scales["m_global"].dsr_probability
        assert p1 is not None and p10 is not None and p50 is not None
        assert p1 > p10 > p50
        assert dsr_scales["m_single"].periodic_benchmark_sr0 == 0.0

        assert compute_deflated_sharpe_ratio([0.01] * 8, m_trials=1).status == "UNDERPOWERED"
        assert compute_deflated_sharpe_ratio([0.0] * 25, m_trials=1).status == "ZERO_VARIANCE"
        # Explicit 0.0 trial_sharpe_variance MUST be floored by 1 / (n_eff - 1)
        dsr_floor = compute_deflated_sharpe_ratio(rets, m_trials=50, trial_sharpe_variance=0.0)
        dsr_default = compute_deflated_sharpe_ratio(rets, m_trials=50)
        assert dsr_floor.periodic_benchmark_sr0 == pytest.approx(dsr_default.periodic_benchmark_sr0)


class TestRegimeDummyHACAndChronologicalSplits:
    def test_causal_regime_invariance_continuous_hac_and_rare_regime_suppression(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(
            mode="planted_alpha", seed=1402, n_sessions=1008
        )
        bm_bars = bundle.dataset.benchmark_bars
        full_reg = label_causal_market_regimes(bm_bars, sessions, include_synthetic=True)

        # Future-Truncation Invariance for causal lagged regimes
        t_cut = sessions[650]
        trunc_bm = {d: b for d, b in bm_bars.items() if d <= t_cut}
        trunc_reg = label_causal_market_regimes(trunc_bm, sessions[:651], include_synthetic=True)
        for d in sessions[:651]:
            assert full_reg.regimes[d] == trunc_reg.regimes[d]

        # Warmup produces UNKNOWN; post-warmup populates multiple continuous regimes
        assert full_reg.regimes[sessions[10]] == "UNKNOWN"
        eval_dates = sessions[320:820]
        # Craft synthetic IC series matching eval_dates plus 1 rare 15-session regime shock (< 3 nonov obs at h=20!)
        custom_map = dict(full_reg.regimes)
        for idx_rare in range(100, 115):
            custom_map[eval_dates[idx_rare]] = "BEAR_HIGH_VOL"
        # Force majority into BULL_LOW_VOL vs BEAR_LOW_VOL so BULL/BEAR have T_indep >= 3, BEAR_HIGH_VOL has T_indep = 1 < 3
        for idx_b, d_b in enumerate(eval_dates):
            if 100 <= idx_b < 115:
                custom_map[d_b] = "BEAR_HIGH_VOL"
            elif idx_b < 260:
                custom_map[d_b] = "BULL_LOW_VOL"
            else:
                custom_map[d_b] = "BEAR_LOW_VOL"

        rng = np.random.default_rng(77)
        ic_vals = [
            0.06 + float(0.03 * rng.standard_normal())
            if custom_map[d] == "BULL_LOW_VOL"
            else (-0.02 + float(0.03 * rng.standard_normal()))
            for d in eval_dates
        ]
        reg_res = evaluate_regime_dummy_hac(
            eval_dates, ic_vals, custom_map, horizon_sessions=20, min_regime_t_indep=3
        )
        assert reg_res.status == "OK"
        assert reg_res.matrix_min_eigenvalue is not None and reg_res.matrix_min_eigenvalue >= -1e-12
        # Rare BEAR_HIGH_VOL (15 contiguous days at h=20 -> T_indep=1 < 3) MUST suppress inference!
        rare_coef = reg_res.coefficients["BEAR_HIGH_VOL"]
        assert rare_coef.t_indep == 1
        assert rare_coef.status == "SUPPRESSED_LOW_REGIME_N"
        assert rare_coef.p_value_hac is None and rare_coef.t_stat_hac is None
        assert rare_coef.mean_ic is not None
        # Contrast BULL_LOW_VOL vs BEAR_LOW_VOL unsuppressed & finite
        main_contrast = next(
            c for c in reg_res.contrasts if {c.regime_a, c.regime_b} == {"BULL_LOW_VOL", "BEAR_LOW_VOL"}
        )
        assert main_contrast.status == "OK" and main_contrast.p_value_hac is not None

        # Per-regime df regression check (Medium #1): regime with n_obs=65, t_indep=4 (>= 3, unsuppressed)
        # MUST use conservative df_r <= 3.0 rather than pooled ~500 df!
        per_reg_map = dict(custom_map)
        for idx_b, d_b in enumerate(eval_dates):
            if idx_b < 65:
                per_reg_map[d_b] = "BEAR_HIGH_VOL"
            else:
                per_reg_map[d_b] = "BULL_LOW_VOL"
        per_reg_res = evaluate_regime_dummy_hac(
            eval_dates, ic_vals, per_reg_map, horizon_sessions=20, min_regime_t_indep=3
        )
        bhv = per_reg_res.coefficients["BEAR_HIGH_VOL"]
        assert bhv.status == "OK" and bhv.t_indep == 4
        assert bhv.df_effective is not None and bhv.df_effective <= 3.0
        assert evaluate_regime_dummy_hac(
            eval_dates[:120], ic_vals[:120], per_reg_map, horizon_sessions=20
        ).status == "UNDERPOWERED"

    def test_chronological_splits_purge_embargo_and_sealed_holdout_lock(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(
            mode="pure_noise", seed=78, n_sessions=760
        )
        plan_b = generate_chronological_splits(
            sessions,
            track="TRACK_B_SELECTED",
            horizon_sessions=20,
            min_train_sessions=200,
            eval_window_sessions=80,
            step_sessions=80,
            holdout_sessions=100,
        )
        assert plan_b.purge_sessions >= 21
        assert plan_b.embargo_sessions >= 5
        assert len(plan_b.holdout_dates) == 100
        for fold in plan_b.folds:
            assert_fold_causality(fold, ordered_sessions=sessions, horizon_sessions=20)
            assert fold.eval_end < plan_b.holdout_dates[0]

        with pytest.raises(ValueError, match="purge_sessions"):
            generate_chronological_splits(sessions, horizon_sessions=20, purge_sessions=10)

        registry = HoldoutLockRegistry()
        rec1 = registry.request_holdout_unlock(
            program_id="prog_1",
            holdout_start=plan_b.holdout_dates[0],
            holdout_end=plan_b.holdout_dates[-1],
            dataset_digest="ds_sha_v1",
            selection_payload={"factor": "mom_12_1", "top_n": 10},
        )
        assert rec1.is_audit_replay is False

        # Second attempt with modified parameter fails closed!
        with pytest.raises(HoldoutSealedViolationError):
            registry.request_holdout_unlock(
                program_id="prog_1",
                holdout_start=plan_b.holdout_dates[0],
                holdout_end=plan_b.holdout_dates[-1],
                dataset_digest="ds_sha_v1",
                selection_payload={"factor": "mom_12_1", "top_n": 12},
            )
        # Separate program ID touching overlapping holdout window on same dataset also fails closed!
        with pytest.raises(HoldoutSealedViolationError):
            registry.request_holdout_unlock(
                program_id="prog_2",
                holdout_start=plan_b.holdout_dates[10],
                holdout_end=plan_b.holdout_dates[-1],
                dataset_digest="ds_sha_v1",
                selection_payload={"factor": "val_ep_ttm"},
            )
        # Re-evaluating exact same selection permitted only if audit replay explicitly opted in
        rec_replay = registry.request_holdout_unlock(
            program_id="prog_1",
            holdout_start=plan_b.holdout_dates[0],
            holdout_end=plan_b.holdout_dates[-1],
            dataset_digest="ds_sha_v1",
            selection_payload={"factor": "mom_12_1", "top_n": 10},
            allow_identical_audit_replay=True,
        )
        assert rec_replay.is_audit_replay is True


class TestLevel3AdapterAndCausalAdjCacheExactness:
    def test_causal_backtest_adj_cache_matches_fresh_adjuster_bit_identically(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(
            mode="planted_alpha", seed=1402, n_sessions=1008
        )
        ds = bundle.dataset
        cache = _CausalBacktestAdjustmentCache(ds, include_synthetic=True)

        # Pick instruments containing splits, bonuses, dividends & dense bars across chronological days
        test_iids = (1, 2, 10)
        check_indices = [120, 121, 250, 300, 450, 600, 750]

        t0_cache = time.perf_counter()
        cached_frames: dict[tuple[int, str, date], pd.DataFrame] = {}
        for d_idx in range(120, 751):
            d_eval = sessions[d_idx]
            for iid in test_iids:
                for mode in ("split_bonus_only", "total_return"):
                    df_c = cache.get_adjusted_df(iid, d_eval, mode=mode).copy()
                    if d_idx in check_indices:
                        cached_frames[(iid, mode, d_eval)] = df_c
        elapsed_cache = time.perf_counter() - t0_cache

        t0_fresh = time.perf_counter()
        for d_idx in check_indices:
            d_eval = sessions[d_idx]
            for iid in test_iids:
                raw_rows = [
                    {
                        "instrument_id": iid,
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
                    for d_b, b in sorted(ds.bars_by_instrument[iid].items())
                    if d_b <= d_eval
                ]
                raw_df = pd.DataFrame(raw_rows)
                first_d = raw_df["date"].iloc[0]
                acts_payload = [
                    {
                        "instrument_id": a.instrument_id,
                        "action_type": a.action_type,
                        "ex_date": a.ex_date,
                        "record_date": a.record_date,
                        "ratio_numerator": a.ratio_numerator,
                        "ratio_denominator": a.ratio_denominator,
                        "cash_amount": a.cash_amount,
                        "notes": a.notes,
                        "source": a.source,
                        "is_synthetic": a.is_synthetic,
                    }
                    for a in ds.corporate_actions_by_instrument.get(iid, ())
                    if first_d < a.ex_date <= d_eval
                ]
                for mode in ("split_bonus_only", "total_return"):
                    fresh_df = adjust_ohlcv_as_of(
                        raw_df, acts_payload, evaluation_date=d_eval, mode=mode, return_metadata=False
                    )
                    pd.testing.assert_frame_equal(cached_frames[(iid, mode, d_eval)], fresh_df, check_exact=True)
        elapsed_fresh = time.perf_counter() - t0_fresh
        per_call_cache = elapsed_cache / float(631 * len(test_iids) * 2)
        per_call_fresh = elapsed_fresh / float(len(check_indices) * len(test_iids) * 2)
        assert per_call_cache < per_call_fresh * 0.35

    def test_level3_dual_l3a_ew_and_l3b_retail_with_t1_two_step_rebalance(self):
        bundle, sessions = build_stage14_level1_synthetic_bundle(
            mode="planted_alpha", seed=1402, n_sessions=1008
        )
        # 1) Full 36-stock index run: RIGHTS/MERGER quarantined cleanly & EW fails closed on unresolved delisting
        cfg_36 = PITPanelConfig(
            start_date=sessions[320],
            end_date=sessions[860],
            factor_codes=("mom_12_1",),
            horizons=(20,),
            universe=UniverseSpec(
                mode="index_constituents",
                index_name="SYNTH_NIFTY_36",
                include_synthetic=True,
            ),
        )
        panel_36 = PITPanelBuilder().build(bundle, cfg_36)
        cmp_36 = run_level3_factor_backtest(
            bundle.dataset,
            panel_36,
            factor_code="mom_12_1",
            rebalance_every_sessions=20,
            m_family=5,
            m_global=15,
        )
        assert cmp_36.excluded_unsupported_ca_instruments == (35, 36)
        assert cmp_36.l3a_result.status == RunStatus.COMPLETED
        assert cmp_36.l3a_equal_weight_result.status == RunStatus.FAILED
        assert cmp_36.l3a_equal_weight_result.failure_details["reason"] == "UNRESOLVED_DELISTING"

        # 2) Clean 30-stock survivor cohort: ALL 4 L3 runs complete cleanly with T+1 two-step rebalance
        cfg = PITPanelConfig(
            start_date=sessions[320],
            end_date=sessions[860],
            factor_codes=("mom_12_1",),
            horizons=(20,),
            universe=UniverseSpec(
                mode="explicit_instruments",
                instrument_ids=tuple(range(1, 31)),
                include_synthetic=True,
            ),
        )
        panel = PITPanelBuilder().build(bundle, cfg)
        cmp = run_level3_factor_backtest(
            bundle.dataset,
            panel,
            factor_code="mom_12_1",
            rebalance_every_sessions=20,
            m_family=5,
            m_global=15,
        )
        assert cmp.epistemic_cap == "L1_TECHNICAL"
        assert cmp.is_synthetic is True
        assert cmp.is_verified_exchange_tariff is False
        assert COST_ASSUMPTION_NOTICE in cmp.notices
        assert PRI_VS_TRI_NOTE in cmp.notices
        assert cmp.l3a_result.status == RunStatus.COMPLETED
        assert cmp.l3a_equal_weight_result.status == RunStatus.COMPLETED
        assert cmp.l3b_baseline_result.status == RunStatus.COMPLETED
        assert cmp.l3b_dp_stress_result.status == RunStatus.COMPLETED

        # Verify L3a uses volume_impact slippage, 5% participation, ADV >= 10k, factor_quintile name, & N-1 returns
        assert cmp.l3a_result.strategy_name == "factor_quintile"
        assert cmp.l3a_result.execution_assumptions["slippage"]["model"] == "volume_impact"
        assert cmp.l3a_result.execution_assumptions["max_participation_rate"] == "0.05"
        assert cmp.l3a_result.execution_assumptions["min_adv_shares"] == 10_000
        assert cmp.l3a_daily_dsr["m_single"].n_obs == len(cmp.l3a_result.equity_curve) - 1

        # Verify neutralized Rank IC cleanly reads neutralized_ranks under sector_if_ge5
        panel_neut = PITPanelBuilder().build(
            bundle,
            PITPanelConfig(
                start_date=sessions[320],
                end_date=sessions[860],
                factor_codes=("mom_12_1",),
                horizons=(20,),
                universe=UniverseSpec(
                    mode="explicit_instruments",
                    instrument_ids=tuple(range(1, 31)),
                    include_synthetic=True,
                ),
                neutralization_mode="sector_if_ge5",
            ),
        )
        ev_neut = evaluate_panel_factor_statistics(panel_neut, factor_code="mom_12_1", horizon_sessions=20)
        ev_unneut = evaluate_panel_factor_statistics(panel, factor_code="mom_12_1", horizon_sessions=20)
        assert ev_neut.status == "OK"
        assert ev_neut.mean_daily_ic != ev_unneut.mean_daily_ic

        # Verify JT tranche handles initial skipped low-breadth rebalance without empty-slot dilution
        d0_jt = panel.evaluation_dates[0]
        proc_mut = dict(panel.processed_factors["mom_12_1"])
        proc_mut[d0_jt] = replace(proc_mut[d0_jt], low_breadth_quintile=True, quintile_buckets={})
        panel_skip0 = replace(panel, processed_factors={"mom_12_1": proc_mut})
        jt_skip = simulate_jt_tranche_quintiles(
            panel_skip0,
            bundle.dataset,
            factor_code="mom_12_1",
            horizon_sessions=20,
            rebalance_sessions=5,
        )
        assert jt_skip.step_dates[0] == panel.evaluation_dates[5]

        # T+1 two-step rebalance MUST prevent unsettled-cash INSUFFICIENT_CASH rejections!
        l3a_insuff = [
            ev
            for ev in cmp.l3a_result.order_events
            if ev.reason_code == "INSUFFICIENT_CASH"
        ]
        assert l3a_insuff == []
        assert len(cmp.l3a_result.trades) > 10
        assert cmp.l3a_daily_dsr["m_single"].status == "OK"
        assert cmp.l3a_excess_daily_dsr["m_single"].status == "OK"
        assert cmp.l3a_daily_dsr["m_single"].dsr_probability >= cmp.l3a_daily_dsr["m_global"].dsr_probability  # type: ignore[operator]
        assert cmp.l3a_excess_cagr_over_ew is not None
        assert cmp.max_aum_capacity_1pct_adv_inr is not None and cmp.max_aum_capacity_1pct_adv_inr > 0.0

        # L3b enforces RiskEngine INR 5,000 paper rules & captures DP sell charges cleanly
        assert cmp.l3b_physical_executability_pct is not None
        assert cmp.l3b_dp_drag_pct is not None
        assert float(cmp.l3b_dp_stress_result.metrics["total_charges"]) > float(
            cmp.l3b_baseline_result.metrics["total_charges"]
        )

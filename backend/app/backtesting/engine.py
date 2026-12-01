"""
StockPile — Stage 1.3 Core Chronological Next-Open Backtesting Engine

Orchestrates deterministic simulation over observed market sessions:
1. Pre-validates configuration, unsupported `RIGHTS`/`MERGER` events, and sessions.
2. Iterates strictly in chronological order `t_0 < t_1 < ... < t_{N-1}`:
   a) Settle due T+N sell proceeds & dividend receivables.
   b) Replay corporate actions in `(t_{k-1}, t_k]` before open.
   c) Execute queued `t_{k-1}` orders at `t_k` open (`SELL` before `BUY`).
   d) Force-exit holdings on final eligible session before delisting (or fail closed).
   e) Mark holdings to market at `t_k` raw close & enforce NAV reconciliation.
   f) Generate signals strictly from `PointInTimeMarketView(as_of=t_k)` for `t_{k+1}` open
      (final session signals explicitly expire as `END_OF_BACKTEST`).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from backend.app.data.normalization.adjuster import NORMALIZATION_METHODOLOGY_VERSION
from backend.app.data.normalization.corporate_actions import DIVIDEND_CASH_POLICY_VERSION
from backend.app.engines.risk.engine import RiskEngine
from backend.app.portfolio.manager import CASH_QUANT, FEE_QUANT, quantize_decimal

from .costs import CostSchedule, SlippageModel
from .data_loader import (
    PointInTimeMarketView,
    _CausalBacktestAdjustmentCache,
    find_unsupported_actions_in_window,
    resolve_trading_sessions,
)
from .execution import ExecutionSimulator, PortfolioLedger, UnresolvedBacktestError
from .metrics import compute_backtest_metrics
from .strategies import BacktestStrategy, get_strategy
from .types import (
    BACKTEST_METHODOLOGY_VERSION,
    CA_REPLAY_METHODOLOGY_VERSION,
    BacktestConfig,
    BacktestRunResult,
    EquityPointRecord,
    HistoricalDataset,
    OrderEvent,
    OrderRejectReason,
    PendingOrder,
    RunStatus,
    SignalIntent,
)

LOOKAHEAD_GUARD_VERSION = "pit-slicer-v1.0"


class BacktestEngine:
    """Deterministic, zero-look-ahead chronological backtesting engine."""

    def run(
        self,
        dataset: HistoricalDataset,
        config: BacktestConfig,
        *,
        strategy: BacktestStrategy | None = None,
    ) -> BacktestRunResult:
        """Execute full chronological simulation synchronously on pre-loaded dataset."""
        warnings: list[str] = []
        if config.start_date >= config.end_date:
            raise ValueError(f"start_date ({config.start_date}) must precede end_date ({config.end_date})")
        if not config.initial_capital.is_finite() or config.initial_capital <= Decimal("0"):
            raise ValueError(f"initial_capital must be positive finite Decimal, got {config.initial_capital!r}")
        if config.settlement_lag_days < 0:
            raise ValueError("settlement_lag_days must be >= 0")
        if config.max_participation_rate is not None and (
            config.max_participation_rate <= Decimal("0") or config.max_participation_rate > Decimal("1")
        ):
            raise ValueError("max_participation_rate must lie in (0, 1]")

        cost_schedule = CostSchedule.from_config(config.cost_config)
        slippage_model = SlippageModel(config.slippage_config)
        strat = strategy or get_strategy(config.strategy_name, config.strategy_params)

        risk_engine: RiskEngine | None = None
        if config.enforce_risk_gates:
            rp = config.risk_params or {}
            risk_engine = RiskEngine(
                max_risk_per_position_pct=rp.get("max_risk_per_position_pct"),
                max_single_stock_pct=rp.get("max_single_stock_pct"),
                max_sector_exposure_pct=rp.get("max_sector_exposure_pct"),
                max_portfolio_drawdown_pct=rp.get("max_portfolio_drawdown_pct"),
                min_cash_reserve_pct=rp.get("min_cash_reserve_pct"),
            )
        else:
            warnings.append(
                "UNCONSTRAINED_RESEARCH: RiskEngine hard pre-trade gates are disabled; "
                "results are NOT equivalent to risk-controlled strategy execution"
            )

        if dataset.is_synthetic:
            warnings.append(
                "SYNTHETIC_RESEARCH_DATA: Simulation uses synthetic fixtures (is_synthetic=True); "
                "never represent as historical market performance"
            )
        elif not dataset.is_official_feed:
            warnings.append(
                "LOCAL_UNVERIFIED_DATA: Simulation data is not verified as an official exchange feed"
            )

        if not cost_schedule.is_verified_exchange_tariff:
            warnings.append(
                f"COST_ASSUMPTION_NOTICE: Cost schedule '{cost_schedule.version}' uses configurable "
                "research assumptions; verify tariffs against live NSE/BSE/broker schedules"
            )

        execution_assumptions = self._build_execution_assumptions(
            config=config,
            cost_schedule=cost_schedule,
            slippage_model=slippage_model,
            risk_engine=risk_engine,
            strategy=strat,
        )
        dataset_provenance = self._build_dataset_provenance(dataset, config)

        # Check unsupported RIGHTS / MERGER across selected universe before simulation
        unsupported = find_unsupported_actions_in_window(
            dataset,
            universe=config.universe,
            window_start=config.start_date,
            end_date=config.end_date,
        )
        if unsupported:
            first = unsupported[0]
            msg = (
                f"Unsupported corporate action {first['action_type']} affecting {first['symbol']} "
                f"(instrument_id={first['instrument_id']}) on ex_date={first['ex_date']}; backtest failed closed"
            )
            return self._failed_result(
                config=config,
                strategy_name=strat.name,
                error_message=msg,
                failure_details={"reason": OrderRejectReason.UNSUPPORTED_ACTION.value, "unsupported_actions": unsupported},
                execution_assumptions=execution_assumptions,
                dataset_provenance=dataset_provenance,
                warnings=warnings,
            )

        sessions, cal_warnings = resolve_trading_sessions(
            dataset, config.start_date, config.end_date, config.universe
        )
        warnings.extend(cal_warnings)
        if len(sessions) < 2:
            return self._failed_result(
                config=config,
                strategy_name=strat.name,
                error_message="Insufficient observed market sessions in window (need >= 2 sessions for next-open execution)",
                failure_details={"reason": "INSUFFICIENT_SESSIONS", "sessions_found": len(sessions)},
                execution_assumptions=execution_assumptions,
                dataset_provenance=dataset_provenance,
                warnings=warnings,
            )

        if config.require_benchmark and not any(
            d in dataset.benchmark_bars for d in sessions
        ):
            return self._failed_result(
                config=config,
                strategy_name=strat.name,
                error_message=f"Required benchmark '{config.benchmark_name}' has zero observations in window",
                failure_details={"reason": "MISSING_BENCHMARK", "benchmark_name": config.benchmark_name},
                execution_assumptions=execution_assumptions,
                dataset_provenance=dataset_provenance,
                warnings=warnings,
            )

        ledger = PortfolioLedger(
            config.initial_capital,
            settlement_lag_days=config.settlement_lag_days,
            credit_dividend_on_record_date=config.credit_dividend_on_record_date,
        )
        shared_adj_cache = _CausalBacktestAdjustmentCache(
            dataset,
            include_synthetic=config.universe.include_synthetic,
        )
        executor = ExecutionSimulator(
            config=config,
            cost_schedule=cost_schedule,
            slippage_model=slippage_model,
            risk_engine=risk_engine,
        )

        equity_curve: list[EquityPointRecord] = []
        pending_orders: list[PendingOrder] = []
        peak_nav = ledger.initial_capital
        current_drawdown = 0.0
        prev_nav: Decimal | None = None
        prev_session: date | None = None

        try:
            for idx, trading_date in enumerate(sessions):
                # 1) Settle T+N cash proceeds & due dividend receivables
                ledger.settle_due_balances(trading_date)

                # 2) Pre-open corporate actions in (prev_session, trading_date]
                div_before = ledger.total_dividends
                pending_orders = ledger.apply_corporate_actions_pre_open(
                    prev_session=prev_session,
                    trading_date=trading_date,
                    dataset=dataset,
                    include_synthetic=config.universe.include_synthetic,
                    pending_orders=pending_orders,
                )
                div_today = quantize_decimal(ledger.total_dividends - div_before, CASH_QUANT)

                # 3) Strictly causal market view as of `trading_date`
                market_view = PointInTimeMarketView(
                    dataset,
                    trading_date,
                    config=config,
                    sessions_up_to_date=sessions[: idx + 1],
                    shared_adj_cache=shared_adj_cache,
                )

                # 4) Execute queued t_{k-1} orders at t_k open
                day_turnover = Decimal("0.00")
                day_charges = Decimal("0.000000")
                day_slippage = Decimal("0.000000")
                if pending_orders:
                    day_turnover, day_charges, day_slippage = executor.execute_open_orders(
                        session_idx=idx,
                        sessions=sessions,
                        pending_orders=pending_orders,
                        ledger=ledger,
                        market_view=market_view,
                        current_drawdown=current_drawdown,
                    )
                    pending_orders = []

                # 5) Force-exit delisting positions on final eligible session close
                pending_orders, d_turn, d_chg, d_slip = executor.force_delisting_exits_at_close(
                    session_idx=idx,
                    sessions=sessions,
                    ledger=ledger,
                    market_view=market_view,
                    pending_orders=pending_orders,
                )
                day_turnover = quantize_decimal(day_turnover + d_turn, CASH_QUANT)
                day_charges = quantize_decimal(day_charges + d_chg, FEE_QUANT)
                day_slippage = quantize_decimal(day_slippage + d_slip, FEE_QUANT)

                # 6) Close mark-to-market valuation
                invested_val, prices = ledger.mark_to_market_invested(market_view, warnings)
                positions_snap: list[dict[str, Any]] = []
                for iid, lots in sorted(ledger.lots_by_instrument.items()):
                    held_qty = sum(lot.remaining_quantity for lot in lots)
                    if held_qty <= 0:
                        continue
                    mark_px = prices[iid]
                    basis_val = quantize_decimal(
                        sum((lot.remaining_cost_basis for lot in lots), Decimal("0.00")),
                        CASH_QUANT,
                    )
                    mkt_val = quantize_decimal(mark_px * Decimal(held_qty), CASH_QUANT)
                    positions_snap.append(
                        {
                            "instrument_id": iid,
                            "symbol": lots[0].symbol,
                            "quantity": held_qty,
                            "cost_basis": str(basis_val),
                            "mark_price": str(mark_px),
                            "market_value": str(mkt_val),
                        }
                    )
                cash_bal = ledger.total_cash_balance
                div_recv = ledger.total_dividend_receivable
                portfolio_val = quantize_decimal(cash_bal + div_recv + invested_val, CASH_QUANT)

                # Strict conservation invariant check
                reconstructed = quantize_decimal(
                    ledger.settled_cash + ledger.unsettled_cash + div_recv + invested_val,
                    CASH_QUANT,
                )
                if abs(portfolio_val - reconstructed) > Decimal("0.01"):
                    raise AssertionError(
                        f"NAV conservation failure on {trading_date}: {portfolio_val} != {reconstructed}"
                    )

                if portfolio_val > peak_nav:
                    peak_nav = portfolio_val
                current_drawdown = (
                    float((portfolio_val - peak_nav) / peak_nav)
                    if peak_nav > Decimal("0")
                    else 0.0
                )
                daily_ret = (
                    float(portfolio_val / prev_nav - Decimal("1"))
                    if prev_nav is not None and prev_nav > Decimal("0")
                    else None
                )
                gross_exp_pct = (
                    round(float(invested_val / portfolio_val * Decimal("100")), 2)
                    if portfolio_val > Decimal("0")
                    else 0.0
                )
                bm_bar = dataset.benchmark_bars.get(trading_date)
                bm_val = (
                    bm_bar.close
                    if bm_bar is not None and (config.universe.include_synthetic or not bm_bar.is_synthetic)
                    else None
                )

                equity_curve.append(
                    EquityPointRecord(
                        trading_date=trading_date,
                        portfolio_value=portfolio_val,
                        cash_balance=cash_bal,
                        settled_cash=ledger.settled_cash,
                        unsettled_cash=ledger.unsettled_cash,
                        dividend_receivable=div_recv,
                        invested_value=invested_val,
                        benchmark_value=bm_val,
                        drawdown=round(current_drawdown, 6),
                        daily_return=daily_ret,
                        gross_exposure_pct=gross_exp_pct,
                        turnover_inr=day_turnover,
                        charges_inr=day_charges,
                        slippage_inr=day_slippage,
                        dividends_inr=div_today,
                        positions=tuple(positions_snap),
                    )
                )
                prev_nav = portfolio_val
                prev_session = trading_date

                # 7) Generate signals strictly from t_k close for t_{k+1} open
                intents = strat.generate_signals(market_view, ledger, config)
                if idx == len(sessions) - 1:
                    for intent in intents:
                        meta = market_view.get_instrument_meta(intent.instrument_id)
                        sym = meta.symbol if meta is not None else str(intent.instrument_id)
                        qty = (
                            ledger.held_quantity(intent.instrument_id)
                            if intent.side == "SELL" and intent.close_position
                            else int(intent.quantity or 0)
                        )
                        ledger.order_events.append(
                            OrderEvent(
                                trading_date=trading_date,
                                signal_date=trading_date,
                                instrument_id=intent.instrument_id,
                                symbol=sym,
                                side=intent.side,
                                requested_quantity=qty,
                                filled_quantity=0,
                                status="EXPIRED",
                                reason_code=OrderRejectReason.END_OF_BACKTEST.value,
                                detail="Signal emitted on final session cannot execute at same-day close",
                            )
                        )
                else:
                    pending_orders = self._queue_intents(
                        intents=intents,
                        trading_date=trading_date,
                        market_view=market_view,
                        ledger=ledger,
                    )
        except UnresolvedBacktestError as exc:
            return self._failed_result(
                config=config,
                strategy_name=strat.name,
                error_message=str(exc),
                failure_details=exc.details,
                execution_assumptions=execution_assumptions,
                dataset_provenance=dataset_provenance,
                warnings=warnings,
                equity_curve=equity_curve,
                trades=ledger.build_all_trade_records(),
                order_events=ledger.order_events,
                corporate_action_logs=ledger.corporate_action_logs,
                dividend_events=ledger.dividend_events,
            )

        all_trades = ledger.build_all_trade_records()
        metrics, metric_warnings = compute_backtest_metrics(
            equity_curve=equity_curve,
            trades=all_trades,
            initial_capital=ledger.initial_capital,
            risk_free_rate=config.risk_free_rate,
            total_charges=ledger.total_charges,
            total_slippage=ledger.total_slippage,
            total_dividends=ledger.total_dividends,
            total_turnover=ledger.total_gross_turnover,
        )
        for mw in metric_warnings:
            if mw not in warnings:
                warnings.append(mw)

        survivorship_free = any(
            m.delisted_date is not None or m.listing_status in ("DELISTED", "MERGED")
            for m in dataset.instruments.values()
        ) or config.universe.mode == "index_constituents"

        validation_report = {
            "lookahead_guard_version": LOOKAHEAD_GUARD_VERSION,
            "same_close_fills_blocked": True,
            "legacy_null_published_at_excluded": True,
            "observed_sessions_count": len(sessions),
            "survivorship_free": survivorship_free,
            "unconstrained_research": not config.enforce_risk_gates,
            "settlement_lag_days": config.settlement_lag_days,
            "orders_filled": sum(1 for e in ledger.order_events if e.status == "FILLED"),
            "orders_rejected": sum(1 for e in ledger.order_events if e.status == "REJECTED"),
            "orders_expired": sum(1 for e in ledger.order_events if e.status == "EXPIRED"),
            "orders_cancelled": sum(1 for e in ledger.order_events if e.status == "CANCELLED"),
            "final_unsettled_cash_inr": str(ledger.unsettled_cash),
            "final_dividend_receivable_inr": str(ledger.total_dividend_receivable),
        }

        final_val = equity_curve[-1].portfolio_value if equity_curve else ledger.initial_capital
        return BacktestRunResult(
            status=RunStatus.COMPLETED,
            strategy_name=strat.name,
            start_date=config.start_date,
            end_date=config.end_date,
            initial_capital=ledger.initial_capital,
            final_value=final_val,
            metrics=metrics,
            equity_curve=equity_curve,
            trades=all_trades,
            order_events=ledger.order_events,
            corporate_action_logs=ledger.corporate_action_logs,
            dividend_events=ledger.dividend_events,
            execution_assumptions=execution_assumptions,
            validation_report=validation_report,
            warnings=warnings,
            dataset_provenance=dataset_provenance,
        )

    @staticmethod
    def _queue_intents(
        *,
        intents: list[SignalIntent],
        trading_date: Any,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
    ) -> list[PendingOrder]:
        queued: list[PendingOrder] = []
        for intent in intents:
            meta = market_view.get_instrument_meta(intent.instrument_id)
            sym = meta.symbol if meta is not None else str(intent.instrument_id)
            bar = market_view.get_raw_bar(intent.instrument_id, trading_date)
            if bar is None or bar.close <= Decimal("0"):
                continue

            if intent.side == "SELL" and intent.close_position:
                qty = ledger.held_quantity(intent.instrument_id)
            else:
                qty = int(intent.quantity or 0)

            if qty <= 0:
                continue

            causal_adv = market_view.get_causal_adv_20(intent.instrument_id)
            data_age = market_view.get_data_age_sessions(intent.instrument_id)
            queued.append(
                PendingOrder(
                    instrument_id=intent.instrument_id,
                    symbol=sym,
                    side=intent.side,
                    quantity=qty,
                    signal_date=trading_date,
                    signal_close=bar.close,
                    stop_loss=intent.stop_loss,
                    target_price=intent.target_price,
                    signal_score=intent.signal_score,
                    close_position=intent.close_position,
                    reason=intent.reason,
                    exit_reason=intent.exit_reason,
                    causal_adv_20=causal_adv,
                    data_age_days=data_age if data_age is not None else 999,
                )
            )
        return queued

    @staticmethod
    def _build_execution_assumptions(
        *,
        config: BacktestConfig,
        cost_schedule: CostSchedule,
        slippage_model: SlippageModel,
        risk_engine: RiskEngine | None,
        strategy: BacktestStrategy,
    ) -> dict[str, Any]:
        effective_min_adv = (
            config.min_adv_shares
            if config.min_adv_shares is not None
            else (10_000 if config.enforce_risk_gates else None)
        )
        return {
            "methodology_version": BACKTEST_METHODOLOGY_VERSION,
            "ca_methodology_version": CA_REPLAY_METHODOLOGY_VERSION,
            "ca_adjuster_version": NORMALIZATION_METHODOLOGY_VERSION,
            "dividend_cash_policy_version": DIVIDEND_CASH_POLICY_VERSION,
            "cost_model_version": cost_schedule.version,
            "slippage_model_version": slippage_model.VERSION,
            "strategy_name": strategy.name,
            "strategy_params": dict(strategy.params),
            "universe_spec": config.universe.to_dict(),
            "benchmark_name": config.benchmark_name,
            "execution_timing": "T_close_signal_to_T_plus_1_open",
            "lot_accounting": "FIFO",
            "settlement_lag_days": config.settlement_lag_days,
            "settlement_rule": (
                "Proceeds settle into buying power after settlement_lag_days trading sessions; "
                "unsettled SELL proceeds cannot fund same-session BUYs when lag >= 1"
            ),
            "credit_dividend_on_record_date": config.credit_dividend_on_record_date,
            "consolidation_mode": config.consolidation_mode,
            "max_participation_rate": (
                str(config.max_participation_rate)
                if config.max_participation_rate is not None
                else None
            ),
            "min_adv_shares": effective_min_adv,
            "enforce_risk_gates": config.enforce_risk_gates,
            "risk_thresholds": (
                {
                    "max_risk_per_position_pct": round(risk_engine.max_risk_per_position * 100.0, 4),
                    "max_single_stock_pct": round(risk_engine.max_single_stock * 100.0, 4),
                    "max_sector_exposure_pct": round(risk_engine.max_sector_exposure * 100.0, 4),
                    "max_drawdown_pct": round(risk_engine.max_drawdown * 100.0, 4),
                    "min_cash_reserve_pct": round(risk_engine.min_cash_reserve * 100.0, 4),
                }
                if risk_engine is not None
                else None
            ),
            "cost_schedule": cost_schedule.to_assumptions_dict(),
            "slippage": config.slippage_config.to_dict(),
        }

    @staticmethod
    def _build_dataset_provenance(
        dataset: HistoricalDataset, config: BacktestConfig
    ) -> dict[str, Any]:
        return {
            "dataset_source": dataset.dataset_source,
            "provenance_tier": dataset.provenance_tier,
            "is_official_feed": dataset.is_official_feed,
            "is_synthetic": dataset.is_synthetic,
            "include_synthetic": config.universe.include_synthetic,
            "batches": [
                {
                    "batch_id": b.batch_id,
                    "dataset_type": b.dataset_type,
                    "source": b.source,
                    "provenance_tier": b.provenance_tier,
                    "is_official_feed": b.is_official_feed,
                    "is_synthetic": b.is_synthetic,
                    "checksum_sha256": b.checksum_sha256,
                }
                for b in dataset.batch_provenance
            ],
        }

    @staticmethod
    def _failed_result(
        *,
        config: BacktestConfig,
        strategy_name: str,
        error_message: str,
        failure_details: dict[str, Any],
        execution_assumptions: dict[str, Any],
        dataset_provenance: dict[str, Any],
        warnings: list[str],
        equity_curve: list[EquityPointRecord] | None = None,
        trades: list[Any] | None = None,
        order_events: list[OrderEvent] | None = None,
        corporate_action_logs: list[dict[str, Any]] | None = None,
        dividend_events: list[dict[str, Any]] | None = None,
    ) -> BacktestRunResult:
        return BacktestRunResult(
            status=RunStatus.FAILED,
            strategy_name=strategy_name,
            start_date=config.start_date,
            end_date=config.end_date,
            initial_capital=quantize_decimal(config.initial_capital, CASH_QUANT),
            final_value=None,
            metrics={},
            equity_curve=equity_curve or [],
            trades=trades or [],
            order_events=order_events or [],
            corporate_action_logs=corporate_action_logs or [],
            dividend_events=dividend_events or [],
            execution_assumptions=execution_assumptions,
            validation_report={
                "lookahead_guard_version": LOOKAHEAD_GUARD_VERSION,
                "failed": True,
                "failure_details": failure_details,
            },
            warnings=warnings,
            dataset_provenance=dataset_provenance,
            error_message=error_message,
            failure_details=failure_details,
        )

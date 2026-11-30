"""
StockPile — Stage 1.3 Persistent Backtesting Orchestration Service

Bridges FastAPI endpoints and PostgreSQL persistence cleanly onto the
deterministic Stage 1.3 chronological `BacktestEngine` without duplicating
financial math or relaxing `PAPER`-only/ownership invariants.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
from dataclasses import asdict
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.schemas import (
    BacktestCostConfigCreate,
    BacktestCreate,
    BacktestDeleteResponse,
    BacktestEquityCurveListResponse,
    BacktestEquityPointResponse,
    BacktestListResponse,
    BacktestResponse,
    BacktestStatusResponse,
    BacktestSummaryResponse,
    BacktestTradeListResponse,
    BacktestTradeResponse,
)
from backend.app.backtesting import (
    BACKTEST_METHODOLOGY_VERSION,
    CA_REPLAY_METHODOLOGY_VERSION,
    BacktestConfig,
    BacktestEngine,
    BacktestRunResult,
    CostConfig,
    CostSchedule,
    RunStatus,
    SlippageConfig,
    SlippageModel,
    UniverseSpec,
    load_historical_dataset_from_db,
)
from backend.app.config import settings
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.backtest import (
    BacktestEquityPoint,
    BacktestRun,
    BacktestStatus,
    BacktestTrade,
)
from backend.app.database.models.portfolio import TradingMode
from backend.app.portfolio.manager import CASH_QUANT, FEE_QUANT, PRICE_QUANT, quantize_decimal

logger = structlog.get_logger(__name__)
_FACTOR_QUANT = Decimal("0.00000001")


class BacktestValidationError(ValueError):
    """Raised when request/config validation fails cleanly (HTTP 422)."""


class BacktestConflictError(RuntimeError):
    """Raised on Idempotency-Key payload conflict (HTTP 409)."""


class BacktestModeError(PermissionError):
    """Raised when PAPER-mode execution invariant is violated (HTTP 403)."""


class BacktestNotFoundError(LookupError):
    """Raised when backtest run does not exist or does not belong to user (HTTP 404)."""


class BacktestPersistenceError(RuntimeError):
    """Raised on unexpected SQLAlchemy persistence error (HTTP 500)."""


def _json_safe(value: Any) -> Any:
    """Recursively convert Decimal/date/Enum/NaN into strict PostgreSQL JSON primitives."""
    if value is None or isinstance(value, bool | str | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else None
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


def _finite_float_or_none(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _opt_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    return int(val)


def _opt_decimal(val: Any, quant: Decimal) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    return quantize_decimal(val, quant)


def _normalize_idempotency_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) > 128:
        raise BacktestValidationError("Idempotency-Key exceeds maximum length of 128 characters")
    return cleaned


def _cost_config_to_dict(cc: CostConfig) -> dict[str, Any]:
    raw = {
        "preset": cc.preset,
        "brokerage_mode": cc.brokerage_mode,
        "flat_brokerage_inr": cc.flat_brokerage_inr,
        "brokerage_pct": cc.brokerage_pct,
        "brokerage_cap_inr": cc.brokerage_cap_inr,
        "stt_buy_pct": cc.stt_buy_pct,
        "stt_sell_pct": cc.stt_sell_pct,
        "exchange_charges_pct": cc.exchange_charges_pct,
        "sebi_fee_pct": cc.sebi_fee_pct,
        "gst_pct": cc.gst_pct,
        "stamp_duty_buy_pct": cc.stamp_duty_buy_pct,
        "dp_charge_per_sell_inr": cc.dp_charge_per_sell_inr,
        "dp_charge_subject_to_gst": cc.dp_charge_subject_to_gst,
    }
    return {k: _json_safe(v) for k, v in raw.items()}


def backtest_config_to_dict(cfg: BacktestConfig, *, request_hash: str | None = None) -> dict[str, Any]:
    """Serialize `BacktestConfig` losslessly into a canonical JSON dict."""
    payload: dict[str, Any] = _json_safe(
        {
            "strategy_name": cfg.strategy_name,
            "strategy_params": cfg.strategy_params,
            "start_date": cfg.start_date,
            "end_date": cfg.end_date,
            "initial_capital": quantize_decimal(cfg.initial_capital, CASH_QUANT),
            "universe": cfg.universe.to_dict(),
            "benchmark_name": cfg.benchmark_name,
            "cost_config": _cost_config_to_dict(cfg.cost_config),
            "slippage_config": cfg.slippage_config.to_dict(),
            "settlement_lag_days": cfg.settlement_lag_days,
            "max_participation_rate": cfg.max_participation_rate,
            "min_adv_shares": cfg.min_adv_shares,
            "enforce_risk_gates": cfg.enforce_risk_gates,
            "risk_params": cfg.risk_params,
            "credit_dividend_on_record_date": cfg.credit_dividend_on_record_date,
            "consolidation_mode": cfg.consolidation_mode,
            "warmup_calendar_days": cfg.warmup_calendar_days,
            "require_benchmark": cfg.require_benchmark,
            "risk_free_rate": cfg.risk_free_rate,
            "methodology_version": BACKTEST_METHODOLOGY_VERSION,
            "ca_methodology_version": CA_REPLAY_METHODOLOGY_VERSION,
        }
    )
    if request_hash is not None:
        payload["request_hash"] = request_hash
    return payload


def to_backtest_config(body: BacktestCreate) -> BacktestConfig:
    """Convert validated `BacktestCreate` payload into immutable `BacktestConfig`."""
    cap = quantize_decimal(body.initial_capital, CASH_QUANT)
    if cap <= Decimal("0"):
        raise BacktestValidationError("initial_capital must quantize above INR 0.00")

    cc_in = body.cost_config
    cost_cfg = CostConfig(
        preset=cc_in.preset,
        brokerage_mode=cc_in.brokerage_mode,
        flat_brokerage_inr=cc_in.flat_brokerage_inr,
        brokerage_pct=cc_in.brokerage_pct,
        brokerage_cap_inr=cc_in.brokerage_cap_inr,
        stt_buy_pct=cc_in.stt_buy_pct,
        stt_sell_pct=cc_in.stt_sell_pct,
        exchange_charges_pct=cc_in.exchange_charges_pct,
        sebi_fee_pct=cc_in.sebi_fee_pct,
        gst_pct=cc_in.gst_pct,
        stamp_duty_buy_pct=cc_in.stamp_duty_buy_pct,
        dp_charge_per_sell_inr=cc_in.dp_charge_per_sell_inr,
        dp_charge_subject_to_gst=cc_in.dp_charge_subject_to_gst,
    )
    sc_in = body.slippage_config
    slip_cfg = SlippageConfig(
        model=sc_in.model,
        base_bps=sc_in.base_bps,
        impact_coeff_bps=sc_in.impact_coeff_bps,
        max_slippage_bps=sc_in.max_slippage_bps,
        clamp_to_circuits=sc_in.clamp_to_circuits,
    )
    univ = UniverseSpec(
        mode=body.universe.mode,
        instrument_ids=tuple(body.universe.instrument_ids),
        index_name=body.universe.index_name,
        include_synthetic=body.universe.include_synthetic,
    )
    risk_dict: dict[str, float] | None = None
    if body.risk_params is not None:
        dumped = body.risk_params.model_dump(exclude_none=True)
        risk_dict = {k: float(v) for k, v in dumped.items()} if dumped else None

    return BacktestConfig(
        strategy_name=body.strategy_name,
        start_date=body.start_date,
        end_date=body.end_date,
        initial_capital=cap,
        universe=univ,
        benchmark_name=body.benchmark_name,
        strategy_params=dict(body.parameters),
        cost_config=cost_cfg,
        slippage_config=slip_cfg,
        settlement_lag_days=body.settlement_lag_days,
        max_participation_rate=body.max_participation_rate,
        min_adv_shares=body.min_adv_shares,
        enforce_risk_gates=body.enforce_risk_gates,
        risk_params=risk_dict,
        credit_dividend_on_record_date=body.credit_dividend_on_record_date,
        consolidation_mode=body.consolidation_mode,
        warmup_calendar_days=body.warmup_calendar_days,
        require_benchmark=body.require_benchmark,
        risk_free_rate=float(body.risk_free_rate),
    )


def compute_request_hash(cfg: BacktestConfig) -> str:
    canonical = json.dumps(
        backtest_config_to_dict(cfg), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_reproducibility_hash(
    cfg: BacktestConfig, dataset_provenance: dict[str, Any]
) -> str:
    payload = {
        "config": backtest_config_to_dict(cfg),
        "dataset_provenance": _json_safe(dataset_provenance),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def reconstruct_backtest_config(run: BacktestRun) -> BacktestConfig:
    """Reconstruct exact `BacktestConfig` from persisted `BacktestRun` metadata."""
    blob = dict(run.config or {})
    univ_blob = blob.get("universe") or run.universe_spec or {}
    cc_blob = blob.get("cost_config") or run.cost_config or {}
    sc_blob = blob.get("slippage_config") or run.slippage_config or {}

    cc_schema = BacktestCostConfigCreate(**{k: v for k, v in cc_blob.items() if k in BacktestCostConfigCreate.model_fields})
    cost_cfg = CostConfig(
        preset=cc_schema.preset,
        brokerage_mode=cc_schema.brokerage_mode,
        flat_brokerage_inr=cc_schema.flat_brokerage_inr,
        brokerage_pct=cc_schema.brokerage_pct,
        brokerage_cap_inr=cc_schema.brokerage_cap_inr,
        stt_buy_pct=cc_schema.stt_buy_pct,
        stt_sell_pct=cc_schema.stt_sell_pct,
        exchange_charges_pct=cc_schema.exchange_charges_pct,
        sebi_fee_pct=cc_schema.sebi_fee_pct,
        gst_pct=cc_schema.gst_pct,
        stamp_duty_buy_pct=cc_schema.stamp_duty_buy_pct,
        dp_charge_per_sell_inr=cc_schema.dp_charge_per_sell_inr,
        dp_charge_subject_to_gst=cc_schema.dp_charge_subject_to_gst,
    )
    slip_cfg = SlippageConfig(
        model=sc_blob.get("model", "fixed_bps"),
        base_bps=Decimal(str(sc_blob.get("base_bps", "5.0"))),
        impact_coeff_bps=Decimal(str(sc_blob.get("impact_coeff_bps", "0.0"))),
        max_slippage_bps=Decimal(str(sc_blob.get("max_slippage_bps", "500.0"))),
        clamp_to_circuits=bool(sc_blob.get("clamp_to_circuits", True)),
    )
    univ = UniverseSpec(
        mode=univ_blob.get("mode", "all_eligible"),
        instrument_ids=tuple(int(i) for i in (univ_blob.get("instrument_ids") or [])),
        index_name=univ_blob.get("index_name"),
        include_synthetic=bool(univ_blob.get("include_synthetic", False)),
    )
    max_part_raw = blob.get("max_participation_rate")
    return BacktestConfig(
        strategy_name=run.strategy_name,
        start_date=run.start_date,
        end_date=run.end_date,
        initial_capital=quantize_decimal(run.initial_capital, CASH_QUANT),
        universe=univ,
        benchmark_name=run.benchmark_name,
        strategy_params=dict(run.strategy_params or {}),
        cost_config=cost_cfg,
        slippage_config=slip_cfg,
        settlement_lag_days=run.settlement_lag_days,
        max_participation_rate=(
            Decimal(str(max_part_raw)) if max_part_raw is not None else None
        ),
        min_adv_shares=blob.get("min_adv_shares"),
        enforce_risk_gates=run.enforce_risk_gates,
        risk_params=dict(run.risk_config) if run.risk_config else None,
        credit_dividend_on_record_date=bool(
            blob.get("credit_dividend_on_record_date", True)
        ),
        consolidation_mode=blob.get("consolidation_mode", "consolidated"),
        warmup_calendar_days=int(blob.get("warmup_calendar_days", 420)),
        require_benchmark=bool(blob.get("require_benchmark", False)),
        risk_free_rate=float(blob.get("risk_free_rate", 0.06)),
    )


def _status_str(status_val: BacktestStatus | str) -> str:
    return status_val.value if isinstance(status_val, BacktestStatus) else str(status_val)


def _extract_batch_ids(dataset_provenance: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for entry in dataset_provenance.get("batches", []) or []:
        bid = entry.get("batch_id")
        if bid and str(bid) not in seen:
            s_bid = str(bid)
            seen.add(s_bid)
            out.append(s_bid)
    return out


def _serialize_run_detail(
    run: BacktestRun,
    *,
    trades_count: int,
    equity_points_count: int,
    idempotent_replay: bool = False,
) -> BacktestResponse:
    st = _status_str(run.status)
    return BacktestResponse(
        id=run.id,
        user_id=run.user_id,
        status=st,
        is_complete=(st == BacktestStatus.COMPLETED.value),
        trading_mode=TradingMode.PAPER.value,
        strategy_name=run.strategy_name,
        strategy_params=dict(run.strategy_params or {}),
        universe_spec=dict(run.universe_spec or {}),
        benchmark_name=run.benchmark_name,
        config=dict(run.config) if run.config is not None else None,
        start_date=run.start_date,
        end_date=run.end_date,
        initial_capital=quantize_decimal(run.initial_capital, CASH_QUANT),
        final_value=_opt_decimal(run.final_value, CASH_QUANT),
        total_return=run.total_return,
        cagr=run.cagr,
        volatility=run.volatility,
        sharpe_ratio=run.sharpe_ratio,
        sortino_ratio=run.sortino_ratio,
        max_drawdown=run.max_drawdown,
        current_drawdown=run.current_drawdown,
        calmar_ratio=run.calmar_ratio,
        var_95=run.var_95,
        var_99=run.var_99,
        cvar_95=run.cvar_95,
        beta_vs_nifty=run.beta_vs_nifty,
        benchmark_return=run.benchmark_return,
        benchmark_cagr=run.benchmark_cagr,
        active_cagr_spread=run.active_cagr_spread,
        alpha=run.alpha,
        win_rate=run.win_rate,
        profit_factor=run.profit_factor,
        total_trades=run.total_trades,
        open_positions_count=run.open_positions_count,
        turnover=run.turnover,
        cumulative_turnover=run.cumulative_turnover,
        exposure_pct=run.exposure_pct,
        avg_cash_pct=run.avg_cash_pct,
        total_charges=_opt_decimal(run.total_charges, FEE_QUANT),
        total_slippage=_opt_decimal(run.total_slippage, FEE_QUANT),
        total_dividends=_opt_decimal(run.total_dividends, CASH_QUANT),
        metrics=dict(run.metrics) if run.metrics is not None else None,
        methodology_version=run.methodology_version,
        ca_methodology_version=run.ca_methodology_version,
        cost_model_version=run.cost_model_version,
        slippage_model_version=run.slippage_model_version,
        cost_config=dict(run.cost_config or {}),
        slippage_config=dict(run.slippage_config or {}),
        settlement_lag_days=run.settlement_lag_days,
        enforce_risk_gates=run.enforce_risk_gates,
        unconstrained_research=run.unconstrained_research,
        risk_config=dict(run.risk_config) if run.risk_config is not None else None,
        execution_assumptions=dict(run.execution_assumptions or {}),
        provenance_tier=run.provenance_tier,
        is_official_feed=run.is_official_feed,
        is_synthetic=run.is_synthetic,
        dataset_provenance=dict(run.dataset_provenance or {}),
        data_batch_ids=list(run.data_batch_ids or []),
        reproducibility_hash=run.reproducibility_hash,
        idempotency_key=run.idempotency_key,
        validation_report=dict(run.validation_report or {}),
        warnings=list(run.warnings or []),
        error_message=run.error_message,
        failure_details=dict(run.failure_details) if run.failure_details is not None else None,
        trades_count=trades_count,
        equity_points_count=equity_points_count,
        idempotent_replay=idempotent_replay,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        updated_at=run.updated_at,
    )


def _serialize_run_summary(run: BacktestRun) -> BacktestSummaryResponse:
    st = _status_str(run.status)
    return BacktestSummaryResponse(
        id=run.id,
        user_id=run.user_id,
        status=st,
        is_complete=(st == BacktestStatus.COMPLETED.value),
        trading_mode=TradingMode.PAPER.value,
        strategy_name=run.strategy_name,
        benchmark_name=run.benchmark_name,
        start_date=run.start_date,
        end_date=run.end_date,
        initial_capital=quantize_decimal(run.initial_capital, CASH_QUANT),
        final_value=_opt_decimal(run.final_value, CASH_QUANT),
        total_return=run.total_return,
        cagr=run.cagr,
        sharpe_ratio=run.sharpe_ratio,
        sortino_ratio=run.sortino_ratio,
        max_drawdown=run.max_drawdown,
        win_rate=run.win_rate,
        profit_factor=run.profit_factor,
        total_trades=run.total_trades,
        open_positions_count=run.open_positions_count,
        methodology_version=run.methodology_version,
        ca_methodology_version=run.ca_methodology_version,
        cost_model_version=run.cost_model_version,
        slippage_model_version=run.slippage_model_version,
        provenance_tier=run.provenance_tier,
        is_official_feed=run.is_official_feed,
        is_synthetic=run.is_synthetic,
        unconstrained_research=run.unconstrained_research,
        reproducibility_hash=run.reproducibility_hash,
        error_message=run.error_message,
        warnings=list(run.warnings or []),
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


def _serialize_trade(t: BacktestTrade) -> BacktestTradeResponse:
    return BacktestTradeResponse(
        id=t.id,
        backtest_id=t.backtest_id,
        instrument_id=t.instrument_id,
        lot_sequence=t.lot_sequence,
        symbol=t.symbol,
        side=t.side,
        signal_date=t.signal_date,
        entry_date=t.entry_date,
        exit_date=t.exit_date,
        raw_entry_price=quantize_decimal(t.raw_entry_price, PRICE_QUANT),
        entry_price=quantize_decimal(t.entry_price, PRICE_QUANT),
        exit_price=_opt_decimal(t.exit_price, PRICE_QUANT),
        entry_quantity=t.entry_quantity,
        quantity=t.quantity,
        split_factor=quantize_decimal(t.split_factor, _FACTOR_QUANT),
        remaining_cost_basis=quantize_decimal(t.remaining_cost_basis, CASH_QUANT),
        pnl=_opt_decimal(t.pnl, CASH_QUANT),
        charges=quantize_decimal(t.charges, FEE_QUANT),
        slippage=quantize_decimal(t.slippage, FEE_QUANT),
        brokerage=quantize_decimal(t.brokerage, FEE_QUANT),
        stt=quantize_decimal(t.stt, FEE_QUANT),
        exchange_charges=quantize_decimal(t.exchange_charges, FEE_QUANT),
        sebi_fee=quantize_decimal(t.sebi_fee, FEE_QUANT),
        gst=quantize_decimal(t.gst, FEE_QUANT),
        stamp_duty=quantize_decimal(t.stamp_duty, FEE_QUANT),
        other_charges=quantize_decimal(t.other_charges, FEE_QUANT),
        holding_days=t.holding_days,
        exit_reason=t.exit_reason,
        signal_score=t.signal_score,
    )


def _serialize_equity_point(pt: BacktestEquityPoint) -> BacktestEquityPointResponse:
    return BacktestEquityPointResponse(
        id=pt.id,
        backtest_id=pt.backtest_id,
        trading_date=pt.trading_date,
        portfolio_value=quantize_decimal(pt.portfolio_value, CASH_QUANT),
        cash_balance=quantize_decimal(pt.cash_balance, CASH_QUANT),
        settled_cash=quantize_decimal(pt.settled_cash, CASH_QUANT),
        unsettled_cash=quantize_decimal(pt.unsettled_cash, CASH_QUANT),
        dividend_receivable=quantize_decimal(pt.dividend_receivable, CASH_QUANT),
        invested_value=quantize_decimal(pt.invested_value, CASH_QUANT),
        benchmark_value=_opt_decimal(pt.benchmark_value, PRICE_QUANT),
        drawdown=pt.drawdown,
        daily_return=pt.daily_return,
        gross_exposure_pct=pt.gross_exposure_pct,
        turnover_inr=quantize_decimal(pt.turnover_inr, CASH_QUANT),
        charges_inr=quantize_decimal(pt.charges_inr, FEE_QUANT),
        slippage_inr=quantize_decimal(pt.slippage_inr, FEE_QUANT),
        dividends_inr=quantize_decimal(pt.dividends_inr, CASH_QUANT),
        positions=list(pt.positions or []),
    )


class BacktestService:
    """Transactional orchestration and ownership-enforced persistence for Stage 1.3 backtests."""

    async def _get_owned_run_or_404(
        self, db: AsyncSession, *, backtest_id: UUID, user_id: UUID
    ) -> BacktestRun:
        run = (
            await db.execute(
                select(BacktestRun).where(
                    BacktestRun.id == backtest_id, BacktestRun.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        if run is None:
            raise BacktestNotFoundError("Backtest run not found")
        return run

    async def _count_children(
        self, db: AsyncSession, *, backtest_id: UUID
    ) -> tuple[int, int]:
        trades_cnt = int(
            (
                await db.execute(
                    select(func.count(BacktestTrade.id)).where(
                        BacktestTrade.backtest_id == backtest_id
                    )
                )
            ).scalar_one()
            or 0
        )
        eq_cnt = int(
            (
                await db.execute(
                    select(func.count(BacktestEquityPoint.id)).where(
                        BacktestEquityPoint.backtest_id == backtest_id
                    )
                )
            ).scalar_one()
            or 0
        )
        return trades_cnt, eq_cnt

    async def create_and_run_backtest(
        self,
        db: AsyncSession,
        *,
        user_id: UUID,
        body: BacktestCreate,
        idempotency_key: str | None = None,
    ) -> BacktestResponse:
        if settings.trading_mode.value != TradingMode.PAPER.value:
            raise BacktestModeError("Backtesting is strictly restricted to PAPER mode")

        clean_key = _normalize_idempotency_key(idempotency_key)
        cfg = to_backtest_config(body)
        req_hash = compute_request_hash(cfg)
        cfg_dict = backtest_config_to_dict(cfg, request_hash=req_hash)

        cost_schedule = CostSchedule.from_config(cfg.cost_config)
        slippage_model = SlippageModel(cfg.slippage_config)

        try:
            if clean_key is not None:
                existing = (
                    await db.execute(
                        select(BacktestRun).where(
                            BacktestRun.user_id == user_id,
                            BacktestRun.idempotency_key == clean_key,
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    existing_req_hash = (existing.config or {}).get("request_hash")
                    if existing_req_hash != req_hash:
                        raise BacktestConflictError(
                            "Idempotency-Key was already used with different backtest parameters"
                        )
                    t_cnt, e_cnt = await self._count_children(db, backtest_id=existing.id)
                    return _serialize_run_detail(
                        existing,
                        trades_count=t_cnt,
                        equity_points_count=e_cnt,
                        idempotent_replay=True,
                    )

            now_utc = datetime.now(UTC)
            prov_tier = "synthetic" if cfg.universe.include_synthetic else "local_unverified"
            run = BacktestRun(
                user_id=user_id,
                strategy_name=cfg.strategy_name,
                strategy_params=_json_safe(cfg.strategy_params),
                universe_spec=_json_safe(cfg.universe.to_dict()),
                benchmark_name=cfg.benchmark_name,
                config=cfg_dict,
                start_date=cfg.start_date,
                end_date=cfg.end_date,
                initial_capital=cfg.initial_capital,
                final_value=None,
                status=BacktestStatus.RUNNING,
                methodology_version=BACKTEST_METHODOLOGY_VERSION,
                ca_methodology_version=CA_REPLAY_METHODOLOGY_VERSION,
                cost_model_version=cost_schedule.version,
                slippage_model_version=slippage_model.VERSION,
                cost_config=_cost_config_to_dict(cfg.cost_config),
                slippage_config=_json_safe(cfg.slippage_config.to_dict()),
                settlement_lag_days=cfg.settlement_lag_days,
                enforce_risk_gates=cfg.enforce_risk_gates,
                unconstrained_research=not cfg.enforce_risk_gates,
                risk_config=_json_safe(cfg.risk_params) if cfg.risk_params is not None else None,
                execution_assumptions={},
                provenance_tier=prov_tier,
                is_official_feed=False,
                is_synthetic=(prov_tier == "synthetic"),
                dataset_provenance={},
                data_batch_ids=[],
                reproducibility_hash=req_hash,
                idempotency_key=clean_key,
                validation_report={},
                warnings=[],
                started_at=now_utc,
            )

            try:
                async with db.begin_nested():
                    db.add(run)
                    await db.flush()
            except IntegrityError as exc:
                if clean_key is not None:
                    winner = (
                        await db.execute(
                            select(BacktestRun).where(
                                BacktestRun.user_id == user_id,
                                BacktestRun.idempotency_key == clean_key,
                            )
                        )
                    ).scalar_one_or_none()
                    if winner is not None:
                        if (winner.config or {}).get("request_hash") != req_hash:
                            raise BacktestConflictError(
                                "Idempotency-Key conflict on concurrent backtest request"
                            ) from exc
                        t_cnt, e_cnt = await self._count_children(db, backtest_id=winner.id)
                        return _serialize_run_detail(
                            winner,
                            trades_count=t_cnt,
                            equity_points_count=e_cnt,
                            idempotent_replay=True,
                        )
                raise BacktestPersistenceError("Failed to initialize BacktestRun row") from exc

            dataset = await load_historical_dataset_from_db(db, cfg)
            sim_result: BacktestRunResult = await asyncio.to_thread(
                BacktestEngine().run, dataset, cfg
            )

            done_utc = datetime.now(UTC)
            ds_prov = _json_safe(sim_result.dataset_provenance)
            tier = str(ds_prov.get("provenance_tier") or "local_unverified")
            if tier not in {"synthetic", "local_unverified", "official_feed"}:
                tier = "local_unverified"
            is_synth = tier == "synthetic"
            is_off = tier == "official_feed"

            run.provenance_tier = tier
            run.is_synthetic = is_synth
            run.is_official_feed = is_off
            run.dataset_provenance = ds_prov
            run.data_batch_ids = _extract_batch_ids(ds_prov)
            run.reproducibility_hash = compute_reproducibility_hash(cfg, ds_prov)
            run.execution_assumptions = _json_safe(sim_result.execution_assumptions)
            run.validation_report = _json_safe(sim_result.validation_report)
            run.warnings = _json_safe(sim_result.warnings)
            run.order_events = _json_safe([asdict(ev) for ev in sim_result.order_events])
            run.corporate_action_logs = _json_safe(sim_result.corporate_action_logs)
            run.dividend_events = _json_safe(sim_result.dividend_events)
            run.completed_at = done_utc

            trades_cnt = 0
            eq_cnt = 0

            if sim_result.status == RunStatus.COMPLETED:
                run.status = BacktestStatus.COMPLETED
                run.final_value = (
                    quantize_decimal(sim_result.final_value, CASH_QUANT)
                    if sim_result.final_value is not None
                    else None
                )
                run.error_message = None
                run.failure_details = None

                m = _json_safe(sim_result.metrics)
                run.metrics = m
                run.total_return = _finite_float_or_none(m.get("total_return"))
                run.cagr = _finite_float_or_none(m.get("cagr"))
                run.volatility = _finite_float_or_none(m.get("volatility"))
                run.sharpe_ratio = _finite_float_or_none(m.get("sharpe_ratio"))
                run.sortino_ratio = _finite_float_or_none(m.get("sortino_ratio"))
                run.max_drawdown = _finite_float_or_none(m.get("max_drawdown"))
                run.current_drawdown = _finite_float_or_none(m.get("current_drawdown"))
                run.calmar_ratio = _finite_float_or_none(m.get("calmar_ratio"))
                run.var_95 = _finite_float_or_none(m.get("var_95"))
                run.var_99 = _finite_float_or_none(m.get("var_99"))
                run.cvar_95 = _finite_float_or_none(m.get("cvar_95"))
                run.beta_vs_nifty = _finite_float_or_none(m.get("beta_vs_nifty"))
                run.benchmark_return = _finite_float_or_none(m.get("benchmark_return"))
                run.benchmark_cagr = _finite_float_or_none(m.get("benchmark_cagr"))
                run.active_cagr_spread = _finite_float_or_none(m.get("active_cagr_spread"))
                run.alpha = _finite_float_or_none(m.get("alpha"))
                run.win_rate = _finite_float_or_none(m.get("win_rate"))
                run.profit_factor = _finite_float_or_none(m.get("profit_factor"))
                run.total_trades = _opt_int(m.get("total_trades"))
                run.open_positions_count = _opt_int(m.get("open_positions_count"))
                run.turnover = _finite_float_or_none(m.get("turnover"))
                run.cumulative_turnover = _finite_float_or_none(m.get("cumulative_turnover"))
                run.exposure_pct = _finite_float_or_none(m.get("exposure_pct"))
                run.avg_cash_pct = _finite_float_or_none(m.get("avg_cash_pct"))
                run.total_charges = _opt_decimal(m.get("total_charges"), FEE_QUANT)
                run.total_slippage = _opt_decimal(m.get("total_slippage"), FEE_QUANT)
                run.total_dividends = _opt_decimal(m.get("total_dividends"), CASH_QUANT)

                trade_models = [
                    BacktestTrade(
                        backtest_id=run.id,
                        instrument_id=tr.instrument_id,
                        lot_sequence=seq,
                        symbol=tr.symbol,
                        side=tr.side,
                        signal_date=tr.signal_date,
                        entry_date=tr.entry_date,
                        exit_date=tr.exit_date,
                        raw_entry_price=quantize_decimal(tr.raw_entry_price, PRICE_QUANT),
                        entry_price=quantize_decimal(tr.entry_price, PRICE_QUANT),
                        exit_price=_opt_decimal(tr.exit_price, PRICE_QUANT),
                        entry_quantity=tr.entry_quantity,
                        quantity=tr.quantity,
                        split_factor=quantize_decimal(tr.split_factor, _FACTOR_QUANT),
                        remaining_cost_basis=quantize_decimal(tr.remaining_cost_basis, CASH_QUANT),
                        pnl=_opt_decimal(tr.pnl, CASH_QUANT),
                        charges=quantize_decimal(tr.charges, FEE_QUANT),
                        slippage=quantize_decimal(tr.slippage, FEE_QUANT),
                        brokerage=quantize_decimal(tr.brokerage, FEE_QUANT),
                        stt=quantize_decimal(tr.stt, FEE_QUANT),
                        exchange_charges=quantize_decimal(tr.exchange_charges, FEE_QUANT),
                        sebi_fee=quantize_decimal(tr.sebi_fee, FEE_QUANT),
                        gst=quantize_decimal(tr.gst, FEE_QUANT),
                        stamp_duty=quantize_decimal(tr.stamp_duty, FEE_QUANT),
                        other_charges=quantize_decimal(tr.other_charges, FEE_QUANT),
                        holding_days=tr.holding_days,
                        exit_reason=tr.exit_reason,
                        signal_score=_finite_float_or_none(tr.signal_score),
                    )
                    for seq, tr in enumerate(sim_result.trades)
                ]
                eq_models = [
                    BacktestEquityPoint(
                        backtest_id=run.id,
                        trading_date=pt.trading_date,
                        portfolio_value=quantize_decimal(pt.portfolio_value, CASH_QUANT),
                        cash_balance=quantize_decimal(pt.cash_balance, CASH_QUANT),
                        settled_cash=quantize_decimal(pt.settled_cash, CASH_QUANT),
                        unsettled_cash=quantize_decimal(pt.unsettled_cash, CASH_QUANT),
                        dividend_receivable=quantize_decimal(pt.dividend_receivable, CASH_QUANT),
                        invested_value=quantize_decimal(pt.invested_value, CASH_QUANT),
                        benchmark_value=_opt_decimal(pt.benchmark_value, PRICE_QUANT),
                        drawdown=float(pt.drawdown),
                        daily_return=_finite_float_or_none(pt.daily_return),
                        gross_exposure_pct=float(pt.gross_exposure_pct),
                        turnover_inr=quantize_decimal(pt.turnover_inr, CASH_QUANT),
                        charges_inr=quantize_decimal(pt.charges_inr, FEE_QUANT),
                        slippage_inr=quantize_decimal(pt.slippage_inr, FEE_QUANT),
                        dividends_inr=quantize_decimal(pt.dividends_inr, CASH_QUANT),
                        positions=_json_safe(list(pt.positions)),
                    )
                    for pt in sim_result.equity_curve
                ]
                if trade_models:
                    db.add_all(trade_models)
                if eq_models:
                    db.add_all(eq_models)
                trades_cnt = len(trade_models)
                eq_cnt = len(eq_models)
            else:
                run.status = (
                    BacktestStatus.CANCELLED
                    if sim_result.status == RunStatus.CANCELLED
                    else BacktestStatus.FAILED
                )
                run.final_value = None
                run.metrics = None
                run.total_return = None
                run.cagr = None
                run.volatility = None
                run.sharpe_ratio = None
                run.sortino_ratio = None
                run.max_drawdown = None
                run.current_drawdown = None
                run.calmar_ratio = None
                run.var_95 = None
                run.var_99 = None
                run.cvar_95 = None
                run.beta_vs_nifty = None
                run.benchmark_return = None
                run.benchmark_cagr = None
                run.active_cagr_spread = None
                run.alpha = None
                run.win_rate = None
                run.profit_factor = None
                run.total_trades = None
                run.open_positions_count = None
                run.turnover = None
                run.cumulative_turnover = None
                run.exposure_pct = None
                run.avg_cash_pct = None
                run.total_charges = None
                run.total_slippage = None
                run.total_dividends = None
                run.error_message = (sim_result.error_message or "Backtest failed")[:1024]
                run.failure_details = (
                    _json_safe(sim_result.failure_details)
                    if sim_result.failure_details is not None
                    else None
                )

            db.add(
                AuditLog(
                    user_id=user_id,
                    action=(
                        "BACKTEST_COMPLETED"
                        if run.status == BacktestStatus.COMPLETED
                        else "BACKTEST_FAILED"
                    ),
                    entity_type="BacktestRun",
                    entity_id=str(run.id),
                    new_value={
                        "strategy_name": run.strategy_name,
                        "status": _status_str(run.status),
                        "start_date": run.start_date.isoformat(),
                        "end_date": run.end_date.isoformat(),
                        "reproducibility_hash": run.reproducibility_hash,
                        "provenance_tier": run.provenance_tier,
                    },
                )
            )
            await db.flush()
            await db.refresh(run)
            return _serialize_run_detail(
                run,
                trades_count=trades_cnt,
                equity_points_count=eq_cnt,
                idempotent_replay=False,
            )
        except (BacktestConflictError, BacktestValidationError, BacktestModeError):
            raise
        except SQLAlchemyError as exc:
            logger.error("Backtest persistence failed", error=str(exc), user_id=str(user_id))
            raise BacktestPersistenceError("Internal database error during backtest persistence") from exc

    async def list_backtests(
        self,
        db: AsyncSession,
        *,
        user_id: UUID,
        strategy_name: str | None = None,
        status: str | None = None,
        is_synthetic: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> BacktestListResponse:
        filters: list[Any] = [BacktestRun.user_id == user_id]
        if strategy_name is not None:
            filters.append(BacktestRun.strategy_name == strategy_name.strip().lower())
        if status is not None:
            filters.append(BacktestRun.status == BacktestStatus(status))
        if is_synthetic is not None:
            filters.append(BacktestRun.is_synthetic.is_(is_synthetic))

        try:
            total = int(
                (await db.execute(select(func.count(BacktestRun.id)).where(*filters))).scalar_one()
                or 0
            )
            rows = (
                await db.execute(
                    select(BacktestRun)
                    .where(*filters)
                    .order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars().all()
        except SQLAlchemyError as exc:
            logger.error("Failed to list backtest runs", error=str(exc))
            raise BacktestPersistenceError("Internal database error") from exc

        return BacktestListResponse(
            items=[_serialize_run_summary(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_backtest(
        self,
        db: AsyncSession,
        *,
        backtest_id: UUID,
        user_id: UUID,
    ) -> BacktestResponse:
        try:
            run = await self._get_owned_run_or_404(db, backtest_id=backtest_id, user_id=user_id)
            t_cnt, e_cnt = await self._count_children(db, backtest_id=run.id)
        except BacktestNotFoundError:
            raise
        except SQLAlchemyError as exc:
            logger.error("Failed to retrieve backtest", error=str(exc), backtest_id=str(backtest_id))
            raise BacktestPersistenceError("Internal database error") from exc
        return _serialize_run_detail(run, trades_count=t_cnt, equity_points_count=e_cnt)

    async def get_backtest_trades(
        self,
        db: AsyncSession,
        *,
        backtest_id: UUID,
        user_id: UUID,
        symbol: str | None = None,
        exit_reason: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> BacktestTradeListResponse:
        try:
            run = await self._get_owned_run_or_404(db, backtest_id=backtest_id, user_id=user_id)
            filters: list[Any] = [BacktestTrade.backtest_id == run.id]
            if symbol is not None:
                clean_sym = symbol.strip().upper()
                if not clean_sym:
                    raise BacktestValidationError("symbol filter must not be blank")
                filters.append(BacktestTrade.symbol == clean_sym)
            if exit_reason is not None:
                filters.append(BacktestTrade.exit_reason == exit_reason)

            total = int(
                (
                    await db.execute(select(func.count(BacktestTrade.id)).where(*filters))
                ).scalar_one()
                or 0
            )
            rows = (
                await db.execute(
                    select(BacktestTrade)
                    .where(*filters)
                    .order_by(BacktestTrade.lot_sequence.asc(), BacktestTrade.id.asc())
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars().all()
        except (BacktestNotFoundError, BacktestValidationError):
            raise
        except SQLAlchemyError as exc:
            logger.error("Failed to retrieve backtest trades", error=str(exc), backtest_id=str(backtest_id))
            raise BacktestPersistenceError("Internal database error") from exc

        return BacktestTradeListResponse(
            backtest_id=run.id,
            status=_status_str(run.status),
            items=[_serialize_trade(t) for t in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_backtest_equity_curve(
        self,
        db: AsyncSession,
        *,
        backtest_id: UUID,
        user_id: UUID,
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> BacktestEquityCurveListResponse:
        if start_date is not None and end_date is not None and start_date > end_date:
            raise BacktestValidationError("start_date cannot exceed end_date")

        try:
            run = await self._get_owned_run_or_404(db, backtest_id=backtest_id, user_id=user_id)
            filters: list[Any] = [BacktestEquityPoint.backtest_id == run.id]
            if start_date is not None:
                filters.append(BacktestEquityPoint.trading_date >= start_date)
            if end_date is not None:
                filters.append(BacktestEquityPoint.trading_date <= end_date)

            total = int(
                (
                    await db.execute(select(func.count(BacktestEquityPoint.id)).where(*filters))
                ).scalar_one()
                or 0
            )
            rows = (
                await db.execute(
                    select(BacktestEquityPoint)
                    .where(*filters)
                    .order_by(BacktestEquityPoint.trading_date.asc())
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars().all()
        except (BacktestNotFoundError, BacktestValidationError):
            raise
        except SQLAlchemyError as exc:
            logger.error(
                "Failed to retrieve backtest equity curve",
                error=str(exc),
                backtest_id=str(backtest_id),
            )
            raise BacktestPersistenceError("Internal database error") from exc

        return BacktestEquityCurveListResponse(
            backtest_id=run.id,
            status=_status_str(run.status),
            items=[_serialize_equity_point(pt) for pt in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_backtest_status(
        self,
        db: AsyncSession,
        *,
        backtest_id: UUID,
        user_id: UUID,
    ) -> BacktestStatusResponse:
        try:
            run = await self._get_owned_run_or_404(db, backtest_id=backtest_id, user_id=user_id)
        except BacktestNotFoundError:
            raise
        except SQLAlchemyError as exc:
            logger.error("Failed to retrieve backtest status", error=str(exc), backtest_id=str(backtest_id))
            raise BacktestPersistenceError("Internal database error") from exc

        st = _status_str(run.status)
        return BacktestStatusResponse(
            id=run.id,
            user_id=run.user_id,
            status=st,
            is_complete=(st == BacktestStatus.COMPLETED.value),
            trading_mode=TradingMode.PAPER.value,
            created_at=run.created_at,
            started_at=run.started_at,
            completed_at=run.completed_at,
            updated_at=run.updated_at,
            error_message=run.error_message,
            failure_details=dict(run.failure_details) if run.failure_details is not None else None,
            validation_report=dict(run.validation_report or {}),
            warnings=list(run.warnings or []),
            execution_assumptions=dict(run.execution_assumptions or {}),
            dataset_provenance=dict(run.dataset_provenance or {}),
            data_batch_ids=list(run.data_batch_ids or []),
            reproducibility_hash=run.reproducibility_hash,
            methodology_version=run.methodology_version,
            ca_methodology_version=run.ca_methodology_version,
            cost_model_version=run.cost_model_version,
            slippage_model_version=run.slippage_model_version,
            unconstrained_research=run.unconstrained_research,
            is_synthetic=run.is_synthetic,
            is_official_feed=run.is_official_feed,
            order_events=list(run.order_events or []),
            corporate_action_logs=list(run.corporate_action_logs or []),
            dividend_events=list(run.dividend_events or []),
        )

    async def delete_backtest(
        self,
        db: AsyncSession,
        *,
        backtest_id: UUID,
        user_id: UUID,
    ) -> BacktestDeleteResponse:
        try:
            run = await self._get_owned_run_or_404(db, backtest_id=backtest_id, user_id=user_id)
            db.add(
                AuditLog(
                    user_id=user_id,
                    action="BACKTEST_DELETED",
                    entity_type="BacktestRun",
                    entity_id=str(run.id),
                    old_value={
                        "strategy_name": run.strategy_name,
                        "status": _status_str(run.status),
                    },
                )
            )
            await db.delete(run)
            await db.flush()
        except BacktestNotFoundError:
            raise
        except SQLAlchemyError as exc:
            logger.error("Failed to delete backtest run", error=str(exc), backtest_id=str(backtest_id))
            raise BacktestPersistenceError("Internal database error") from exc
        return BacktestDeleteResponse(status="deleted", id=backtest_id)

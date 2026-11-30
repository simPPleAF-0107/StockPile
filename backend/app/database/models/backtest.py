"""
StockPile — Stage 1.3 Persistent Backtest ORM Models
(`BacktestStatus`, `BacktestRun`, `BacktestTrade`, `BacktestEquityPoint`)
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, UUIDPrimaryKeyMixin


class BacktestStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class BacktestRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "backtest_runs"
    __table_args__ = (
        Index("ix_backtest_runs_strategy", "strategy_name"),
        Index("ix_backtest_runs_user_created", "user_id", "created_at"),
        Index("ix_backtest_runs_user_status", "user_id", "status"),
        Index("ix_backtest_runs_repro_hash", "reproducibility_hash"),
        Index(
            "uq_backtest_runs_user_idempotency_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        CheckConstraint("start_date < end_date", name="ck_backtest_runs_date_order"),
        CheckConstraint("initial_capital > 0", name="ck_backtest_runs_initial_capital_pos"),
        CheckConstraint(
            "final_value IS NULL OR final_value >= 0",
            name="ck_backtest_runs_final_value_nonneg",
        ),
        CheckConstraint("settlement_lag_days >= 0", name="ck_backtest_runs_settlement_nonneg"),
        CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_backtest_runs_provenance_tier",
        ),
        CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_backtest_runs_no_synthetic_official",
        ),
        CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) "
            "AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_backtest_runs_tier_flags_consistent",
        ),
        CheckConstraint(
            "status <> 'FAILED' OR final_value IS NULL",
            name="ck_backtest_runs_failed_no_final_value",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    strategy_name: Mapped[str] = mapped_column(String(128), nullable=False)
    strategy_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    universe_spec: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    benchmark_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    initial_capital: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    final_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)

    status: Mapped[BacktestStatus | str] = mapped_column(
        SAEnum(BacktestStatus, name="backtest_status_enum", create_constraint=False),
        nullable=False,
        default=BacktestStatus.PENDING,
        server_default="PENDING",
    )

    # ── Methodology & Reproducibility Versions ───────────────
    methodology_version: Mapped[str] = mapped_column(String(64), nullable=False)
    ca_methodology_version: Mapped[str] = mapped_column(String(64), nullable=False)
    cost_model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    slippage_model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    cost_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    slippage_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    settlement_lag_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    enforce_risk_gates: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    unconstrained_research: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    risk_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    execution_assumptions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )

    # ── Data Provenance & Batch Tracking ─────────────────────
    provenance_tier: Mapped[str] = mapped_column(
        String(24), nullable=False, default="local_unverified", server_default="local_unverified"
    )
    is_official_feed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    dataset_provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    data_batch_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    reproducibility_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # ── Validation, Warnings & Failure State ─────────────────
    validation_report: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    failure_details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    order_events: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    corporate_action_logs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    dividend_events: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )

    # ── Performance & Risk Metrics (Nullable when unavailable) ──
    total_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    cagr: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility: Mapped[float | None] = mapped_column(Float, nullable=True)
    sharpe_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    sortino_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    calmar_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    var_95: Mapped[float | None] = mapped_column(Float, nullable=True)
    var_99: Mapped[float | None] = mapped_column(Float, nullable=True)
    cvar_95: Mapped[float | None] = mapped_column(Float, nullable=True)
    beta_vs_nifty: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    benchmark_cagr: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_cagr_spread: Mapped[float | None] = mapped_column(Float, nullable=True)
    alpha: Mapped[float | None] = mapped_column(Float, nullable=True)
    win_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_trades: Mapped[int | None] = mapped_column(Integer, nullable=True)
    open_positions_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    turnover: Mapped[float | None] = mapped_column(Float, nullable=True)
    cumulative_turnover: Mapped[float | None] = mapped_column(Float, nullable=True)
    exposure_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_cash_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_charges: Mapped[Decimal | None] = mapped_column(Numeric(16, 6), nullable=True)
    total_slippage: Mapped[Decimal | None] = mapped_column(Numeric(16, 6), nullable=True)
    total_dividends: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # ── Timestamps ───────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # ── Relationships ───────────────────────────────────────
    user = relationship("User", back_populates="backtest_runs")
    trades = relationship(
        "BacktestTrade", back_populates="backtest_run", lazy="noload", cascade="all, delete-orphan"
    )
    equity_points = relationship(
        "BacktestEquityPoint",
        back_populates="backtest_run",
        lazy="noload",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<BacktestRun id={self.id!s} user={self.user_id!s} "
            f"strategy={self.strategy_name!r} status={self.status!r}>"
        )


class BacktestTrade(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "backtest_trades"
    __table_args__ = (
        Index("ix_backtest_trades_run", "backtest_id"),
        UniqueConstraint("backtest_id", "lot_sequence", name="uq_backtest_trades_run_seq"),
        Index("ix_backtest_trades_instrument_entry", "instrument_id", "entry_date"),
        CheckConstraint("side IN ('BUY', 'SELL')", name="ck_backtest_trades_side"),
        CheckConstraint("signal_date <= entry_date", name="ck_backtest_trades_signal_before_entry"),
        CheckConstraint(
            "exit_date IS NULL OR exit_date >= entry_date",
            name="ck_backtest_trades_exit_after_entry",
        ),
        CheckConstraint(
            "entry_price > 0 AND raw_entry_price > 0",
            name="ck_backtest_trades_entry_px_pos",
        ),
        CheckConstraint(
            "exit_price IS NULL OR exit_price > 0",
            name="ck_backtest_trades_exit_px_pos",
        ),
        CheckConstraint(
            "quantity > 0 AND entry_quantity > 0",
            name="ck_backtest_trades_qty_pos",
        ),
        CheckConstraint("split_factor > 0", name="ck_backtest_trades_split_factor_pos"),
        CheckConstraint(
            "exit_reason IN ('SIGNAL', 'STOP_LOSS', 'REBALANCE', 'FORCED_DELISTING', 'OPEN_AT_END')",
            name="ck_backtest_trades_exit_reason",
        ),
        CheckConstraint(
            "(exit_reason = 'OPEN_AT_END' AND exit_date IS NULL AND exit_price IS NULL "
            "AND pnl IS NULL AND holding_days IS NULL) OR "
            "(exit_reason <> 'OPEN_AT_END' AND exit_date IS NOT NULL AND exit_price IS NOT NULL "
            "AND pnl IS NOT NULL AND holding_days IS NOT NULL)",
            name="ck_backtest_trades_open_vs_closed_nulls",
        ),
    )

    backtest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    lot_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    signal_date: Mapped[date] = mapped_column(Date, nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    exit_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    raw_entry_price: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    entry_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    split_factor: Mapped[Decimal] = mapped_column(
        Numeric(16, 8), nullable=False, default=Decimal("1"), server_default="1"
    )
    remaining_cost_basis: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    pnl: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    charges: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    slippage: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    brokerage: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    stt: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    exchange_charges: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    sebi_fee: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    gst: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    stamp_duty: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    other_charges: Mapped[Decimal] = mapped_column(
        Numeric(16, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    holding_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exit_reason: Mapped[str] = mapped_column(String(32), nullable=False)
    signal_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # ── Relationships ───────────────────────────────────────
    backtest_run = relationship("BacktestRun", back_populates="trades")

    def __repr__(self) -> str:
        return (
            f"<BacktestTrade backtest={self.backtest_id!s} seq={self.lot_sequence} "
            f"instrument={self.instrument_id} exit={self.exit_reason!r} pnl={self.pnl}>"
        )


class BacktestEquityPoint(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "backtest_equity_points"
    __table_args__ = (
        UniqueConstraint("backtest_id", "trading_date", name="uq_backtest_equity_points_run_date"),
        Index("ix_backtest_equity_points_run_date", "backtest_id", "trading_date"),
        CheckConstraint(
            "portfolio_value >= 0 AND cash_balance >= 0 AND settled_cash >= 0 "
            "AND unsettled_cash >= 0 AND dividend_receivable >= 0 AND invested_value >= 0",
            name="ck_backtest_equity_points_balances_nonneg",
        ),
        CheckConstraint(
            "turnover_inr >= 0 AND charges_inr >= 0 AND slippage_inr >= 0 AND dividends_inr >= 0",
            name="ck_backtest_equity_points_flows_nonneg",
        ),
        CheckConstraint(
            "benchmark_value IS NULL OR benchmark_value > 0",
            name="ck_backtest_equity_points_benchmark_pos",
        ),
    )

    backtest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False
    )
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    portfolio_value: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    cash_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    settled_cash: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    unsettled_cash: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    dividend_receivable: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    invested_value: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    benchmark_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    drawdown: Mapped[float] = mapped_column(Float, nullable=False)
    daily_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_exposure_pct: Mapped[float] = mapped_column(Float, nullable=False)
    turnover_inr: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    charges_inr: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)
    slippage_inr: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)
    dividends_inr: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    positions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )

    # ── Relationships ───────────────────────────────────────
    backtest_run = relationship("BacktestRun", back_populates="equity_points")

    def __repr__(self) -> str:
        return (
            f"<BacktestEquityPoint backtest={self.backtest_id!s} "
            f"date={self.trading_date} nav={self.portfolio_value}>"
        )

"""
ArthNex AI — Backtest ORM Models (BacktestRun, BacktestTrade)
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, UUIDPrimaryKeyMixin

import uuid


class BacktestRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "backtest_runs"
    __table_args__ = (Index("ix_backtest_runs_strategy", "strategy_name"),)

    strategy_name: Mapped[str] = mapped_column(String(128), nullable=False)
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    initial_capital: Mapped[float] = mapped_column(Numeric(20, 2), nullable=False)
    final_value: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)

    # ── Performance Metrics ──────────────────────────────────
    cagr: Mapped[float | None] = mapped_column(Float, nullable=True)
    sharpe_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    sortino_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    win_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    profit_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_trades: Mapped[int | None] = mapped_column(Integer, nullable=True)
    benchmark_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    alpha: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # ── Relationships ───────────────────────────────────────
    trades = relationship(
        "BacktestTrade", back_populates="backtest_run", lazy="noload", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<BacktestRun id={self.id!s} strategy={self.strategy_name!r} "
            f"sharpe={self.sharpe_ratio}>"
        )


class BacktestTrade(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "backtest_trades"
    __table_args__ = (Index("ix_backtest_trades_run", "backtest_id"),)

    backtest_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("backtest_runs.id", ondelete="CASCADE"), nullable=False
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    exit_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    entry_price: Mapped[float] = mapped_column(Numeric(16, 4), nullable=False)
    exit_price: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    pnl: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    charges: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)

    # ── Relationships ───────────────────────────────────────
    backtest_run = relationship("BacktestRun", back_populates="trades")

    def __repr__(self) -> str:
        return (
            f"<BacktestTrade backtest={self.backtest_id!s} "
            f"instrument={self.instrument_id} pnl={self.pnl}>"
        )

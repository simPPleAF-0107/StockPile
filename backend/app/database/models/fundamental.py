"""
ArthNex AI — Fundamental Data ORM Models
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin


class Fundamental(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "fundamentals"
    __table_args__ = (
        Index(
            "ix_fundamentals_instrument_period",
            "instrument_id",
            "fiscal_year",
            "fiscal_quarter",
            unique=True,
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False)
    fiscal_quarter: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── Income Statement ────────────────────────────────────
    revenue: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    operating_profit: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    net_profit: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    eps: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)

    # ── Balance Sheet / Returns ─────────────────────────────
    book_value: Mapped[float | None] = mapped_column(Numeric(16, 4), nullable=True)
    roe: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    roce: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    debt_to_equity: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    operating_margin: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    free_cash_flow: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)

    # ── Shareholding ────────────────────────────────────────
    promoter_holding_pct: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    promoter_pledge_pct: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)

    # ── Valuation ───────────────────────────────────────────
    dividend_yield: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    pe_ratio: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    pb_ratio: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    ev_ebitda: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    current_ratio: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    interest_coverage: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)

    # ── Meta ────────────────────────────────────────────────
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # ── Relationships ───────────────────────────────────────
    instrument = relationship("Instrument", back_populates="fundamentals")

    def __repr__(self) -> str:
        return (
            f"<Fundamental instrument_id={self.instrument_id} "
            f"FY={self.fiscal_year} Q={self.fiscal_quarter}>"
        )


class QuarterlyResult(BigIntPrimaryKeyMixin, Base):
    """Tracks quarterly financial results for detailed quarterly trending."""
    __tablename__ = "quarterly_results"
    __table_args__ = (
        Index(
            "ix_quarterly_results_instrument_period",
            "instrument_id",
            "fiscal_year",
            "fiscal_quarter",
            unique=True,
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False)
    fiscal_quarter: Mapped[int] = mapped_column(Integer, nullable=False)
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    revenue: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    operating_profit: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    net_profit: Mapped[float | None] = mapped_column(Numeric(20, 2), nullable=True)
    eps: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    operating_margin: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)

    revenue_growth_yoy: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)
    profit_growth_yoy: Mapped[float | None] = mapped_column(Numeric(8, 4), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<QuarterlyResult instrument_id={self.instrument_id} "
            f"FY={self.fiscal_year} Q={self.fiscal_quarter}>"
        )

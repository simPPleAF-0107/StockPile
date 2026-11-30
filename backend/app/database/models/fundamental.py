"""
StockPile — Fundamental Data ORM Models
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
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
            "ix_fundamentals_instrument_period_rev",
            "instrument_id",
            "fiscal_year",
            "fiscal_quarter",
            "filing_revision",
            "is_consolidated",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_fundamentals_instrument_published", "instrument_id", "published_at"),
        CheckConstraint("filing_revision >= 1", name="ck_fundamentals_filing_revision_pos"),
        CheckConstraint(
            "NOT (filing_revision = 1 AND is_restated)",
            name="ck_fundamentals_rev1_not_restated",
        ),
        CheckConstraint(
            "fiscal_quarter IS NULL OR (fiscal_quarter >= 1 AND fiscal_quarter <= 4)",
            name="ck_fundamentals_quarter_range",
        ),
        CheckConstraint(
            "published_at IS NULL OR CAST(published_at AT TIME ZONE 'Asia/Kolkata' AS DATE) >= period_end_date",
            name="ck_fundamentals_published_after_period_end",
        ),
        CheckConstraint(
            "total_assets IS NULL OR total_assets >= 0",
            name="ck_fundamentals_total_assets_nonneg",
        ),
        CheckConstraint(
            "current_assets IS NULL OR current_assets >= 0",
            name="ck_fundamentals_current_assets_nonneg",
        ),
        CheckConstraint(
            "current_liabilities IS NULL OR current_liabilities >= 0",
            name="ck_fundamentals_current_liab_nonneg",
        ),
        CheckConstraint(
            "long_term_debt IS NULL OR long_term_debt >= 0",
            name="ck_fundamentals_lt_debt_nonneg",
        ),
        CheckConstraint(
            "total_liabilities IS NULL OR total_liabilities >= 0",
            name="ck_fundamentals_total_liab_nonneg",
        ),
        CheckConstraint(
            "shares_outstanding IS NULL OR shares_outstanding > 0",
            name="ck_fundamentals_shares_pos",
        ),
        CheckConstraint(
            "promoter_holding_pct IS NULL OR (promoter_holding_pct >= 0 AND promoter_holding_pct <= 100)",
            name="ck_fundamentals_promoter_hold_range",
        ),
        CheckConstraint(
            "promoter_pledge_pct IS NULL OR (promoter_pledge_pct >= 0 AND promoter_pledge_pct <= 100)",
            name="ck_fundamentals_promoter_pledge_range",
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False)
    fiscal_quarter: Mapped[int | None] = mapped_column(Integer, nullable=True)
    filing_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    is_consolidated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    is_restated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── Income Statement ────────────────────────────────────
    revenue: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    gross_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    operating_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    net_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    eps: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)

    # ── Balance Sheet & Cash Flow Statements ────────────────
    total_assets: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    current_assets: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    current_liabilities: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    long_term_debt: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    total_liabilities: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    retained_earnings: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    operating_cash_flow: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    shares_outstanding: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)

    # ── Balance Sheet / Returns ─────────────────────────────
    book_value: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    roe: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    roce: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    debt_to_equity: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    operating_margin: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    free_cash_flow: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)

    # ── Shareholding ────────────────────────────────────────
    promoter_holding_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    promoter_pledge_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)

    # ── Valuation ───────────────────────────────────────────
    dividend_yield: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    pe_ratio: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    pb_ratio: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    ev_ebitda: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    current_ratio: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    interest_coverage: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)

    # ── Meta & Provenance ───────────────────────────────────
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # ── Relationships ───────────────────────────────────────
    instrument = relationship("Instrument", back_populates="fundamentals")

    def __repr__(self) -> str:
        return (
            f"<Fundamental instrument_id={self.instrument_id} "
            f"FY={self.fiscal_year} Q={self.fiscal_quarter} "
            f"rev={self.filing_revision} consol={self.is_consolidated}>"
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

    revenue: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    operating_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    net_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    eps: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    operating_margin: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)

    revenue_growth_yoy: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    profit_growth_yoy: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<QuarterlyResult instrument_id={self.instrument_id} "
            f"FY={self.fiscal_year} Q={self.fiscal_quarter}>"
        )

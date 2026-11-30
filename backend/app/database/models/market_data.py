"""
ArthNex AI — Market Data ORM Models (MarketPrice, DailyReturn, MarketIndex)
"""
from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any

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
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, UUIDPrimaryKeyMixin


class MarketPrice(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "market_prices"
    __table_args__ = (
        Index("ix_market_prices_instrument_date", "instrument_id", "trading_date", unique=True),
        Index("ix_market_prices_date", "trading_date"),
        CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0",
            name="ck_market_prices_positive_ohlc",
        ),
        CheckConstraint(
            "high >= low AND high >= open AND high >= close AND low <= open AND low <= close",
            name="ck_market_prices_ohlc_envelope",
        ),
        CheckConstraint("volume >= 0", name="ck_market_prices_volume_nonneg"),
        CheckConstraint(
            "turnover_inr IS NULL OR turnover_inr >= 0",
            name="ck_market_prices_turnover_nonneg",
        ),
        CheckConstraint(
            "deliverable_pct IS NULL OR (deliverable_pct >= 0 AND deliverable_pct <= 100)",
            name="ck_market_prices_deliverable_pct_range",
        ),
        CheckConstraint(
            "upper_circuit IS NULL OR upper_circuit > 0",
            name="ck_market_prices_upper_circuit_pos",
        ),
        CheckConstraint(
            "lower_circuit IS NULL OR lower_circuit > 0",
            name="ck_market_prices_lower_circuit_pos",
        ),
        CheckConstraint(
            "upper_circuit IS NULL OR lower_circuit IS NULL OR upper_circuit >= lower_circuit",
            name="ck_market_prices_circuit_order",
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    adjusted_close: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    turnover_inr: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    deliverable_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    upper_circuit: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    lower_circuit: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    is_suspended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationships ───────────────────────────────────────
    instrument = relationship("Instrument", back_populates="market_prices")

    def __repr__(self) -> str:
        return (
            f"<MarketPrice instrument_id={self.instrument_id} "
            f"date={self.trading_date} close={self.close}>"
        )


class DailyReturn(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "daily_returns"
    __table_args__ = (
        Index("ix_daily_returns_instrument_date", "instrument_id", "date", unique=True),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    return_1d: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    return_5d: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    return_20d: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    return_60d: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<DailyReturn instrument_id={self.instrument_id} "
            f"date={self.date} 1d={self.return_1d}>"
        )


class MarketIndex(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "market_indices"
    __table_args__ = (
        Index("ix_market_indices_name_date", "name", "date", unique=True),
        CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0 "
            "AND high >= low AND high >= open AND high >= close "
            "AND low <= open AND low <= close",
            name="ck_market_indices_valid_ohlc",
        ),
        CheckConstraint(
            "volume IS NULL OR volume >= 0",
            name="ck_market_indices_volume_nonneg",
        ),
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<MarketIndex name={self.name!r} date={self.date} close={self.close}>"


class IngestionBatch(UUIDPrimaryKeyMixin, Base):
    """Tracks immutable historical ingestion provenance and deterministic SHA-256 idempotency."""

    __tablename__ = "ingestion_batches"
    __table_args__ = (
        UniqueConstraint(
            "dataset_type",
            "source",
            "checksum_sha256",
            name="uq_ingestion_batches_identity",
        ),
        Index("ix_ingestion_batches_dataset_started", "dataset_type", "started_at"),
        Index("ix_ingestion_batches_source", "source"),
        CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_ingestion_batches_provenance_tier",
        ),
        CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_ingestion_batches_no_synthetic_official",
        ),
        CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) "
            "AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_ingestion_batches_tier_flags_consistent",
        ),
        CheckConstraint(
            "checksum_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_ingestion_batches_sha256_hex",
        ),
        CheckConstraint(
            "rows_total >= 0 AND rows_inserted >= 0 AND rows_skipped >= 0 AND rows_rejected >= 0",
            name="ck_ingestion_batches_counts_nonneg",
        ),
    )

    dataset_type: Mapped[str] = mapped_column(String(48), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance_tier: Mapped[str] = mapped_column(
        String(24), nullable=False, default="local_unverified", server_default="local_unverified"
    )
    is_official_feed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rows_total: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rows_inserted: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rows_skipped: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rows_rejected: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="COMPLETED", server_default="COMPLETED"
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    batch_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )

    def __repr__(self) -> str:
        return (
            f"<IngestionBatch id={self.id!s} dataset={self.dataset_type!r} "
            f"source={self.source!r} tier={self.provenance_tier!r}>"
        )


class CorporateActionType(str, enum.Enum):
    SPLIT = "SPLIT"
    BONUS = "BONUS"
    DIVIDEND = "DIVIDEND"
    RIGHTS = "RIGHTS"
    MERGER = "MERGER"
    SYMBOL_CHANGE = "SYMBOL_CHANGE"


class CorporateAction(BigIntPrimaryKeyMixin, Base):
    """Stores verified corporate actions with exact Decimal ratios and cash amounts."""

    __tablename__ = "corporate_actions"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "action_type",
            "ex_date",
            name="uq_corporate_actions_identity",
        ),
        Index("ix_corporate_actions_instrument_ex_date", "instrument_id", "ex_date"),
        Index("ix_corporate_actions_ex_date", "ex_date"),
        CheckConstraint(
            "record_date IS NULL OR record_date >= ex_date",
            name="ck_corporate_actions_record_after_ex",
        ),
        CheckConstraint(
            "(ratio_numerator IS NULL) = (ratio_denominator IS NULL)",
            name="ck_corporate_actions_ratio_pair",
        ),
        CheckConstraint(
            "ratio_numerator IS NULL OR ratio_numerator > 0",
            name="ck_corporate_actions_ratio_num_pos",
        ),
        CheckConstraint(
            "ratio_denominator IS NULL OR ratio_denominator > 0",
            name="ck_corporate_actions_ratio_den_pos",
        ),
        CheckConstraint(
            "cash_amount IS NULL OR cash_amount >= 0",
            name="ck_corporate_actions_cash_nonneg",
        ),
        CheckConstraint(
            "(action_type <> 'DIVIDEND') OR "
            "(cash_amount IS NOT NULL AND cash_amount > 0 AND ratio_numerator IS NULL AND ratio_denominator IS NULL)",
            name="ck_corporate_actions_dividend_shape",
        ),
        CheckConstraint(
            "(action_type NOT IN ('SPLIT', 'BONUS')) OR "
            "(ratio_numerator IS NOT NULL AND ratio_denominator IS NOT NULL AND cash_amount IS NULL)",
            name="ck_corporate_actions_split_bonus_shape",
        ),
        CheckConstraint(
            "(action_type <> 'RIGHTS') OR "
            "(ratio_numerator IS NOT NULL AND ratio_denominator IS NOT NULL)",
            name="ck_corporate_actions_rights_shape",
        ),
        CheckConstraint(
            "(action_type <> 'SYMBOL_CHANGE') OR "
            "(ratio_numerator IS NULL AND ratio_denominator IS NULL AND cash_amount IS NULL AND notes IS NOT NULL)",
            name="ck_corporate_actions_symbol_change_shape",
        ),
        CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_corporate_actions_provenance_tier",
        ),
        CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_corporate_actions_no_synthetic_official",
        ),
        CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) "
            "AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_corporate_actions_tier_flags_consistent",
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    action_type: Mapped[CorporateActionType] = mapped_column(
        SAEnum(CorporateActionType, name="corporate_action_type_enum", create_constraint=False),
        nullable=False,
    )
    ex_date: Mapped[date] = mapped_column(Date, nullable=False)
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ratio_numerator: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    ratio_denominator: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    cash_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance_tier: Mapped[str] = mapped_column(
        String(24), nullable=False, default="local_unverified", server_default="local_unverified"
    )
    is_official_feed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    instrument = relationship("Instrument", back_populates="corporate_actions")

    def __repr__(self) -> str:
        return (
            f"<CorporateAction instrument_id={self.instrument_id} "
            f"type={self.action_type!r} ex_date={self.ex_date}>"
        )


class MarketCapHistory(BigIntPrimaryKeyMixin, Base):
    """Stores strict point-in-time historical shares outstanding and INR market capitalization."""

    __tablename__ = "market_cap_history"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "trading_date",
            name="uq_market_cap_history_instrument_date",
        ),
        Index("ix_market_cap_history_date", "trading_date"),
        CheckConstraint(
            "shares_outstanding > 0",
            name="ck_market_cap_history_shares_pos",
        ),
        CheckConstraint(
            "market_cap_inr > 0",
            name="ck_market_cap_history_mcap_pos",
        ),
        CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_market_cap_history_provenance_tier",
        ),
        CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_market_cap_history_no_synthetic_official",
        ),
        CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) "
            "AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_market_cap_history_tier_flags_consistent",
        ),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    trading_date: Mapped[date] = mapped_column(Date, nullable=False)
    shares_outstanding: Mapped[int] = mapped_column(BigInteger, nullable=False)
    market_cap_inr: Mapped[Decimal] = mapped_column(Numeric(22, 2), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance_tier: Mapped[str] = mapped_column(
        String(24), nullable=False, default="local_unverified", server_default="local_unverified"
    )
    is_official_feed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    instrument = relationship("Instrument", back_populates="market_cap_history")

    def __repr__(self) -> str:
        return (
            f"<MarketCapHistory instrument_id={self.instrument_id} "
            f"date={self.trading_date} mcap={self.market_cap_inr}>"
        )

"""
ArthNex AI — Trading ORM Models (TradeProposal, PaperOrder, Trade)
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigIntPrimaryKeyMixin, UUIDPrimaryKeyMixin


class Side(str, enum.Enum):
    BUY = "BUY"
    SELL = "SELL"


class ProposalStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    EXECUTED = "EXECUTED"


class OrderStatus(str, enum.Enum):
    OPEN = "OPEN"
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"
    CANCELLED = "CANCELLED"


class TradeProposal(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "trade_proposals"
    __table_args__ = (
        Index("ix_trade_proposals_portfolio", "portfolio_id", "status"),
        Index("ix_trade_proposals_instrument", "instrument_id"),
        Index(
            "uq_trade_proposals_portfolio_idempotency_key",
            "portfolio_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        CheckConstraint("quantity > 0", name="ck_trade_proposals_quantity_pos"),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(
        SAEnum(Side, name="side_enum", create_constraint=False), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    stop_loss: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    composite_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    rationale: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        SAEnum(ProposalStatus, name="proposal_status_enum", create_constraint=False),
        default=ProposalStatus.PENDING,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # ── Relationships ───────────────────────────────────────
    portfolio = relationship("Portfolio", back_populates="trade_proposals")
    orders = relationship("PaperOrder", back_populates="proposal", lazy="selectin", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return (
            f"<TradeProposal id={self.id!s} side={self.side!r} "
            f"status={self.status!r} qty={self.quantity}>"
        )


class PaperOrder(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "paper_orders"
    __table_args__ = (
        Index("ix_paper_orders_proposal", "proposal_id", unique=True),
        Index("ix_paper_orders_portfolio", "portfolio_id"),
        Index(
            "uq_paper_orders_proposal_idempotency_key",
            "proposal_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "uq_paper_orders_portfolio_idempotency_key",
            "portfolio_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trade_proposals.id", ondelete="CASCADE"), nullable=False
    )
    side: Mapped[str] = mapped_column(
        SAEnum(Side, name="side_enum", create_constraint=False), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    order_price: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    fill_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 4), nullable=True)
    fill_quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        SAEnum(OrderStatus, name="order_status_enum", create_constraint=False),
        default=OrderStatus.OPEN,
    )
    charges: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    execution_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── Relationships ───────────────────────────────────────
    proposal = relationship("TradeProposal", back_populates="orders")
    trades = relationship("Trade", back_populates="order", lazy="selectin", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return (
            f"<PaperOrder id={self.id} side={self.side!r} "
            f"qty={self.quantity} status={self.status!r}>"
        )


class Trade(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "trades"
    __table_args__ = (
        Index("ix_trades_order", "order_id", unique=True),
        CheckConstraint("quantity > 0", name="ck_trades_quantity_pos"),
    )

    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("paper_orders.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    fill_price: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)

    # ── Indian market charges (6-decimal precision preserved) ─
    brokerage: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    stt: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    exchange_charges: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    sebi_fee: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    gst: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    stamp_duty: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    total_charges: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0"))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # ── Relationships ───────────────────────────────────────
    order = relationship("PaperOrder", back_populates="trades")

    def __repr__(self) -> str:
        return (
            f"<Trade order_id={self.order_id} qty={self.quantity} "
            f"price={self.fill_price} net={self.net_amount}>"
        )

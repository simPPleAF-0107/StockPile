"""
ArthNex AI — ML Prediction & Model Registry ORM Models
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, BigIntPrimaryKeyMixin, UUIDPrimaryKeyMixin

import uuid


class MLPrediction(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "ml_predictions"
    __table_args__ = (
        Index("ix_ml_predictions_instrument_date", "instrument_id", "prediction_date"),
        Index("ix_ml_predictions_model", "model_name", "prediction_date"),
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    prediction_date: Mapped[date] = mapped_column(Date, nullable=False)
    horizon_sessions: Mapped[int] = mapped_column(Integer, nullable=False)
    outperformance_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    prediction_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    feature_importances: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<MLPrediction instrument_id={self.instrument_id} "
            f"model={self.model_name!r} date={self.prediction_date}>"
        )


class ModelRegistry(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "model_registry"
    __table_args__ = (
        Index("ix_model_registry_name_version", "model_name", "version", unique=True),
    )

    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    features_schema: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    training_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    training_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    validation_metrics: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    artifact_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<ModelRegistry name={self.model_name!r} "
            f"version={self.version!r} active={self.is_active}>"
        )

"""
ArthNex AI — Application Configuration
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TradingMode(str, Enum):
    PAPER = "PAPER"
    LIVE = "LIVE"  # Reserved for future use — requires regulatory compliance


class Environment(str, Enum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Central configuration loaded from environment variables / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────
    app_name: str = "ArthNex AI"
    app_env: Environment = Environment.DEVELOPMENT
    debug: bool = True
    secret_key: str = "change-me-to-a-random-64-char-string"
    api_prefix: str = "/api/v1"

    # ── Database ─────────────────────────────────────────────
    database_url: str = (
        "postgresql+asyncpg://arthnex:arthnex_dev@localhost:5432/arthnex_db"
    )
    database_url_sync: str = (
        "postgresql://arthnex:arthnex_dev@localhost:5432/arthnex_db"
    )

    # ── Authentication ───────────────────────────────────────
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    jwt_algorithm: str = "HS256"

    # ── Trading ──────────────────────────────────────────────
    trading_mode: TradingMode = TradingMode.PAPER
    initial_capital: float = 5000.00
    currency: str = "INR"

    # ── Risk Limits ──────────────────────────────────────────
    max_risk_per_position_pct: float = 0.5
    max_single_stock_pct: float = 20.0
    max_sector_exposure_pct: float = 35.0
    max_portfolio_drawdown_pct: float = 5.0
    min_cash_reserve_pct: float = 10.0
    leverage_enabled: bool = False
    short_selling_enabled: bool = False

    # ── Data Providers ───────────────────────────────────────
    yfinance_enabled: bool = True
    kite_api_key: Optional[str] = None
    kite_api_secret: Optional[str] = None
    kite_access_token: Optional[str] = None

    # ── ML ───────────────────────────────────────────────────
    ml_prediction_horizon: int = 20
    ml_min_outperformance_threshold: float = 0.005
    ml_model_dir: str = "ml/artifacts"

    # ── AI Assistant ─────────────────────────────────────────
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    # ── Scheduler ────────────────────────────────────────────
    market_open_time: str = "09:15"
    market_close_time: str = "15:30"
    market_timezone: str = "Asia/Kolkata"
    scanner_run_time: str = "18:00"

    # ── Logging ──────────────────────────────────────────────
    log_level: str = "INFO"
    log_format: str = "json"

    @field_validator("trading_mode")
    @classmethod
    def prevent_live_in_mvp(cls, v: TradingMode) -> TradingMode:
        if v == TradingMode.LIVE:
            raise ValueError(
                "LIVE trading is disabled in the MVP. "
                "Complete regulatory requirements before enabling."
            )
        return v

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parent.parent


settings = Settings()

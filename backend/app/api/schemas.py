"""
ArthNex AI — Pydantic API Schemas
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


# ═══════════════════════════════════════════════════════════════════
# Auth
# ═══════════════════════════════════════════════════════════════════

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"

class RefreshRequest(BaseModel):
    refresh_token: str

class UserResponse(BaseModel):
    id: UUID
    email: str
    is_active: bool
    created_at: datetime
    model_config = {"from_attributes": True}


# ═══════════════════════════════════════════════════════════════════
# Instruments
# ═══════════════════════════════════════════════════════════════════

class InstrumentSummary(BaseModel):
    id: int
    isin: str
    company_name: str
    sector: Optional[str] = None
    industry: Optional[str] = None
    market_cap_category: Optional[str] = None
    model_config = {"from_attributes": True}

class InstrumentDetail(InstrumentSummary):
    active: bool = True
    exchanges: list[dict] = []

class InstrumentSearch(BaseModel):
    query: str = ""
    exchange: Optional[str] = None
    sector: Optional[str] = None
    limit: int = Field(default=50, le=500)
    offset: int = 0


# ═══════════════════════════════════════════════════════════════════
# Market Data
# ═══════════════════════════════════════════════════════════════════

class MarketOverview(BaseModel):
    nifty_50: Optional[dict] = None
    sensex: Optional[dict] = None
    market_status: dict = {}
    regime: Optional[str] = None
    timestamp: datetime

class PriceBar(BaseModel):
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    adjusted_close: Optional[float] = None

class HistoryRequest(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    interval: str = "1d"


# ═══════════════════════════════════════════════════════════════════
# Analysis
# ═══════════════════════════════════════════════════════════════════

class ScoreBreakdown(BaseModel):
    fundamental_score: Optional[float] = None
    technical_score: Optional[float] = None
    ml_score: Optional[float] = None
    sentiment_score: Optional[float] = None
    quality_score: Optional[float] = None
    composite_score: float = 0.0

class AnalysisResponse(BaseModel):
    instrument_id: int
    symbol: str
    analysis_date: date
    scores: ScoreBreakdown
    decision: str
    evidence: list[str] = []
    risk_warnings: list[str] = []
    data_quality: dict = {}
    prediction: Optional[dict] = None

class CompareRequest(BaseModel):
    instrument_ids: list[int] = Field(min_length=2, max_length=5)


# ═══════════════════════════════════════════════════════════════════
# Scanner
# ═══════════════════════════════════════════════════════════════════

class ScannerRequest(BaseModel):
    exchange: Optional[str] = None
    sectors: list[str] = []
    market_cap: Optional[str] = None
    min_composite_score: float = 0
    min_fundamental_score: float = 0
    min_technical_score: float = 0
    rsi_min: Optional[float] = None
    rsi_max: Optional[float] = None
    trend: Optional[str] = None
    volume_filter: Optional[str] = None
    sort_by: str = "composite_score"
    limit: int = Field(default=50, le=200)
    offset: int = 0

class ScannerResult(BaseModel):
    instrument: InstrumentSummary
    scores: ScoreBreakdown
    decision: str
    trend: Optional[str] = None
    rsi: Optional[float] = None
    relative_volume: Optional[float] = None


# ═══════════════════════════════════════════════════════════════════
# Portfolio
# ═══════════════════════════════════════════════════════════════════

class PortfolioCreate(BaseModel):
    name: str = Field(max_length=128)
    initial_capital: float = Field(gt=0)

class PortfolioResponse(BaseModel):
    id: UUID
    name: str
    initial_capital: float
    cash_balance: float
    trading_mode: str
    created_at: datetime
    total_value: Optional[float] = None
    total_return_pct: Optional[float] = None
    model_config = {"from_attributes": True}

class HoldingResponse(BaseModel):
    instrument_id: int
    symbol: Optional[str] = None
    company_name: Optional[str] = None
    quantity: int
    average_price: float
    current_price: Optional[float] = None
    current_value: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    unrealized_pnl_pct: Optional[float] = None
    allocation_pct: Optional[float] = None


# ═══════════════════════════════════════════════════════════════════
# Risk
# ═══════════════════════════════════════════════════════════════════

class RiskReport(BaseModel):
    portfolio_value: float = 0
    cash: float = 0
    portfolio_volatility: Optional[float] = None
    var_95: Optional[float] = None
    var_99: Optional[float] = None
    cvar_95: Optional[float] = None
    max_drawdown: float = 0
    current_drawdown: float = 0
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    beta_vs_nifty: Optional[float] = None
    sector_exposure: dict = {}
    concentration: dict = {}
    risk_warnings: list[str] = []

class StressTestRequest(BaseModel):
    nifty_drop_pct: float = Field(default=-10.0, le=0, ge=-50)


# ═══════════════════════════════════════════════════════════════════
# Trade Proposals
# ═══════════════════════════════════════════════════════════════════

class ProposalCreate(BaseModel):
    instrument_id: int
    side: str = Field(pattern="^(BUY|SELL)$")
    quantity: int = Field(gt=0)
    entry_price: float = Field(gt=0)
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    strategy_name: str = "manual"

class ProposalResponse(BaseModel):
    id: UUID
    instrument_id: int
    symbol: Optional[str] = None
    side: str
    quantity: int
    entry_price: float
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    composite_score: Optional[float] = None
    rationale: Optional[dict] = None
    status: str
    expires_at: Optional[datetime] = None
    created_at: datetime
    model_config = {"from_attributes": True}

class RejectRequest(BaseModel):
    reason: str = "Manual rejection"


# ═══════════════════════════════════════════════════════════════════
# Backtesting
# ═══════════════════════════════════════════════════════════════════

class BacktestCreate(BaseModel):
    strategy_name: str
    start_date: date
    end_date: date
    initial_capital: float = 5000.0
    parameters: dict = {}

class BacktestResponse(BaseModel):
    id: UUID
    strategy_name: str
    start_date: date
    end_date: date
    initial_capital: float
    final_value: Optional[float] = None
    cagr: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    max_drawdown: Optional[float] = None
    win_rate: Optional[float] = None
    profit_factor: Optional[float] = None
    total_trades: int = 0
    benchmark_return: Optional[float] = None
    alpha: Optional[float] = None
    model_config = {"from_attributes": True}


# ═══════════════════════════════════════════════════════════════════
# AI Assistant
# ═══════════════════════════════════════════════════════════════════

class AssistantQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    context: Optional[dict] = None

class AssistantResponse(BaseModel):
    answer: str
    sources: list[str] = []
    confidence: str = "medium"


# ═══════════════════════════════════════════════════════════════════
# Watchlist
# ═══════════════════════════════════════════════════════════════════

class WatchlistCreate(BaseModel):
    name: str = Field(max_length=128)

class WatchlistResponse(BaseModel):
    id: UUID
    name: str
    items: list[dict] = []
    model_config = {"from_attributes": True}

class WatchlistAddItem(BaseModel):
    instrument_id: int
    notes: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════
# Common
# ═══════════════════════════════════════════════════════════════════

class PaginatedResponse(BaseModel):
    items: list[Any] = []
    total: int = 0
    limit: int = 50
    offset: int = 0

class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"
    trading_mode: str = "PAPER"
    database: str = "unknown"

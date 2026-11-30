"""
ArthNex AI — Pydantic API Schemas
"""
from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from backend.app.backtesting.costs import CostSchedule, SlippageModel
from backend.app.backtesting.strategies import ALLOWED_STRATEGIES, get_strategy
from backend.app.backtesting.types import CostConfig, SlippageConfig
from backend.app.engines.contracts import AnalysisResult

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
    refresh_token: str | None = None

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
    sector: str | None = None
    industry: str | None = None
    market_cap_category: str | None = None
    model_config = {"from_attributes": True}

class InstrumentDetail(InstrumentSummary):
    active: bool = True
    exchanges: list[dict] = []

class InstrumentSearch(BaseModel):
    query: str = ""
    exchange: str | None = None
    sector: str | None = None
    limit: int = Field(default=50, le=500)
    offset: int = 0


class InstrumentSearchItem(BaseModel):
    instrument_id: int
    symbol: str
    exchange: str
    segment: str = "EQ"
    isin: str
    company_name: str
    sector: str | None = None
    market_cap_category: str | None = None


# ═══════════════════════════════════════════════════════════════════
# Market Data
# ═══════════════════════════════════════════════════════════════════

class MarketOverview(BaseModel):
    nifty_50: dict | None = None
    sensex: dict | None = None
    market_status: dict = {}
    regime: str | None = None
    source: str = "postgresql"
    is_official_feed: bool | None = None
    retrieved_at: str | None = None
    warnings: list[str] = []
    timestamp: datetime

class PriceBar(BaseModel):
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    adjusted_close: float | None = None

class HistoryRequest(BaseModel):
    start_date: date | None = None
    end_date: date | None = None
    interval: str = "1d"


# ═══════════════════════════════════════════════════════════════════
# Analysis
# ═══════════════════════════════════════════════════════════════════

class ScoreBreakdown(BaseModel):
    fundamental_score: float | None = None
    technical_score: float | None = None
    ml_score: float | None = None
    sentiment_score: float | None = None
    quality_score: float | None = None
    composite_score: float | None = None


class AnalysisResponse(BaseModel):
    instrument_id: int | None = None
    symbol: str
    exchange: str = "NSE"
    analysis_date: date
    current_price: float | None = None
    scores: ScoreBreakdown
    decision: str
    trend: str | None = None
    momentum: str | None = None
    volatility_regime: str | None = None
    technical_indicators: dict[str, Any] = {}
    fundamental_metrics: dict[str, Any] = {}
    evidence: list[dict[str, Any] | str] = []
    vetoes: list[str] = []
    warnings: list[str] = []
    missing_fields: list[str] = []
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    risk_warnings: list[str] = []
    data_quality: dict[str, Any] = {}
    prediction: dict | None = None
    persisted: bool = False
    source: str = ""
    methodology_version: str = "composite-v1.0"
    canonical: AnalysisResult | None = None
    components: dict[str, AnalysisResult] = {}


class TechnicalAnalysisResponse(BaseModel):
    symbol: str
    exchange: str = "NSE"
    component: str = "technical"
    score: float | None = None
    score_breakdown: dict[str, Any] = {}
    indicators: dict[str, Any] = {}
    trend: str | None = None
    momentum: str | None = None
    volatility_regime: str | None = None
    signals: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    warnings: list[str] = []
    missing_fields: list[str] = []
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    data_timestamp: str | None = None
    data_quality: dict[str, Any] = {}
    methodology_version: str = "technical-v1.0"
    canonical: AnalysisResult | None = None
    source: str = ""


class FundamentalAnalysisResponse(BaseModel):
    symbol: str
    exchange: str = "NSE"
    component: str = "fundamental"
    score: float | None = None
    breakdown: dict[str, Any] = {}
    piotroski_score: int = 0
    piotroski_f_score: int = 0
    altman_z: float | None = None
    metrics: dict[str, Any] = {}
    signals: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    warnings: list[str] = []
    missing_metrics: list[str] = []
    missing_fields: list[str] = []
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    data_timestamp: str | None = None
    data_quality: dict[str, Any] = {}
    methodology_version: str = "fundamental-v1.0"
    canonical: AnalysisResult | None = None
    source: str = ""

class CompareRequest(BaseModel):
    instrument_ids: list[int] = Field(min_length=2, max_length=5)


# ═══════════════════════════════════════════════════════════════════
# Scanner
# ═══════════════════════════════════════════════════════════════════

class ScannerRequest(BaseModel):
    exchange: str | None = None
    sectors: list[str] = []
    market_cap: str | None = None
    min_composite_score: float = 0
    min_fundamental_score: float = 0
    min_technical_score: float = 0
    rsi_min: float | None = None
    rsi_max: float | None = None
    trend: str | None = None
    volume_filter: str | None = None
    sort_by: str = "composite_score"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class ScannerResult(BaseModel):
    instrument: InstrumentSummary
    symbol: str | None = None
    exchange: str | None = None
    scores: ScoreBreakdown
    decision: str
    trend: str | None = None
    rsi: float | None = None
    relative_volume: float | None = None
    analysis_date: date | None = None
    data_coverage: float = 0.0
    insufficient_evidence: bool = False


# ═══════════════════════════════════════════════════════════════════
# Portfolio
# ═══════════════════════════════════════════════════════════════════

class PortfolioCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    initial_capital: float = Field(default=5000.0, gt=0, le=1e15)

    @field_validator("name")
    @classmethod
    def _non_blank_name(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Portfolio name must not be blank")
        return stripped

    @field_validator("initial_capital")
    @classmethod
    def _finite_capital(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("initial_capital must be finite")
        return v


class PortfolioResponse(BaseModel):
    id: UUID
    name: str
    initial_capital: float
    cash_balance: float
    realized_pnl: float = 0.0
    trading_mode: str
    created_at: datetime
    total_value: float | None = None
    total_return_pct: float | None = None
    model_config = {"from_attributes": True}


class HoldingResponse(BaseModel):
    instrument_id: int
    symbol: str | None = None
    company_name: str | None = None
    quantity: int
    average_price: float
    cost_basis: float | None = None
    current_price: float | None = None
    current_value: float | None = None
    unrealized_pnl: float | None = None
    unrealized_pnl_pct: float | None = None
    allocation_pct: float | None = None


class PaperOrderResponse(BaseModel):
    id: int
    portfolio_id: UUID
    proposal_id: UUID
    side: str
    quantity: int
    order_price: float
    fill_price: float | None = None
    fill_quantity: int | None = None
    status: str
    charges: dict[str, Any] | None = None
    idempotency_key: str | None = None
    created_at: datetime
    filled_at: datetime | None = None
    model_config = {"from_attributes": True}


class TradeResponse(BaseModel):
    id: int
    order_id: int
    quantity: int
    fill_price: float
    brokerage: float
    stt: float
    exchange_charges: float
    sebi_fee: float
    gst: float
    stamp_duty: float
    total_charges: float
    net_amount: float
    realized_pnl: float | None = None
    created_at: datetime
    model_config = {"from_attributes": True}


# ═══════════════════════════════════════════════════════════════════
# Risk
# ═══════════════════════════════════════════════════════════════════

class RiskReport(BaseModel):
    portfolio_value: float = 0
    cash: float = 0
    invested: float = 0
    portfolio_volatility: float | None = None
    var_95: float | None = None
    var_99: float | None = None
    cvar_95: float | None = None
    max_drawdown: float = 0
    current_drawdown: float = 0
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    beta_vs_nifty: float | None = None
    sector_exposure: dict = {}
    concentration: dict = {}
    cash_yield_assumed: float | None = 0.0
    data_coverage: float = 0.0
    insufficient_evidence: bool = False
    risk_warnings: list[str] = []


class StressTestRequest(BaseModel):
    nifty_drop_pct: float = Field(default=-10.0, le=0, ge=-50)
    portfolio_id: UUID | None = None


# ═══════════════════════════════════════════════════════════════════
# Trade Proposals
# ═══════════════════════════════════════════════════════════════════

class ProposalCreate(BaseModel):
    instrument_id: int
    side: str = Field(pattern="^(BUY|SELL)$")
    quantity: int = Field(gt=0)
    entry_price: float = Field(gt=0)
    stop_loss: float | None = None
    target_price: float | None = None
    strategy_name: str = Field(default="manual", min_length=1, max_length=64)

    @field_validator("quantity", mode="before")
    @classmethod
    def _strict_whole_shares(cls, v: Any) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("quantity must be a whole integer share count (fractional/boolean not allowed)")
        return int(v)


class ProposalResponse(BaseModel):
    id: UUID
    portfolio_id: UUID
    instrument_id: int
    symbol: str | None = None
    side: str
    quantity: int
    entry_price: float
    stop_loss: float | None = None
    target_price: float | None = None
    composite_score: float | None = None
    rationale: dict | None = None
    idempotency_key: str | None = None
    status: str
    expires_at: datetime | None = None
    created_at: datetime
    model_config = {"from_attributes": True}


class ProposalApprovalResponse(BaseModel):
    status: str
    proposal_id: str
    portfolio_id: str
    idempotent_replay: bool = False
    order: dict[str, Any]
    trade: dict[str, Any]
    portfolio: dict[str, Any]
    holding: dict[str, Any] | None = None


class RejectRequest(BaseModel):
    reason: str = Field(default="Manual rejection", min_length=1, max_length=500)


# ═══════════════════════════════════════════════════════════════════
# Backtesting (Stage 1.3)
# ═══════════════════════════════════════════════════════════════════

_STRATEGY_ALLOWED_PARAM_KEYS: dict[str, set[str]] = {
    "buy_and_hold": {"stop_loss_pct"},
    "sma_crossover": {"fast_period", "slow_period", "stop_loss_pct"},
    "rsi_mean_reversion": {"rsi_period", "entry_rsi", "exit_rsi", "stop_loss_pct"},
    "momentum_top_n": {
        "lookback",
        "skip_recent",
        "top_n",
        "rebalance_every_sessions",
        "stop_loss_pct",
    },
    "technical_score": {"buy_threshold", "sell_threshold", "stop_loss_pct"},
}

_INT_PARAM_KEYS = {
    "fast_period",
    "slow_period",
    "rsi_period",
    "lookback",
    "skip_recent",
    "top_n",
    "rebalance_every_sessions",
}


def _reject_bool_or_nonfinite_decimal(val: Any, *, field_name: str) -> Any:
    if isinstance(val, bool):
        raise ValueError(f"{field_name} cannot be a boolean")
    if isinstance(val, float) and not math.isfinite(val):
        raise ValueError(f"{field_name} must be finite")
    if isinstance(val, str):
        try:
            dec = Decimal(val.strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{field_name} must be a valid decimal") from exc
        if not dec.is_finite():
            raise ValueError(f"{field_name} must be finite")
        return dec
    if isinstance(val, Decimal) and not val.is_finite():
        raise ValueError(f"{field_name} must be finite")
    return val


def _reject_bool_int(val: Any, *, field_name: str) -> Any:
    if isinstance(val, bool) or isinstance(val, float):
        raise ValueError(f"{field_name} must be a whole integer")
    return val


class BacktestUniverseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["explicit_instruments", "index_constituents", "all_eligible"] = "all_eligible"
    instrument_ids: list[int] = Field(default_factory=list)
    index_name: str | None = Field(default=None, max_length=64)
    include_synthetic: bool = False

    @field_validator("instrument_ids", mode="before")
    @classmethod
    def _validate_instrument_ids(cls, v: Any) -> list[int]:
        if v is None:
            return []
        if not isinstance(v, list | tuple):
            raise ValueError("instrument_ids must be a list of positive integers")
        out: list[int] = []
        seen: set[int] = set()
        for raw in v:
            if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
                raise ValueError("instrument_ids entries must be positive whole integers")
            if raw not in seen:
                seen.add(raw)
                out.append(raw)
        return sorted(out)

    @model_validator(mode="after")
    def _validate_universe_shape(self) -> BacktestUniverseCreate:
        if self.mode == "explicit_instruments":
            if not self.instrument_ids:
                raise ValueError("Universe mode 'explicit_instruments' requires non-empty instrument_ids")
            if len(self.instrument_ids) > 500:
                raise ValueError("instrument_ids supports at most 500 instruments per run")
        elif self.mode == "index_constituents":
            if self.index_name is None or not self.index_name.strip():
                raise ValueError("Universe mode 'index_constituents' requires non-empty index_name")
            self.index_name = self.index_name.strip()
        elif self.index_name is not None:
            cleaned = self.index_name.strip()
            self.index_name = cleaned or None
        return self


class BacktestCostConfigCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: Literal["india_delivery_configurable_v1", "stage05_paper_v1"] = (
        "india_delivery_configurable_v1"
    )
    brokerage_mode: Literal["zero", "flat", "capped_pct", "floor_pct"] | None = None
    flat_brokerage_inr: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("1000000")
    )
    brokerage_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    brokerage_cap_inr: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("1000000")
    )
    stt_buy_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    stt_sell_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    exchange_charges_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    sebi_fee_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    gst_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    stamp_duty_buy_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    dp_charge_per_sell_inr: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("1000000")
    )
    dp_charge_subject_to_gst: bool | None = None

    @field_validator(
        "flat_brokerage_inr",
        "brokerage_pct",
        "brokerage_cap_inr",
        "stt_buy_pct",
        "stt_sell_pct",
        "exchange_charges_pct",
        "sebi_fee_pct",
        "gst_pct",
        "stamp_duty_buy_pct",
        "dp_charge_per_sell_inr",
        mode="before",
    )
    @classmethod
    def _validate_decimal_fields(cls, v: Any, info: Any) -> Any:
        if v is None:
            return None
        return _reject_bool_or_nonfinite_decimal(v, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _validate_schedule(self) -> BacktestCostConfigCreate:
        CostSchedule.from_config(
            CostConfig(
                preset=self.preset,
                brokerage_mode=self.brokerage_mode,
                flat_brokerage_inr=self.flat_brokerage_inr,
                brokerage_pct=self.brokerage_pct,
                brokerage_cap_inr=self.brokerage_cap_inr,
                stt_buy_pct=self.stt_buy_pct,
                stt_sell_pct=self.stt_sell_pct,
                exchange_charges_pct=self.exchange_charges_pct,
                sebi_fee_pct=self.sebi_fee_pct,
                gst_pct=self.gst_pct,
                stamp_duty_buy_pct=self.stamp_duty_buy_pct,
                dp_charge_per_sell_inr=self.dp_charge_per_sell_inr,
                dp_charge_subject_to_gst=self.dp_charge_subject_to_gst,
            )
        )
        return self


class BacktestSlippageConfigCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: Literal["fixed_bps", "volume_impact"] = "fixed_bps"
    base_bps: Decimal = Field(default=Decimal("5.0"), ge=Decimal("0"), le=Decimal("5000"))
    impact_coeff_bps: Decimal = Field(default=Decimal("0.0"), ge=Decimal("0"), le=Decimal("5000"))
    max_slippage_bps: Decimal = Field(default=Decimal("500.0"), gt=Decimal("0"), le=Decimal("5000"))
    clamp_to_circuits: bool = True

    @field_validator("base_bps", "impact_coeff_bps", "max_slippage_bps", mode="before")
    @classmethod
    def _validate_slip_decimals(cls, v: Any, info: Any) -> Any:
        return _reject_bool_or_nonfinite_decimal(v, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _validate_slippage_model(self) -> BacktestSlippageConfigCreate:
        SlippageModel(
            SlippageConfig(
                model=self.model,
                base_bps=self.base_bps,
                impact_coeff_bps=self.impact_coeff_bps,
                max_slippage_bps=self.max_slippage_bps,
                clamp_to_circuits=self.clamp_to_circuits,
            )
        )
        return self


class BacktestRiskParamsCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_risk_per_position_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    max_single_stock_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    max_sector_exposure_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    max_portfolio_drawdown_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    min_cash_reserve_pct: float | None = Field(default=None, ge=0.0, le=100.0)

    @field_validator(
        "max_risk_per_position_pct",
        "max_single_stock_pct",
        "max_sector_exposure_pct",
        "max_portfolio_drawdown_pct",
        "min_cash_reserve_pct",
        mode="before",
    )
    @classmethod
    def _validate_risk_floats(cls, v: Any, info: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int | float | Decimal):
            raise ValueError(f"{info.field_name} must be a finite percentage in [0, 100]")
        f = float(v)
        if not math.isfinite(f):
            raise ValueError(f"{info.field_name} must be finite")
        return f


class BacktestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_name: str = Field(min_length=1, max_length=128)
    start_date: date
    end_date: date
    initial_capital: Decimal = Field(
        default=Decimal("5000.00"),
        gt=Decimal("0"),
        le=Decimal("100000000000"),
    )
    parameters: dict[str, Any] = Field(default_factory=dict)
    universe: BacktestUniverseCreate = Field(default_factory=BacktestUniverseCreate)
    benchmark_name: str | None = Field(default="NIFTY 50", max_length=64)
    cost_config: BacktestCostConfigCreate = Field(default_factory=BacktestCostConfigCreate)
    slippage_config: BacktestSlippageConfigCreate = Field(
        default_factory=BacktestSlippageConfigCreate
    )
    settlement_lag_days: int = Field(default=1, ge=0, le=30)
    max_participation_rate: Decimal | None = Field(
        default=Decimal("0.05"),
        gt=Decimal("0"),
        le=Decimal("1"),
    )
    min_adv_shares: int | None = Field(default=None, gt=0)
    enforce_risk_gates: bool = True
    risk_params: BacktestRiskParamsCreate | None = None
    credit_dividend_on_record_date: bool = True
    consolidation_mode: Literal["consolidated", "standalone", "prefer_consolidated"] = (
        "consolidated"
    )
    warmup_calendar_days: int = Field(default=420, ge=0, le=3650)
    require_benchmark: bool = False
    risk_free_rate: float = Field(default=0.06, ge=0.0, lt=1.0)

    @field_validator("strategy_name")
    @classmethod
    def _validate_strategy_name(cls, v: str) -> str:
        clean = v.strip().lower()
        if clean not in ALLOWED_STRATEGIES:
            raise ValueError(
                f"Unsupported strategy_name={v!r}; allowed={sorted(ALLOWED_STRATEGIES)}"
            )
        return clean

    @field_validator("initial_capital", "max_participation_rate", mode="before")
    @classmethod
    def _validate_decimals(cls, v: Any, info: Any) -> Any:
        if v is None:
            return None
        return _reject_bool_or_nonfinite_decimal(v, field_name=str(info.field_name))

    @field_validator("settlement_lag_days", "min_adv_shares", "warmup_calendar_days", mode="before")
    @classmethod
    def _validate_ints(cls, v: Any, info: Any) -> Any:
        if v is None:
            return None
        return _reject_bool_int(v, field_name=str(info.field_name))

    @field_validator("risk_free_rate", mode="before")
    @classmethod
    def _validate_rfr(cls, v: Any) -> float:
        if isinstance(v, bool) or not isinstance(v, int | float | Decimal):
            raise ValueError("risk_free_rate must be a finite numeric value")
        f = float(v)
        if not math.isfinite(f):
            raise ValueError("risk_free_rate must be finite")
        return f

    @field_validator("benchmark_name")
    @classmethod
    def _validate_benchmark_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        clean = v.strip()
        if not clean:
            raise ValueError("benchmark_name must not be blank when provided (pass null to disable)")
        return clean

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> BacktestCreate:
        if self.start_date < date(1990, 1, 1) or self.end_date > date(2100, 1, 1):
            raise ValueError("Backtest dates must lie within [1990-01-01, 2100-01-01]")
        if self.start_date >= self.end_date:
            raise ValueError(f"start_date ({self.start_date}) must strictly precede end_date ({self.end_date})")

        if isinstance(self.parameters, dict) is False:
            raise ValueError("parameters must be a JSON object")

        allowed_keys = _STRATEGY_ALLOWED_PARAM_KEYS[self.strategy_name]
        unknown_keys = sorted(set(self.parameters.keys()) - allowed_keys)
        if unknown_keys:
            raise ValueError(
                f"Unknown parameter(s) {unknown_keys} for strategy {self.strategy_name!r}; "
                f"allowed={sorted(allowed_keys)}"
            )

        for k, val in self.parameters.items():
            if val is None:
                continue
            if isinstance(val, bool) or not isinstance(val, int | float):
                raise ValueError(f"Strategy parameter '{k}' must be numeric or null, got {type(val).__name__}")
            if not math.isfinite(float(val)):
                raise ValueError(f"Strategy parameter '{k}' must be finite")
            if k in _INT_PARAM_KEYS and isinstance(val, float):
                raise ValueError(f"Strategy parameter '{k}' must be a whole integer")

        strat = get_strategy(self.strategy_name, self.parameters)
        self.parameters = dict(strat.params)
        return self


class BacktestTradeResponse(BaseModel):
    id: int
    backtest_id: UUID
    instrument_id: int
    lot_sequence: int
    symbol: str
    side: str
    signal_date: date
    entry_date: date
    exit_date: date | None = None
    raw_entry_price: Decimal
    entry_price: Decimal
    exit_price: Decimal | None = None
    entry_quantity: int
    quantity: int
    split_factor: Decimal
    remaining_cost_basis: Decimal
    pnl: Decimal | None = None
    charges: Decimal
    slippage: Decimal
    brokerage: Decimal
    stt: Decimal
    exchange_charges: Decimal
    sebi_fee: Decimal
    gst: Decimal
    stamp_duty: Decimal
    other_charges: Decimal
    holding_days: int | None = None
    exit_reason: str
    signal_score: float | None = None
    model_config = {"from_attributes": True}


class BacktestTradeListResponse(BaseModel):
    backtest_id: UUID
    status: str
    items: list[BacktestTradeResponse] = []
    total: int = 0
    limit: int = 100
    offset: int = 0


class BacktestEquityPointResponse(BaseModel):
    id: int
    backtest_id: UUID
    trading_date: date
    portfolio_value: Decimal
    cash_balance: Decimal
    settled_cash: Decimal
    unsettled_cash: Decimal
    dividend_receivable: Decimal
    invested_value: Decimal
    benchmark_value: Decimal | None = None
    drawdown: float
    daily_return: float | None = None
    gross_exposure_pct: float
    turnover_inr: Decimal
    charges_inr: Decimal
    slippage_inr: Decimal
    dividends_inr: Decimal
    positions: list[dict[str, Any]] = []
    model_config = {"from_attributes": True}


class BacktestEquityCurveListResponse(BaseModel):
    backtest_id: UUID
    status: str
    items: list[BacktestEquityPointResponse] = []
    total: int = 0
    limit: int = 500
    offset: int = 0


class BacktestSummaryResponse(BaseModel):
    id: UUID
    user_id: UUID
    status: str
    is_complete: bool
    trading_mode: str = "PAPER"
    strategy_name: str
    benchmark_name: str | None = None
    start_date: date
    end_date: date
    initial_capital: Decimal
    final_value: Decimal | None = None
    total_return: float | None = None
    cagr: float | None = None
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    max_drawdown: float | None = None
    win_rate: float | None = None
    profit_factor: float | None = None
    total_trades: int | None = None
    open_positions_count: int | None = None
    methodology_version: str
    ca_methodology_version: str
    cost_model_version: str
    slippage_model_version: str
    provenance_tier: str
    is_official_feed: bool
    is_synthetic: bool
    unconstrained_research: bool
    reproducibility_hash: str
    error_message: str | None = None
    warnings: list[str] = []
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class BacktestListResponse(BaseModel):
    items: list[BacktestSummaryResponse] = []
    total: int = 0
    limit: int = 50
    offset: int = 0


class BacktestResponse(BaseModel):
    id: UUID
    user_id: UUID
    status: str
    is_complete: bool
    trading_mode: str = "PAPER"
    strategy_name: str
    strategy_params: dict[str, Any] = {}
    universe_spec: dict[str, Any] = {}
    benchmark_name: str | None = None
    config: dict[str, Any] | None = None
    start_date: date
    end_date: date
    initial_capital: Decimal
    final_value: Decimal | None = None
    total_return: float | None = None
    cagr: float | None = None
    volatility: float | None = None
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    max_drawdown: float | None = None
    current_drawdown: float | None = None
    calmar_ratio: float | None = None
    var_95: float | None = None
    var_99: float | None = None
    cvar_95: float | None = None
    beta_vs_nifty: float | None = None
    benchmark_return: float | None = None
    benchmark_cagr: float | None = None
    active_cagr_spread: float | None = None
    alpha: float | None = None
    win_rate: float | None = None
    profit_factor: float | None = None
    total_trades: int | None = None
    open_positions_count: int | None = None
    turnover: float | None = None
    cumulative_turnover: float | None = None
    exposure_pct: float | None = None
    avg_cash_pct: float | None = None
    total_charges: Decimal | None = None
    total_slippage: Decimal | None = None
    total_dividends: Decimal | None = None
    metrics: dict[str, Any] | None = None
    methodology_version: str
    ca_methodology_version: str
    cost_model_version: str
    slippage_model_version: str
    cost_config: dict[str, Any] = {}
    slippage_config: dict[str, Any] = {}
    settlement_lag_days: int
    enforce_risk_gates: bool
    unconstrained_research: bool
    risk_config: dict[str, Any] | None = None
    execution_assumptions: dict[str, Any] = {}
    provenance_tier: str
    is_official_feed: bool
    is_synthetic: bool
    dataset_provenance: dict[str, Any] = {}
    data_batch_ids: list[str] = []
    reproducibility_hash: str
    idempotency_key: str | None = None
    validation_report: dict[str, Any] = {}
    warnings: list[str] = []
    error_message: str | None = None
    failure_details: dict[str, Any] | None = None
    trades_count: int = 0
    equity_points_count: int = 0
    idempotent_replay: bool = False
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime


class BacktestStatusResponse(BaseModel):
    id: UUID
    user_id: UUID
    status: str
    is_complete: bool
    trading_mode: str = "PAPER"
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime
    error_message: str | None = None
    failure_details: dict[str, Any] | None = None
    validation_report: dict[str, Any] = {}
    warnings: list[str] = []
    execution_assumptions: dict[str, Any] = {}
    dataset_provenance: dict[str, Any] = {}
    data_batch_ids: list[str] = []
    reproducibility_hash: str
    methodology_version: str
    ca_methodology_version: str
    cost_model_version: str
    slippage_model_version: str
    unconstrained_research: bool
    is_synthetic: bool
    is_official_feed: bool
    order_events: list[dict[str, Any]] = []
    corporate_action_logs: list[dict[str, Any]] = []
    dividend_events: list[dict[str, Any]] = []


class BacktestDeleteResponse(BaseModel):
    status: str = "deleted"
    id: UUID


# ═══════════════════════════════════════════════════════════════════
# AI Assistant
# ═══════════════════════════════════════════════════════════════════

class AssistantQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    context: dict | None = None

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
    notes: str | None = None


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


# ═══════════════════════════════════════════════════════════════════
# Data Provenance & Ingestion Batches (Stage 1.1)
# ═══════════════════════════════════════════════════════════════════


class IngestionBatchResponse(BaseModel):
    id: UUID
    dataset_type: str
    source: str
    provenance_tier: str
    is_official_feed: bool
    is_synthetic: bool
    checksum_sha256: str
    rows_total: int
    rows_inserted: int
    rows_skipped: int
    rows_rejected: int
    status: str
    started_at: datetime
    completed_at: datetime | None = None
    metadata: dict[str, Any] | None = None


class IngestionBatchListResponse(BaseModel):
    items: list[IngestionBatchResponse] = []
    total: int = 0
    limit: int = 50
    offset: int = 0


class CorporateActionItemResponse(BaseModel):
    id: int
    instrument_id: int
    action_type: str
    ex_date: date
    record_date: date | None = None
    ratio_numerator: float | None = None
    ratio_denominator: float | None = None
    cash_amount: float | None = None
    notes: str | None = None
    source: str
    provenance_tier: str
    is_official_feed: bool
    is_synthetic: bool
    retrieved_at: datetime


class CorporateActionListResponse(BaseModel):
    symbol: str
    exchange: str
    instrument_id: int
    items: list[CorporateActionItemResponse] = []
    total: int = 0
    limit: int = 100
    offset: int = 0
    warnings: list[str] = []

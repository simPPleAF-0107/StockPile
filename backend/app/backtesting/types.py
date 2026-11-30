"""
StockPile — Stage 1.3 Core Backtesting Types & Contracts

Defines strongly typed configuration, market-data snapshots, execution events,
FIFO trade lot records, and simulation output containers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

BACKTEST_METHODOLOGY_VERSION = "backtest-engine-v1.0"
CA_REPLAY_METHODOLOGY_VERSION = "ca-replay-v1.0"


class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ExitReason(str, Enum):
    SIGNAL = "SIGNAL"
    STOP_LOSS = "STOP_LOSS"
    REBALANCE = "REBALANCE"
    FORCED_DELISTING = "FORCED_DELISTING"
    OPEN_AT_END = "OPEN_AT_END"


class OrderRejectReason(str, Enum):
    MISSING_BAR = "MISSING_BAR"
    SUSPENDED = "SUSPENDED"
    ZERO_VOLUME = "ZERO_VOLUME"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    CIRCUIT_LOCKED = "CIRCUIT_LOCKED"
    INSUFFICIENT_ADV = "INSUFFICIENT_ADV"
    PARTICIPATION_CAP = "PARTICIPATION_CAP"
    INSUFFICIENT_CASH = "INSUFFICIENT_CASH"
    RISK_GATE_REJECTED = "RISK_GATE_REJECTED"
    END_OF_BACKTEST = "END_OF_BACKTEST"
    UNSUPPORTED_ACTION = "UNSUPPORTED_ACTION"
    INVALID_PRICE = "INVALID_PRICE"
    NO_POSITION = "NO_POSITION"


@dataclass(frozen=True)
class UniverseSpec:
    """Explicit point-in-time historical universe selector."""

    mode: Literal["explicit_instruments", "index_constituents", "all_eligible"] = (
        "all_eligible"
    )
    instrument_ids: tuple[int, ...] = ()
    index_name: str | None = None
    include_synthetic: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "instrument_ids": list(self.instrument_ids),
            "index_name": self.index_name,
            "include_synthetic": self.include_synthetic,
        }


@dataclass(frozen=True)
class CostConfig:
    """Versioned Indian equity delivery trading-cost configuration."""

    preset: Literal["india_delivery_configurable_v1", "stage05_paper_v1"] = (
        "india_delivery_configurable_v1"
    )
    brokerage_mode: Literal["zero", "flat", "capped_pct", "floor_pct"] | None = None
    flat_brokerage_inr: Decimal | None = None
    brokerage_pct: Decimal | None = None
    brokerage_cap_inr: Decimal | None = None
    stt_buy_pct: Decimal | None = None
    stt_sell_pct: Decimal | None = None
    exchange_charges_pct: Decimal | None = None
    sebi_fee_pct: Decimal | None = None
    gst_pct: Decimal | None = None
    stamp_duty_buy_pct: Decimal | None = None
    dp_charge_per_sell_inr: Decimal | None = None
    dp_charge_subject_to_gst: bool | None = None


@dataclass(frozen=True)
class SlippageConfig:
    """Deterministic causal slippage configuration."""

    model: Literal["fixed_bps", "volume_impact"] = "fixed_bps"
    base_bps: Decimal = Decimal("5.0")
    impact_coeff_bps: Decimal = Decimal("0.0")
    max_slippage_bps: Decimal = Decimal("500.0")
    clamp_to_circuits: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "base_bps": str(self.base_bps),
            "impact_coeff_bps": str(self.impact_coeff_bps),
            "max_slippage_bps": str(self.max_slippage_bps),
            "clamp_to_circuits": self.clamp_to_circuits,
        }


@dataclass(frozen=True)
class BacktestConfig:
    """Complete immutable backtest run specification."""

    strategy_name: str
    start_date: date
    end_date: date
    initial_capital: Decimal = Decimal("5000.00")
    universe: UniverseSpec = field(default_factory=UniverseSpec)
    benchmark_name: str | None = "NIFTY 50"
    strategy_params: dict[str, Any] = field(default_factory=dict)
    cost_config: CostConfig = field(default_factory=CostConfig)
    slippage_config: SlippageConfig = field(default_factory=SlippageConfig)
    settlement_lag_days: int = 1
    max_participation_rate: Decimal | None = Decimal("0.05")
    min_adv_shares: int | None = None
    enforce_risk_gates: bool = True
    risk_params: dict[str, float] | None = None
    credit_dividend_on_record_date: bool = True
    consolidation_mode: Literal["consolidated", "standalone", "prefer_consolidated"] = (
        "consolidated"
    )
    warmup_calendar_days: int = 420
    require_benchmark: bool = False
    risk_free_rate: float = 0.06


@dataclass(frozen=True)
class InstrumentMeta:
    """Immutable instrument lifecycle & classification record."""

    instrument_id: int
    isin: str
    symbol: str
    exchange: str = "NSE"
    company_name: str = ""
    sector: str | None = None
    industry: str | None = None
    listed_date: date | None = None
    delisted_date: date | None = None
    listing_status: str = "ACTIVE"
    is_synthetic: bool = False


@dataclass(frozen=True)
class IndexMembershipInterval:
    """Half-open `[effective_from, effective_to)` constituent membership."""

    index_name: str
    instrument_id: int
    effective_from: date
    effective_to: date | None = None
    weight: Decimal | None = None
    is_synthetic: bool = False


@dataclass(frozen=True)
class PriceBar:
    """Raw unadjusted daily OHLCV bar with circuit & suspension flags."""

    instrument_id: int
    trading_date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    upper_circuit: Decimal | None = None
    lower_circuit: Decimal | None = None
    is_suspended: bool = False
    is_synthetic: bool = False
    source: str = "unknown"


@dataclass(frozen=True)
class IndexBar:
    """Daily benchmark index observation."""

    name: str
    trading_date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int | None = None
    is_synthetic: bool = False
    source: str = "unknown"


@dataclass(frozen=True)
class CorporateActionEvent:
    """Validated corporate action event."""

    instrument_id: int
    action_type: str
    ex_date: date
    record_date: date | None = None
    ratio_numerator: Decimal | None = None
    ratio_denominator: Decimal | None = None
    cash_amount: Decimal | None = None
    notes: str | None = None
    source: str = "unknown"
    is_synthetic: bool = False


@dataclass(frozen=True)
class FundamentalRecord:
    """Point-in-time fundamental filing snapshot."""

    instrument_id: int
    fiscal_year: int
    fiscal_quarter: int | None
    filing_revision: int
    is_consolidated: bool
    is_restated: bool
    is_synthetic: bool
    period_end_date: date
    published_at: datetime | None
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketCapRecord:
    """Point-in-time market capitalization snapshot."""

    instrument_id: int
    trading_date: date
    shares_outstanding: int
    market_cap_inr: Decimal
    is_synthetic: bool = False
    source: str = "unknown"


@dataclass(frozen=True)
class BatchProvenance:
    """Dataset batch provenance identifier for reproducibility."""

    batch_id: str | None
    dataset_type: str
    source: str
    provenance_tier: str
    is_official_feed: bool
    is_synthetic: bool
    checksum_sha256: str | None = None


@dataclass
class HistoricalDataset:
    """Immutable pre-loaded DB/fixture bundle sliced strictly by date in simulation."""

    instruments: dict[int, InstrumentMeta]
    bars_by_instrument: dict[int, dict[date, PriceBar]]
    corporate_actions_by_instrument: dict[int, list[CorporateActionEvent]]
    index_constituents: list[IndexMembershipInterval] = field(default_factory=list)
    benchmark_bars: dict[date, IndexBar] = field(default_factory=dict)
    fundamentals_by_instrument: dict[int, list[FundamentalRecord]] = field(default_factory=dict)
    market_caps_by_instrument: dict[int, list[MarketCapRecord]] = field(default_factory=dict)
    batch_provenance: list[BatchProvenance] = field(default_factory=list)
    provenance_tier: str = "local_unverified"
    dataset_source: str = "unknown"
    is_official_feed: bool = False
    is_synthetic: bool = False


@dataclass(frozen=True)
class SignalIntent:
    """Order intent emitted by a strategy strictly at session `t_k` close."""

    instrument_id: int
    side: Literal["BUY", "SELL"]
    quantity: int | None = None
    close_position: bool = False
    stop_loss: Decimal | None = None
    target_price: Decimal | None = None
    signal_score: float = 0.0
    reason: str = ""
    exit_reason: ExitReason = ExitReason.SIGNAL


@dataclass
class PendingOrder:
    """Order queued at `t_k` close for `t_{k+1}` open execution."""

    instrument_id: int
    symbol: str
    side: Literal["BUY", "SELL"]
    quantity: int
    signal_date: date
    signal_close: Decimal
    stop_loss: Decimal | None = None
    target_price: Decimal | None = None
    signal_score: float = 0.0
    close_position: bool = False
    reason: str = ""
    exit_reason: ExitReason = ExitReason.SIGNAL
    causal_adv_20: Decimal | None = None
    data_age_days: int = 0
    split_factor_applied: Decimal = Decimal("1")


@dataclass
class PositionLot:
    """Open FIFO lot preserving entry basis, split lineage, and fee attribution."""

    lot_id: int
    instrument_id: int
    symbol: str
    signal_date: date
    entry_date: date
    raw_entry_price: Decimal
    split_adjusted_entry_price: Decimal
    entry_quantity: int
    remaining_quantity: int
    orig_entry_quantity_remaining: Decimal
    cumulative_split_factor: Decimal
    remaining_cost_basis: Decimal
    entry_charges_remaining: Decimal
    entry_slippage_remaining: Decimal
    entry_brokerage_remaining: Decimal
    entry_stt_remaining: Decimal
    entry_exchange_charges_remaining: Decimal
    entry_sebi_fee_remaining: Decimal
    entry_gst_remaining: Decimal
    entry_stamp_duty_remaining: Decimal
    entry_other_charges_remaining: Decimal
    signal_score: float = 0.0


@dataclass(frozen=True)
class OrderEvent:
    """Auditable lifecycle event for every queued, filled, rejected, or expired order."""

    trading_date: date
    signal_date: date
    instrument_id: int
    symbol: str
    side: str
    requested_quantity: int
    filled_quantity: int
    status: Literal["FILLED", "REJECTED", "EXPIRED", "CANCELLED"]
    reason_code: str | None = None
    detail: str = ""
    order_price: Decimal | None = None
    fill_price: Decimal | None = None
    total_charges: Decimal = Decimal("0.000000")
    slippage_inr: Decimal = Decimal("0.000000")


@dataclass(frozen=True)
class DividendReceivable:
    """Pending ex-date dividend entitlement awaiting cash settlement on credit date."""

    instrument_id: int
    symbol: str
    ex_date: date
    credit_date: date
    eligible_shares: int
    dividend_per_share: Decimal
    cash_credit_inr: Decimal


@dataclass(frozen=True)
class FIFOTradeRecord:
    """Closed or end-of-run open FIFO trade lot matching BacktestTrade persistence."""

    instrument_id: int
    symbol: str
    side: str
    signal_date: date
    entry_date: date
    exit_date: date | None
    raw_entry_price: Decimal
    entry_price: Decimal
    exit_price: Decimal | None
    entry_quantity: int
    quantity: int
    split_factor: Decimal
    remaining_cost_basis: Decimal
    pnl: Decimal | None
    charges: Decimal
    slippage: Decimal
    brokerage: Decimal
    stt: Decimal
    exchange_charges: Decimal
    sebi_fee: Decimal
    gst: Decimal
    stamp_duty: Decimal
    other_charges: Decimal
    holding_days: int | None
    exit_reason: str
    signal_score: float


@dataclass(frozen=True)
class EquityPointRecord:
    """Daily mark-to-market snapshot of cash, receivables, holdings, and benchmark."""

    trading_date: date
    portfolio_value: Decimal
    cash_balance: Decimal
    settled_cash: Decimal
    unsettled_cash: Decimal
    dividend_receivable: Decimal
    invested_value: Decimal
    benchmark_value: Decimal | None
    drawdown: float
    daily_return: float | None
    gross_exposure_pct: float
    turnover_inr: Decimal
    charges_inr: Decimal
    slippage_inr: Decimal
    dividends_inr: Decimal
    positions: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class BacktestRunResult:
    """Complete deterministic output from a backtest simulation run."""

    status: RunStatus
    strategy_name: str
    start_date: date
    end_date: date
    initial_capital: Decimal
    final_value: Decimal | None
    metrics: dict[str, Any]
    equity_curve: list[EquityPointRecord]
    trades: list[FIFOTradeRecord]
    order_events: list[OrderEvent]
    corporate_action_logs: list[dict[str, Any]]
    dividend_events: list[dict[str, Any]]
    execution_assumptions: dict[str, Any]
    validation_report: dict[str, Any]
    warnings: list[str]
    dataset_provenance: dict[str, Any]
    error_message: str | None = None
    failure_details: dict[str, Any] | None = None

"""
StockPile — Phase 1 Stage 1.4 Research Package (Workstream 2: PIT Panel & Factor Engine)

Bounded strictly to point-in-time cross-sectional panel construction, deterministic 22-field
factor definitions, safe corporate-action slicing, SEBI LODR PIT TTM aggregation, causal
forward returns, and missingness classification at `L1_TECHNICAL` technical validity.
Statistical validation (WS3), ORM/persistence (WS4), and API routes (WS4) remain excluded.
"""
from .corporate_actions import CleanCASliceResult, adjust_ohlcv_clean_slice_as_of
from .factors import (
    AtomicFactorResult,
    CleanSeriesBuffers,
    LiquidityGateResult,
    compute_atomic_factor_for_instrument,
    evaluate_upstream_liquidity_gate,
    reject_log_return_columns,
    resolve_highest_precedence_reason,
    validate_return_convention,
)
from .forward_returns import (
    ExitConvention,
    ForwardReturnObservation,
    ForwardStatus,
    compute_causal_beta_as_of,
    compute_forward_return_for_instrument,
)
from .fundamentals import (
    PITFundamentalSnapshot,
    aggregate_pit_ttm_fundamentals,
    is_financial_company,
    select_single_track_pit_fundamentals,
)
from .panel import (
    RESEARCH_PANEL_METHODOLOGY_VERSION,
    DelistingExposureSummary,
    PITPanel,
    PITPanelBuilder,
    PITPanelConfig,
)
from .processor import (
    NeutralizationMode,
    ProcessedCrossSectionDate,
    process_cross_section_date,
)
from .specs import (
    FACTOR_REGISTRY,
    FACTOR_SPEC_FIELD_COUNT,
    MISSING_REASON_PRECEDENCE,
    FactorSpec,
    MissingReason,
    RegisteredFactor,
    compute_spec_sha256,
    get_factor_spec,
    list_registered_factors,
)

__all__ = [
    "AtomicFactorResult",
    "CleanCASliceResult",
    "CleanSeriesBuffers",
    "DelistingExposureSummary",
    "ExitConvention",
    "FACTOR_REGISTRY",
    "FACTOR_SPEC_FIELD_COUNT",
    "FactorSpec",
    "ForwardReturnObservation",
    "ForwardStatus",
    "LiquidityGateResult",
    "MISSING_REASON_PRECEDENCE",
    "MissingReason",
    "NeutralizationMode",
    "PITFundamentalSnapshot",
    "PITPanel",
    "PITPanelBuilder",
    "PITPanelConfig",
    "ProcessedCrossSectionDate",
    "RESEARCH_PANEL_METHODOLOGY_VERSION",
    "RegisteredFactor",
    "adjust_ohlcv_clean_slice_as_of",
    "aggregate_pit_ttm_fundamentals",
    "compute_atomic_factor_for_instrument",
    "compute_causal_beta_as_of",
    "compute_forward_return_for_instrument",
    "compute_spec_sha256",
    "evaluate_upstream_liquidity_gate",
    "get_factor_spec",
    "is_financial_company",
    "list_registered_factors",
    "process_cross_section_date",
    "reject_log_return_columns",
    "resolve_highest_precedence_reason",
    "select_single_track_pit_fundamentals",
    "validate_return_convention",
]

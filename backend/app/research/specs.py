"""
StockPile — Phase 1 Stage 1.4 Canonical Factor Specifications & Static Registry

Implements the immutable 22-field `FactorSpec` contract and static versioned
`FACTOR_REGISTRY` approved in `PHASE1_STAGE_1_4_WORKSTREAM_1_REPORT.md`:
- Strictly static Python definitions verified by deterministic SHA-256 hash.
- Zero runtime string evaluation (`eval()`, `exec()`, `compile()`, `DataFrame.eval()`).
- Strictly one `is_tier_a_primary=True` representative per retained alpha family (`M_TierA = 5`).
- Exact 7-category missingness enum and deterministic classification precedence.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, fields
from enum import Enum
from typing import Any, Literal

FactorFamily = Literal[
    "MOMENTUM",
    "VALUE",
    "QUALITY",
    "LOW_VOL",
    "REVERSAL",
    "LIQUIDITY",
    "OTHER",
]
ProvenanceTier = Literal["synthetic", "local_unverified", "official_feed"]
AdjustmentMode = Literal["total_return", "split_bonus_only", "none"]
ConsolidationPolicy = Literal["consolidated_first_single_track", "not_applicable"]
FinancialSectorPolicy = Literal["retain", "exclude"]
DenominatorPolicy = Literal[
    "positive_only",
    "signed_numerator_positive_denom",
    "both_periods_positive",
    "not_applicable",
]
NormalizationPolicy = Literal["rank_and_zscore_mad", "continuous_only"]
NeutralizationPolicy = Literal["none", "sector_if_ge5", "sector_and_size_ols"]

FACTOR_SPEC_FIELD_COUNT = 22
_SAFE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
_SAFE_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


class MissingReason(str, Enum):
    """Exact 7-category factor missingness classification (never silently coerced to 0)."""

    INELIGIBLE_SECURITY = "INELIGIBLE_SECURITY"
    SUSPENDED_OR_ILLIQUID = "SUSPENDED_OR_ILLIQUID"
    UNSUPPORTED_ACCOUNTING = "UNSUPPORTED_ACCOUNTING"
    INSUFFICIENT_PIT_AVAILABILITY = "INSUFFICIENT_PIT_AVAILABILITY"
    MISSING_SOURCE_DATA = "MISSING_SOURCE_DATA"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    INVALID_DENOMINATOR = "INVALID_DENOMINATOR"


MISSING_REASON_PRECEDENCE: tuple[MissingReason, ...] = (
    MissingReason.INELIGIBLE_SECURITY,
    MissingReason.SUSPENDED_OR_ILLIQUID,
    MissingReason.UNSUPPORTED_ACCOUNTING,
    MissingReason.INSUFFICIENT_PIT_AVAILABILITY,
    MissingReason.MISSING_SOURCE_DATA,
    MissingReason.INSUFFICIENT_HISTORY,
    MissingReason.INVALID_DENOMINATOR,
)


@dataclass(frozen=True)
class FactorSpec:
    """Immutable 22-field canonical specification for a registered research factor."""

    factor_code: str
    version: str
    family: FactorFamily
    display_name: str
    description: str
    is_tier_a_primary: bool
    expected_direction: Literal[-1, 1]
    formula_summary: str
    economic_rationale: str
    data_inputs: tuple[str, ...]
    required_provenance_tier: ProvenanceTier
    adjustment_mode: AdjustmentMode
    lookback_sessions: int
    min_history_bars: int
    min_active_ratio: float
    max_fundamental_age_sessions: int | None
    consolidation_policy: ConsolidationPolicy
    financial_sector_policy: FinancialSectorPolicy
    denominator_policy: DenominatorPolicy
    normalization_policy: NormalizationPolicy
    neutralization_policy: NeutralizationPolicy
    failure_modes_and_limitations: tuple[str, ...]

    def __post_init__(self) -> None:
        if not _SAFE_CODE_RE.match(self.factor_code):
            raise ValueError(f"Unsafe or invalid factor_code={self.factor_code!r}")
        if not _SAFE_VERSION_RE.match(self.version):
            raise ValueError(f"Invalid semantic version={self.version!r}")
        if self.expected_direction not in (-1, 1):
            raise ValueError(f"expected_direction must be -1 or 1, got {self.expected_direction!r}")
        if self.lookback_sessions < 0 or self.min_history_bars < 1:
            raise ValueError("lookback_sessions must be >= 0 and min_history_bars >= 1")
        if not (0.0 < self.min_active_ratio <= 1.0):
            raise ValueError(f"min_active_ratio must lie in (0, 1], got {self.min_active_ratio}")

    def to_spec_22_dict(self) -> dict[str, Any]:
        """Serialize strictly to the canonical 22-field JSON-compatible representation."""
        raw = asdict(self)
        raw["data_inputs"] = list(self.data_inputs)
        raw["failure_modes_and_limitations"] = list(self.failure_modes_and_limitations)
        return raw


if len(fields(FactorSpec)) != FACTOR_SPEC_FIELD_COUNT:
    raise RuntimeError(
        f"FactorSpec must contain exactly {FACTOR_SPEC_FIELD_COUNT} fields, "
        f"found {len(fields(FactorSpec))}"
    )


def compute_spec_sha256(spec: FactorSpec) -> str:
    """Compute deterministic lowercase SHA-256 digest of a canonical `FactorSpec`."""
    payload = json.dumps(spec.to_spec_22_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RegisteredFactor:
    """Static registry entry binding a 22-field `FactorSpec` to its verified digest."""

    spec: FactorSpec
    code_sha256: str
    is_active: bool = True


_CANONICAL_SPECS: tuple[FactorSpec, ...] = (
    FactorSpec(
        factor_code="mom_12_1",
        version="1.0.0",
        family="MOMENTUM",
        display_name="12-1 Month Simple Total-Return Momentum",
        description="Trailing 252-to-21 session simple total-return momentum skipping the recent month.",
        is_tier_a_primary=True,
        expected_direction=1,
        formula_summary="(P_tr[t-21] / P_tr[t-252]) - 1",
        economic_rationale="Intermediate-horizon continuation from behavioral underreaction and slow diffusion.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=252,
        min_history_bars=253,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Post-crisis momentum crashes",
            "Thin <85% active trading bars",
            "Quarantined around RIGHTS/MERGER splits",
        ),
    ),
    FactorSpec(
        factor_code="mom_6_1",
        version="1.0.0",
        family="MOMENTUM",
        display_name="6-1 Month Simple Total-Return Momentum",
        description="Medium-term 126-to-21 session simple total-return momentum sensitivity variant.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="(P_tr[t-21] / P_tr[t-126]) - 1",
        economic_rationale="Tests momentum sensitivity at shorter 6-month formation horizon.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=126,
        min_history_bars=127,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Higher turnover than 12-1 momentum",
            "Post-crisis momentum reversals",
        ),
    ),
    FactorSpec(
        factor_code="mom_sector_rel",
        version="1.0.0",
        family="MOMENTUM",
        display_name="Sector-Relative 12-1 Momentum",
        description="12-1 simple total-return momentum centered by cross-sectional sector median (N_s >= 5).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="mom_12_1[i,t] - median_{j in S(i)}(mom_12_1[j,t])",
        economic_rationale="Isolates intra-industry continuation from aggregate sector rotation.",
        data_inputs=("market_prices", "corporate_actions", "instruments.sector"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=252,
        min_history_bars=253,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Relies on static Instrument.sector without historical classification timeline",
            "Requires sector peer count >= 5 (smaller groups pooled into OTHER)",
        ),
    ),
    FactorSpec(
        factor_code="val_ep_ttm",
        version="1.0.0",
        family="VALUE",
        display_name="PIT Trailing Earnings Yield (E/P)",
        description="Single-track PIT TTM net profit divided by causal daily INR market capitalization.",
        is_tier_a_primary=True,
        expected_direction=1,
        formula_summary="NetProfit_TTM_PIT / MCap_t",
        economic_rationale="Cash-flow valuation premium; retains negative loss-makers cleanly at bottom ranks.",
        data_inputs=("fundamentals", "market_cap_history"),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=260,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="retain",
        denominator_policy="signed_numerator_positive_denom",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Cyclical peak earnings traps",
            "Stale quarterly/annual filings beyond 260 sessions",
        ),
    ),
    FactorSpec(
        factor_code="val_bm_pit",
        version="1.0.0",
        family="VALUE",
        display_name="PIT Book-to-Market Ratio (B/P)",
        description="PIT canonical total equity (or TA - TL fallback) divided by causal INR market capitalization.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="BookEquity_PIT / MCap_t",
        economic_rationale="Classic net-asset value factor free of per-share book_value unit ambiguity.",
        data_inputs=("fundamentals", "market_cap_history"),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="retain",
        denominator_policy="signed_numerator_positive_denom",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Historical cost asset inflation and uncapitalized intangibles",
            "SEBI half-yearly balance sheet staleness",
        ),
    ),
    FactorSpec(
        factor_code="val_fcfp_ttm",
        version="1.0.0",
        family="VALUE",
        display_name="PIT Free Cash Flow Yield (FCF/P)",
        description="Single-track PIT TTM free cash flow divided by INR market capitalization (ex-Financials).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="FCF_TTM_PIT / MCap_t",
        economic_rationale="Measures hard cash generation relative to market equity value.",
        data_inputs=("fundamentals", "market_cap_history"),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="exclude",
        denominator_policy="signed_numerator_positive_denom",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Excluded for Financial Services / banks",
            "Capex lumps and SEBI semi-annual cash-flow cadence",
        ),
    ),
    FactorSpec(
        factor_code="qual_roe_ttm",
        version="1.0.0",
        family="QUALITY",
        display_name="PIT Return on Average Equity (ROE)",
        description="PIT TTM net profit divided by average current and prior-year total equity (both TE > 0).",
        is_tier_a_primary=True,
        expected_direction=1,
        formula_summary="NetProfit_TTM_PIT / avg(TE_t, TE_{t-1y})",
        economic_rationale="Profitability quality per rupee of equity capital with strict positive-equity denominator guard.",
        data_inputs=("fundamentals",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="retain",
        denominator_policy="both_periods_positive",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "High financial leverage can inflate ROE",
            "Excludes firms with non-positive current or prior-year book equity",
        ),
    ),
    FactorSpec(
        factor_code="qual_roce",
        version="1.0.0",
        family="QUALITY",
        display_name="PIT Return on Capital Employed (ROCE)",
        description="PIT TTM EBIT (or operating_profit proxy) divided by (Total Assets - Current Liabilities).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="EBIT_TTM / (TA - CL)",
        economic_rationale="Pre-interest capital efficiency across non-financial operating businesses.",
        data_inputs=("fundamentals",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="exclude",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Excluded for Financial Services",
            "Falls back to operating_profit when explicit EBIT column absent",
        ),
    ),
    FactorSpec(
        factor_code="qual_gp_ta",
        version="1.0.0",
        family="QUALITY",
        display_name="Novy-Marx Gross Profitability (GP/TA)",
        description="PIT TTM gross profit scaled by latest PIT total assets (non-Financials).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="GrossProfit_TTM / TotalAssets_PIT",
        economic_rationale="Clean top-line economic profitability less noisy than bottom-line net accruals.",
        data_inputs=("fundamentals",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="exclude",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Excluded for Financial Services",
            "Missing when filing omits explicit gross_profit",
        ),
    ),
    FactorSpec(
        factor_code="qual_accruals",
        version="1.0.0",
        family="QUALITY",
        display_name="Inverted Cash-Flow Accruals Quality",
        description="Negative Sloan accruals -(NetProfit_TTM - OCF_TTM) / TotalAssets_PIT (higher = cash-backed).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-(NetProfit_TTM - OCF_TTM) / TotalAssets_PIT",
        economic_rationale="Penalizes non-cash accounting earnings relative to realized operating cash flows.",
        data_inputs=("fundamentals",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="exclude",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Excluded for Financial Services",
            "Semi-annual OCF reporting lag relative to quarterly P&L",
        ),
    ),
    FactorSpec(
        factor_code="qual_piotroski",
        version="1.0.0",
        family="QUALITY",
        display_name="PIT Piotroski F-Score (Normalized 0-100)",
        description="Consumes piotroski_f_score_detailed across consecutive annual FY filings requiring >= 5 criteria.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="piotroski_f_score_detailed(curr_fy, prev_fy, eval>=5).normalized_score_0_100",
        economic_rationale="9-signal fundamental health screen preventing 0-score inflation on partial filings.",
        data_inputs=("fundamentals",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="retain",
        denominator_policy="not_applicable",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Discrete 0-100 buckets induce heavy cross-sectional ties",
            "Requires >= 2 annual filings on single consolidation track with >= 5/9 criteria",
        ),
    ),
    FactorSpec(
        factor_code="low_vol_60d",
        version="1.0.0",
        family="LOW_VOL",
        display_name="60-Session Inverted Realized Volatility",
        description="Negative annualized 60d simple daily total-return volatility with 80% nonzero-volume active gate.",
        is_tier_a_primary=True,
        expected_direction=1,
        formula_summary="-(std(r_1d[t-59:t+1], ddof=1) * sqrt(252))",
        economic_rationale="Low-volatility anomaly; requires residualized beta test to separate idiosyncratic effect.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=60,
        min_history_bars=61,
        min_active_ratio=0.80,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Heavily correlated with low equity beta unless checked against R_resid",
            "Zero-variance halted stocks excluded via std > 1e-6 and volume >= 48/60 gate",
        ),
    ),
    FactorSpec(
        factor_code="low_vol_20d",
        version="1.0.0",
        family="LOW_VOL",
        display_name="20-Session Inverted Realized Volatility",
        description="Short-window 20d realized volatility sensitivity variant inside LOW_VOL family.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-(std(r_1d[t-19:t+1], ddof=1) * sqrt(252))",
        economic_rationale="Assesses responsiveness of low-volatility anomaly over 1-month windows.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=20,
        min_history_bars=21,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Higher sampling noise in 20d variance estimate",
            "Higher portfolio turnover than 60d/252d variants",
        ),
    ),
    FactorSpec(
        factor_code="low_vol_252d",
        version="1.0.0",
        family="LOW_VOL",
        display_name="252-Session Inverted Realized Volatility",
        description="Annual 252d realized volatility sensitivity variant inside LOW_VOL family.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-(std(r_1d[t-251:t+1], ddof=1) * sqrt(252))",
        economic_rationale="Slow-moving structural volatility baseline less sensitive to transient shocks.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=252,
        min_history_bars=253,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Slow reaction during sudden regime shifts",
            "Conflated with structural beta unless tested vs R_resid",
        ),
    ),
    FactorSpec(
        factor_code="rev_1m",
        version="1.0.0",
        family="REVERSAL",
        display_name="1-Month (20-21d) Short-Term Reversal",
        description="Negative 21-session simple total return over [t-21..t] subject to liquidity gate.",
        is_tier_a_primary=True,
        expected_direction=1,
        formula_summary="-(P_tr[t] / P_tr[t-21] - 1)",
        economic_rationale="Liquidity-provision and short-horizon mean reversion inside liquid names.",
        data_inputs=("market_prices", "corporate_actions", "market_cap_history"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=21,
        min_history_bars=22,
        min_active_ratio=0.90,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Severe STT/stamp/slippage turnover drag",
            "Daily close bounce sensitivity on lower-liquidity shares",
        ),
    ),
    FactorSpec(
        factor_code="rev_5d",
        version="1.0.0",
        family="REVERSAL",
        display_name="5-Day Reversal (Turnover Stress Diagnostic Only)",
        description="Negative 5-session simple total return permitted solely as a turnover/cost stress diagnostic.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-(P_tr[t] / P_tr[t-5] - 1)",
        economic_rationale="Diagnostic benchmark quantifying Indian delivery STT & slippage erosion on ultra-short signals.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=5,
        min_history_bars=6,
        min_active_ratio=0.90,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Stress diagnostic only — prohibited as a standalone alpha candidate",
            "Subject to daily EOD microstructure bounce without bid-ask spread quotes",
        ),
    ),
    FactorSpec(
        factor_code="liq_amihud",
        version="1.0.0",
        family="LIQUIDITY",
        display_name="Amihud Illiquidity (20d Control)",
        description="20-session mean |r_1d| / turnover_inr evaluated strictly inside liquid gate.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="mean(|r_1d[d]| / turnover_inr[d], 20d)",
        economic_rationale="Secondary illiquidity characteristic/control strictly conditional on ADV/ADTV gate survival.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=20,
        min_history_bars=21,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="none",
        failure_modes_and_limitations=(
            "Control/diagnostic characteristic only",
            "Falls back to close*volume when turnover_inr absent (flagged in diagnostics)",
        ),
    ),
    FactorSpec(
        factor_code="size_ln_mcap",
        version="1.0.0",
        family="OTHER",
        display_name="Inverted Log Market Cap (-ln MCap)",
        description="Negative natural logarithm of daily PIT INR market capitalization (SMB control).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-ln(MCap_t)",
        economic_rationale="Captures small-cap exposure and serves as explicit regression size control.",
        data_inputs=("market_cap_history",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="none",
        failure_modes_and_limitations=(
            "Stale MarketCapHistory beyond 5 sessions rejected",
            "Microcap capacity constrained by ADTV participation limits",
        ),
    ),
    FactorSpec(
        factor_code="inv_asset_growth",
        version="1.0.0",
        family="OTHER",
        display_name="Conservative Asset Growth (Inverted YoY TA Growth)",
        description="-(TA_t - TA_{t-1y}) / TA_{t-1y} across same-track PIT snapshots 300-430d apart (non-Financials).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-(TA_t - TA_{t-1y}) / TA_{t-1y}",
        economic_rationale="Investment factor penalizing aggressive balance-sheet expansion / capex overreach.",
        data_inputs=("fundamentals",),
        required_provenance_tier="local_unverified",
        adjustment_mode="none",
        lookback_sessions=0,
        min_history_bars=1,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=320,
        consolidation_policy="consolidated_first_single_track",
        financial_sector_policy="exclude",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Excluded for Financial Services",
            "Excluded over M&A/MERGER windows lacking conversion adjustment",
        ),
    ),
    FactorSpec(
        factor_code="beta_252d",
        version="1.0.0",
        family="OTHER",
        display_name="Inverted 252d Rolling Market Beta",
        description="-Cov(r_i, r_bm)/Var(r_bm) over [t-251:t+1] requiring >= 120 paired 1d returns (>= 121 bars).",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="-Cov(r_i, r_bm) / Var(r_bm)",
        economic_rationale="Betting-against-beta defensive tilt and exact causal beta series for R_resid.",
        data_inputs=("market_prices", "corporate_actions", "market_indices"),
        required_provenance_tier="local_unverified",
        adjustment_mode="total_return",
        lookback_sessions=252,
        min_history_bars=121,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="none",
        failure_modes_and_limitations=(
            "Requires >= 120 paired equity/benchmark simple daily returns",
            "Thin-trading asynchronous beta bias if active days < 85%",
        ),
    ),
    FactorSpec(
        factor_code="div_yield_ttm",
        version="1.0.0",
        family="OTHER",
        display_name="Split-Aligned Trailing 12M Dividend Yield",
        description="Trailing 365d cash dividends scaled by cumulative post-dividend split multiplier over raw close.",
        is_tier_a_primary=False,
        expected_direction=1,
        formula_summary="sum_{e_d in (t-365d, t]}(D_{i,e_d} * prod_{e_d <= e_s <= t} R_s^{-1}) / P_raw(t)",
        economic_rationale="Cash return yield explicitly preserving 0.0 for non-dividend active issuers.",
        data_inputs=("market_prices", "corporate_actions"),
        required_provenance_tier="local_unverified",
        adjustment_mode="split_bonus_only",
        lookback_sessions=252,
        min_history_bars=253,
        min_active_ratio=0.85,
        max_fundamental_age_sessions=None,
        consolidation_policy="not_applicable",
        financial_sector_policy="retain",
        denominator_policy="positive_only",
        normalization_policy="rank_and_zscore_mad",
        neutralization_policy="sector_if_ge5",
        failure_modes_and_limitations=(
            "Seasonality around interim/final ex-dividend dates",
            "Requires 365d listing history so 0.0 denotes zero paid dividends rather than uninitialized window",
        ),
    ),
)


def _build_registry() -> dict[tuple[str, str], RegisteredFactor]:
    registry: dict[tuple[str, str], RegisteredFactor] = {}
    tier_a_families: dict[str, str] = {}
    for spec in _CANONICAL_SPECS:
        key = (spec.factor_code, spec.version)
        if key in registry:
            raise RuntimeError(f"Duplicate FactorSpec key in registry: {key}")
        if spec.is_tier_a_primary:
            if spec.family in tier_a_families:
                raise RuntimeError(
                    f"Family {spec.family} has multiple Tier A primaries: "
                    f"{tier_a_families[spec.family]} and {spec.factor_code}"
                )
            tier_a_families[spec.family] = spec.factor_code
        registry[key] = RegisteredFactor(spec=spec, code_sha256=compute_spec_sha256(spec))
    return registry


FACTOR_REGISTRY: dict[tuple[str, str], RegisteredFactor] = _build_registry()


def get_factor_spec(factor_code: str, version: str = "1.0.0") -> RegisteredFactor:
    """Resolve a factor strictly from static `FACTOR_REGISTRY` (no dynamic expressions)."""
    if not isinstance(factor_code, str) or not _SAFE_CODE_RE.match(factor_code.strip()):
        raise ValueError(f"Dynamic or invalid factor_code rejected: {factor_code!r}")
    if not isinstance(version, str) or not _SAFE_VERSION_RE.match(version.strip()):
        raise ValueError(f"Invalid factor version rejected: {version!r}")
    key = (factor_code.strip(), version.strip())
    entry = FACTOR_REGISTRY.get(key)
    if entry is None:
        raise KeyError(f"Unregistered factor specification: {key}")
    return entry


def list_registered_factors(*, active_only: bool = True) -> list[RegisteredFactor]:
    """Return ordered list of all statically registered factors."""
    items = list(FACTOR_REGISTRY.values())
    if active_only:
        items = [item for item in items if item.is_active]
    return items

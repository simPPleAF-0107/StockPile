"""
StockPile — Stage 1.3 Versioned Indian Trading Cost & Causal Slippage Models

Preserves Stage 0.5 `PaperBroker` / `IndianTradingCosts` exact Decimal rounding
(`FEE_QUANT`, `PRICE_QUANT`, `CASH_QUANT`, `ROUND_HALF_UP`), adds explicit
versioned cost schedules (`india_delivery_configurable_v1` default and
`stage05_paper_v1` compatibility), and models causal next-open slippage.
"""
from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from backend.app.backtesting.types import CostConfig, SlippageConfig
from backend.app.portfolio.manager import (
    CASH_QUANT,
    FEE_QUANT,
    PRICE_QUANT,
    IndianTradingCosts,
    quantize_decimal,
)

COST_SCHEDULE_EFFECTIVE_DATE = date(2024, 10, 1)


@dataclass(frozen=True)
class CostBreakdown:
    """Six-decimal statutory/broker fee breakdown plus 2-decimal cash settlement."""

    brokerage: Decimal
    stt: Decimal
    exchange_charges: Decimal
    sebi_fee: Decimal
    gst: Decimal
    stamp_duty: Decimal
    other_charges: Decimal
    total: Decimal
    gross_amount: Decimal
    net_cash_delta: Decimal


@dataclass(frozen=True)
class CostSchedule:
    """Versioned, explicit, auditable Indian equity delivery fee schedule.

    Note: `is_verified_exchange_tariff=False` explicitly marks configurable research
    assumptions; verify against live NSE/BSE/CDSL/broker tariff circulars before any
    production or live deployment.
    """

    version: str
    effective_date: date
    provenance: str
    is_verified_exchange_tariff: bool
    brokerage_mode: Literal["zero", "flat", "capped_pct", "floor_pct"]
    flat_brokerage_inr: Decimal
    brokerage_pct: Decimal
    brokerage_cap_inr: Decimal | None
    stt_buy_pct: Decimal
    stt_sell_pct: Decimal
    exchange_charges_pct: Decimal
    sebi_fee_pct: Decimal
    gst_pct: Decimal
    stamp_duty_buy_pct: Decimal
    dp_charge_per_sell_inr: Decimal
    dp_charge_subject_to_gst: bool = False
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("CostSchedule version must be non-empty")
        if not self.provenance.strip():
            raise ValueError("CostSchedule provenance must be non-empty")
        required_rates = {
            "flat_brokerage_inr": self.flat_brokerage_inr,
            "brokerage_pct": self.brokerage_pct,
            "stt_buy_pct": self.stt_buy_pct,
            "stt_sell_pct": self.stt_sell_pct,
            "exchange_charges_pct": self.exchange_charges_pct,
            "sebi_fee_pct": self.sebi_fee_pct,
            "gst_pct": self.gst_pct,
            "stamp_duty_buy_pct": self.stamp_duty_buy_pct,
            "dp_charge_per_sell_inr": self.dp_charge_per_sell_inr,
        }
        for name, val in required_rates.items():
            if not isinstance(val, Decimal) or not val.is_finite() or val < Decimal("0"):
                raise ValueError(f"CostSchedule rate '{name}' must be finite non-negative Decimal, got {val!r}")
        for pct_name in (
            "brokerage_pct",
            "stt_buy_pct",
            "stt_sell_pct",
            "exchange_charges_pct",
            "sebi_fee_pct",
            "gst_pct",
            "stamp_duty_buy_pct",
        ):
            if required_rates[pct_name] > Decimal("1"):
                raise ValueError(f"CostSchedule percentage '{pct_name}' cannot exceed 1.0, got {required_rates[pct_name]!r}")
        if self.brokerage_mode == "capped_pct":
            if (
                self.brokerage_cap_inr is None
                or not self.brokerage_cap_inr.is_finite()
                or self.brokerage_cap_inr <= Decimal("0")
            ):
                raise ValueError("brokerage_mode='capped_pct' requires positive finite brokerage_cap_inr")
        elif self.brokerage_cap_inr is not None and (
            not self.brokerage_cap_inr.is_finite() or self.brokerage_cap_inr < Decimal("0")
        ):
            raise ValueError("brokerage_cap_inr must be finite non-negative when provided")

    @classmethod
    def from_config(cls, config: CostConfig) -> CostSchedule:
        """Build a validated CostSchedule from a preset plus explicit overrides."""
        if config.preset == "stage05_paper_v1":
            defaults = {
                "version": "stage05_paper_v1",
                "effective_date": date(2024, 1, 1),
                "provenance": "Stage 0.5 PaperBroker parity (IndianTradingCosts(flat_brokerage=0.0))",
                "is_verified_exchange_tariff": False,
                "brokerage_mode": "zero",
                "flat_brokerage_inr": Decimal("0.000000"),
                "brokerage_pct": Decimal("0.000000"),
                "brokerage_cap_inr": None,
                "stt_buy_pct": Decimal("0.000000"),
                "stt_sell_pct": Decimal("0.001000"),
                "exchange_charges_pct": Decimal("0.0000345"),
                "sebi_fee_pct": Decimal("0.0000010"),
                "gst_pct": Decimal("0.180000"),
                "stamp_duty_buy_pct": Decimal("0.000150"),
                "dp_charge_per_sell_inr": Decimal("0.000000"),
                "dp_charge_subject_to_gst": False,
                "notes": (
                    "Parity preset matching Stage 0.5 PaperBroker (0% buy STT, 0.1% sell STT).",
                    "Configurable research assumption; not an official exchange tariff table.",
                ),
            }
        elif config.preset == "india_delivery_configurable_v1":
            defaults = {
                "version": "india_delivery_configurable_v1",
                "effective_date": COST_SCHEDULE_EFFECTIVE_DATE,
                "provenance": "Configurable Indian equity delivery research schedule (v1)",
                "is_verified_exchange_tariff": False,
                "brokerage_mode": "zero",
                "flat_brokerage_inr": Decimal("0.000000"),
                "brokerage_pct": Decimal("0.000000"),
                "brokerage_cap_inr": None,
                "stt_buy_pct": Decimal("0.001000"),
                "stt_sell_pct": Decimal("0.001000"),
                "exchange_charges_pct": Decimal("0.0000307"),
                "sebi_fee_pct": Decimal("0.0000010"),
                "gst_pct": Decimal("0.180000"),
                "stamp_duty_buy_pct": Decimal("0.000150"),
                "dp_charge_per_sell_inr": Decimal("0.000000"),
                "dp_charge_subject_to_gst": False,
                "notes": (
                    "Models symmetric 0.10% BUY and SELL delivery STT assumption.",
                    "Exchange txn (0.00307% assumption) and DP sell charge (default INR 0.00; set explicitly if modeling CDSL/NSDL debit) are configurable research assumptions.",
                    "Rates are not claimed as live exchange-verified tariffs without independent verification.",
                ),
            }
        else:
            raise ValueError(f"Unsupported cost preset: {config.preset!r}")

        def _dec(val: Decimal | None, default_val: Decimal) -> Decimal:
            if val is None:
                return default_val
            if isinstance(val, bool):
                raise ValueError("Cost override cannot be boolean")
            return quantize_decimal(val, Decimal("0.0000001"))

        cap_val = config.brokerage_cap_inr if config.brokerage_cap_inr is not None else defaults["brokerage_cap_inr"]
        return cls(
            version=str(defaults["version"]),
            effective_date=defaults["effective_date"],  # type: ignore[arg-type]
            provenance=str(defaults["provenance"]),
            is_verified_exchange_tariff=bool(defaults["is_verified_exchange_tariff"]),
            brokerage_mode=config.brokerage_mode or defaults["brokerage_mode"],  # type: ignore[arg-type]
            flat_brokerage_inr=_dec(config.flat_brokerage_inr, defaults["flat_brokerage_inr"]),  # type: ignore[arg-type]
            brokerage_pct=_dec(config.brokerage_pct, defaults["brokerage_pct"]),  # type: ignore[arg-type]
            brokerage_cap_inr=(
                quantize_decimal(cap_val, FEE_QUANT) if cap_val is not None else None  # type: ignore[arg-type]
            ),
            stt_buy_pct=_dec(config.stt_buy_pct, defaults["stt_buy_pct"]),  # type: ignore[arg-type]
            stt_sell_pct=_dec(config.stt_sell_pct, defaults["stt_sell_pct"]),  # type: ignore[arg-type]
            exchange_charges_pct=_dec(config.exchange_charges_pct, defaults["exchange_charges_pct"]),  # type: ignore[arg-type]
            sebi_fee_pct=_dec(config.sebi_fee_pct, defaults["sebi_fee_pct"]),  # type: ignore[arg-type]
            gst_pct=_dec(config.gst_pct, defaults["gst_pct"]),  # type: ignore[arg-type]
            stamp_duty_buy_pct=_dec(config.stamp_duty_buy_pct, defaults["stamp_duty_buy_pct"]),  # type: ignore[arg-type]
            dp_charge_per_sell_inr=_dec(config.dp_charge_per_sell_inr, defaults["dp_charge_per_sell_inr"]),  # type: ignore[arg-type]
            dp_charge_subject_to_gst=(
                config.dp_charge_subject_to_gst
                if config.dp_charge_subject_to_gst is not None
                else bool(defaults["dp_charge_subject_to_gst"])
            ),
            notes=defaults["notes"],  # type: ignore[arg-type]
        )

    def _matches_stage05_paper(self) -> bool:
        return (
            self.version == "stage05_paper_v1"
            and self.brokerage_mode in ("zero", "floor_pct")
            and self.stt_buy_pct == Decimal("0")
            and self.dp_charge_per_sell_inr == Decimal("0")
        )

    def _compute_brokerage(self, turnover: Decimal, quantity: int) -> Decimal:
        if quantity <= 0 or self.brokerage_mode == "zero":
            return Decimal("0.000000")
        if self.brokerage_mode == "flat":
            return quantize_decimal(self.flat_brokerage_inr, FEE_QUANT)
        if self.brokerage_mode == "capped_pct":
            assert self.brokerage_cap_inr is not None
            return quantize_decimal(
                min(self.brokerage_cap_inr, turnover * self.brokerage_pct),
                FEE_QUANT,
            )
        if self.brokerage_mode == "floor_pct":
            return quantize_decimal(
                max(self.flat_brokerage_inr, turnover * self.brokerage_pct),
                FEE_QUANT,
            )
        raise ValueError(f"Unsupported brokerage_mode={self.brokerage_mode!r}")

    @staticmethod
    def _validate_inputs(price: Decimal | float | int | str, quantity: int) -> tuple[Decimal, int]:
        if isinstance(quantity, bool) or not isinstance(quantity, numbers.Integral) or int(quantity) <= 0:
            raise ValueError(f"Positive whole-share integer quantity required, got {quantity!r}")
        p = price if isinstance(price, Decimal) else Decimal(str(price))
        if not p.is_finite() or p <= 0:
            raise ValueError(f"Positive finite fill price required, got {price!r}")
        return quantize_decimal(p, PRICE_QUANT), int(quantity)

    def compute_charges(
        self,
        side: Literal["BUY", "SELL"],
        fill_price: Decimal | float | int | str,
        quantity: int,
    ) -> CostBreakdown:
        """Compute exact 6-decimal statutory/broker charges and 2-decimal cash settlement."""
        px, qty = self._validate_inputs(fill_price, quantity)
        gross = px * Decimal(qty)

        if self._matches_stage05_paper():
            legacy_model = IndianTradingCosts(
                flat_brokerage=float(self.flat_brokerage_inr),
                brokerage_pct=float(self.brokerage_pct),
                stt_delivery_sell_pct=float(self.stt_sell_pct),
                exchange_charges_pct=float(self.exchange_charges_pct),
                sebi_fee_pct=float(self.sebi_fee_pct),
                gst_pct=float(self.gst_pct),
                stamp_duty_buy_pct=float(self.stamp_duty_buy_pct),
            )
            dec = (
                legacy_model.compute_buy_decimal(px, qty)
                if side == "BUY"
                else legacy_model.compute_sell_decimal(px, qty)
            )
            net_delta = (
                -quantize_decimal(gross + dec.total, CASH_QUANT)
                if side == "BUY"
                else quantize_decimal(gross - dec.total, CASH_QUANT)
            )
            return CostBreakdown(
                brokerage=dec.brokerage,
                stt=dec.stt,
                exchange_charges=dec.exchange_charges,
                sebi_fee=dec.sebi_fee,
                gst=dec.gst,
                stamp_duty=dec.stamp_duty,
                other_charges=Decimal("0.000000"),
                total=dec.total,
                gross_amount=gross,
                net_cash_delta=net_delta,
            )

        brokerage = self._compute_brokerage(gross, qty)
        stt_rate = self.stt_buy_pct if side == "BUY" else self.stt_sell_pct
        stt = quantize_decimal(gross * stt_rate, FEE_QUANT)
        exchange_charges = quantize_decimal(gross * self.exchange_charges_pct, FEE_QUANT)
        sebi_fee = quantize_decimal(gross * self.sebi_fee_pct, FEE_QUANT)
        other_charges = (
            quantize_decimal(self.dp_charge_per_sell_inr, FEE_QUANT)
            if side == "SELL"
            else Decimal("0.000000")
        )
        taxable = brokerage + exchange_charges + sebi_fee + (
            other_charges if self.dp_charge_subject_to_gst else Decimal("0.000000")
        )
        gst = quantize_decimal(taxable * self.gst_pct, FEE_QUANT)
        stamp_duty = (
            quantize_decimal(gross * self.stamp_duty_buy_pct, FEE_QUANT)
            if side == "BUY"
            else Decimal("0.000000")
        )
        total = quantize_decimal(
            brokerage + stt + exchange_charges + sebi_fee + gst + stamp_duty + other_charges,
            FEE_QUANT,
        )
        net_delta = (
            -quantize_decimal(gross + total, CASH_QUANT)
            if side == "BUY"
            else quantize_decimal(gross - total, CASH_QUANT)
        )
        return CostBreakdown(
            brokerage=brokerage,
            stt=stt,
            exchange_charges=exchange_charges,
            sebi_fee=sebi_fee,
            gst=gst,
            stamp_duty=stamp_duty,
            other_charges=other_charges,
            total=total,
            gross_amount=gross,
            net_cash_delta=net_delta,
        )

    def to_assumptions_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "effective_date": self.effective_date.isoformat(),
            "provenance": self.provenance,
            "is_verified_exchange_tariff": self.is_verified_exchange_tariff,
            "brokerage_mode": self.brokerage_mode,
            "flat_brokerage_inr": str(self.flat_brokerage_inr),
            "brokerage_pct": str(self.brokerage_pct),
            "brokerage_cap_inr": str(self.brokerage_cap_inr) if self.brokerage_cap_inr is not None else None,
            "stt_buy_pct": str(self.stt_buy_pct),
            "stt_sell_pct": str(self.stt_sell_pct),
            "exchange_charges_pct": str(self.exchange_charges_pct),
            "sebi_fee_pct": str(self.sebi_fee_pct),
            "gst_pct": str(self.gst_pct),
            "stamp_duty_buy_pct": str(self.stamp_duty_buy_pct),
            "dp_charge_per_sell_inr": str(self.dp_charge_per_sell_inr),
            "dp_charge_subject_to_gst": self.dp_charge_subject_to_gst,
            "notes": list(self.notes),
        }


class SlippageModel:
    """Deterministic causal slippage model for next-session open execution."""

    VERSION = "slippage-causal-v1.0"

    def __init__(self, config: SlippageConfig | None = None):
        cfg = config or SlippageConfig()
        if cfg.model not in ("fixed_bps", "volume_impact"):
            raise ValueError(f"Unsupported slippage model: {cfg.model!r}")
        for attr_name, val in (
            ("base_bps", cfg.base_bps),
            ("impact_coeff_bps", cfg.impact_coeff_bps),
            ("max_slippage_bps", cfg.max_slippage_bps),
        ):
            if not isinstance(val, Decimal) or not val.is_finite() or val < Decimal("0"):
                raise ValueError(f"Slippage '{attr_name}' must be finite non-negative Decimal, got {val!r}")
        if cfg.base_bps > cfg.max_slippage_bps:
            raise ValueError("Slippage base_bps cannot exceed max_slippage_bps")
        self.config = cfg

    def compute_fill_price(
        self,
        side: Literal["BUY", "SELL"],
        open_price: Decimal,
        quantity: int,
        *,
        causal_adv_20: Decimal | None = None,
        lower_circuit: Decimal | None = None,
        upper_circuit: Decimal | None = None,
    ) -> tuple[Decimal, Decimal]:
        """Return `(fill_price_4dec, total_slippage_inr_6dec)` using only causal inputs."""
        if not open_price.is_finite() or open_price <= Decimal("0"):
            raise ValueError(f"Open price must be positive finite, got {open_price!r}")
        if quantity <= 0:
            raise ValueError(f"Quantity must be positive, got {quantity!r}")

        order_p = quantize_decimal(open_price, PRICE_QUANT)
        slip_bps = self.config.base_bps

        if self.config.model == "volume_impact":
            if causal_adv_20 is None or not causal_adv_20.is_finite() or causal_adv_20 <= Decimal("0"):
                raise ValueError(
                    "volume_impact slippage requires positive causal ADV_20 prior to execution"
                )
            ratio = float(Decimal(quantity) / causal_adv_20)
            impact = self.config.impact_coeff_bps * Decimal(str(math.sqrt(max(0.0, ratio))))
            slip_bps = min(self.config.max_slippage_bps, self.config.base_bps + impact)

        slip_frac = slip_bps / Decimal("10000")
        raw_fill = (
            order_p * (Decimal("1") + slip_frac)
            if side == "BUY"
            else order_p * (Decimal("1") - slip_frac)
        )
        fill_p = quantize_decimal(raw_fill, PRICE_QUANT)

        if self.config.clamp_to_circuits:
            if side == "BUY" and upper_circuit is not None:
                fill_p = min(fill_p, quantize_decimal(upper_circuit, PRICE_QUANT))
            if side == "SELL" and lower_circuit is not None:
                fill_p = max(fill_p, quantize_decimal(lower_circuit, PRICE_QUANT))
            if upper_circuit is not None and lower_circuit is not None:
                fill_p = min(
                    max(fill_p, quantize_decimal(lower_circuit, PRICE_QUANT)),
                    quantize_decimal(upper_circuit, PRICE_QUANT),
                )

        if fill_p <= Decimal("0"):
            raise ValueError(f"Simulated fill price became non-positive ({fill_p}) after slippage")

        slippage_inr = quantize_decimal(abs(fill_p - order_p) * Decimal(quantity), FEE_QUANT)
        return fill_p, slippage_inr

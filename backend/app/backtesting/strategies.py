"""
StockPile — Stage 1.3 Causal Backtesting Strategy Interface & Built-In Strategies

Every strategy operates strictly on a `PointInTimeMarketView(as_of=t_k)` and
current `PortfolioLedger` state, returning `SignalIntent`s for `t_{k+1}` open.
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from datetime import date
from decimal import Decimal
from typing import Any

import pandas as pd

from backend.app.config import settings
from backend.app.engines.quant.factors import MomentumStrategy
from backend.app.engines.technical.engine import TechnicalAnalyzer, rsi, sma
from backend.app.portfolio.manager import PRICE_QUANT, quantize_decimal

from .data_loader import PointInTimeMarketView
from .execution import PortfolioLedger
from .types import BacktestConfig, ExitReason, SignalIntent

ALLOWED_STRATEGIES = frozenset(
    {
        "buy_and_hold",
        "sma_crossover",
        "rsi_mean_reversion",
        "momentum_top_n",
        "technical_score",
    }
)


def _compute_conservative_buy_qty(
    *,
    close_price: Decimal,
    stop_loss: Decimal | None,
    budget_cash: Decimal,
    portfolio_value: Decimal,
    existing_stock_val: Decimal,
    config: BacktestConfig,
    max_stock_pct: Decimal,
    max_risk_pct: Decimal,
    min_cash_reserve_pct: Decimal,
) -> int:
    """Determine whole-share integer quantity respecting stock, risk, and reserve caps."""
    if close_price <= Decimal("0") or budget_cash <= Decimal("0") or portfolio_value <= Decimal("0"):
        return 0

    reserve = portfolio_value * min_cash_reserve_pct if config.enforce_risk_gates else Decimal("0")
    spendable = max(Decimal("0"), budget_cash - reserve)
    # Leave small deterministic fee/slippage cushion so next-open fill avoids cash shortfall
    effective_px = close_price * Decimal("1.005")
    qty_cash = int(spendable // effective_px)

    if config.enforce_risk_gates:
        max_stock_val = portfolio_value * max_stock_pct
        room_val = max(Decimal("0"), max_stock_val - existing_stock_val)
        qty_alloc = int(room_val // effective_px)
        if stop_loss is not None and stop_loss < close_price:
            # Cushion expected next-open entry for minor gap/slippage without weakening RiskEngine gates
            cushioned_risk_per_share = effective_px - stop_loss
            risk_budget = portfolio_value * max_risk_pct
            qty_risk = int(risk_budget // cushioned_risk_per_share)
            return max(0, min(qty_cash, qty_alloc, qty_risk))
        return max(0, min(qty_cash, qty_alloc))

    return max(0, qty_cash)


class BacktestStrategy(ABC):
    """Abstract base interface for deterministic, causal backtest strategies."""

    name: str = "base"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = self.validate_params(params or {})

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        return dict(params)

    @abstractmethod
    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        """Generate entry/exit intents at `market_view.as_of_date` close."""


def _risk_limits_from_config(config: BacktestConfig) -> tuple[Decimal, Decimal, Decimal]:
    rp = config.risk_params or {}
    stock_pct = Decimal(str(rp.get("max_single_stock_pct", settings.max_single_stock_pct))) / Decimal("100")
    risk_pct = Decimal(str(rp.get("max_risk_per_position_pct", settings.max_risk_per_position_pct))) / Decimal("100")
    cash_pct = Decimal(str(rp.get("min_cash_reserve_pct", settings.min_cash_reserve_pct))) / Decimal("100")
    return stock_pct, risk_pct, cash_pct


def _current_portfolio_nav(market_view: PointInTimeMarketView, ledger: PortfolioLedger) -> Decimal:
    invested = Decimal("0.00")
    for iid, lots in ledger.lots_by_instrument.items():
        qty = sum(lot.remaining_quantity for lot in lots)
        if qty <= 0:
            continue
        bar = market_view.get_raw_bar(iid, market_view.as_of_date) or market_view.get_latest_raw_bar(iid)
        px = bar.close if bar is not None else lots[0].split_adjusted_entry_price
        invested += px * Decimal(qty)
    return ledger.total_cash_balance + ledger.total_dividend_receivable + invested


def _stop_loss_price(close_px: Decimal, stop_loss_pct: float | None) -> Decimal | None:
    if stop_loss_pct is None or stop_loss_pct <= 0.0:
        return None
    return quantize_decimal(close_px * (Decimal("1") - Decimal(str(stop_loss_pct))), PRICE_QUANT)


class BuyAndHoldStrategy(BacktestStrategy):
    """Equal-weight initial entry across eligible universe, held through end of window."""

    name = "buy_and_hold"

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        stop_pct = params.get("stop_loss_pct", 0.025)
        if stop_pct is not None and (not isinstance(stop_pct, int | float) or not (0.0 < float(stop_pct) < 1.0)):
            raise ValueError("stop_loss_pct must lie in (0, 1) or be None")
        return {"stop_loss_pct": float(stop_pct) if stop_pct is not None else None}

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        # Only enter if no open lots and no prior closed trades (pure buy-and-hold)
        if ledger.lots_by_instrument or ledger.closed_trades:
            return []

        eligible = market_view.eligible_instrument_ids()
        candidates: list[tuple[int, Decimal]] = []
        for iid in eligible:
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is not None and not bar.is_suspended and bar.volume > 0:
                candidates.append((iid, bar.close))
        if not candidates:
            return []

        nav = _current_portfolio_nav(market_view, ledger)
        max_stock_pct, max_risk_pct, min_cash_pct = _risk_limits_from_config(config)
        per_stock_budget = ledger.settled_cash / Decimal(len(candidates))

        intents: list[SignalIntent] = []
        for iid, close_px in candidates:
            stop_px = _stop_loss_price(close_px, self.params["stop_loss_pct"])
            qty = _compute_conservative_buy_qty(
                close_price=close_px,
                stop_loss=stop_px,
                budget_cash=per_stock_budget,
                portfolio_value=nav,
                existing_stock_val=Decimal("0"),
                config=config,
                max_stock_pct=max_stock_pct,
                max_risk_pct=max_risk_pct,
                min_cash_reserve_pct=min_cash_pct,
            )
            if qty > 0:
                intents.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="BUY",
                        quantity=qty,
                        stop_loss=stop_px,
                        signal_score=100.0,
                        reason="Initial buy-and-hold allocation",
                    )
                )
        return intents


class SMACrossoverStrategy(BacktestStrategy):
    """Causal moving-average crossover using Stage 0.3 `sma` on split-adjusted closes."""

    name = "sma_crossover"

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        fast = int(params.get("fast_period", 20))
        slow = int(params.get("slow_period", 50))
        stop_pct = params.get("stop_loss_pct", 0.025)
        if fast < 2 or slow <= fast:
            raise ValueError("Require 2 <= fast_period < slow_period")
        if stop_pct is not None and (not isinstance(stop_pct, int | float) or not (0.0 < float(stop_pct) < 1.0)):
            raise ValueError("stop_loss_pct must lie in (0, 1) or be None")
        return {
            "fast_period": fast,
            "slow_period": slow,
            "stop_loss_pct": float(stop_pct) if stop_pct is not None else None,
        }

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        fast_p = self.params["fast_period"]
        slow_p = self.params["slow_period"]
        max_stock_pct, max_risk_pct, min_cash_pct = _risk_limits_from_config(config)
        nav = _current_portfolio_nav(market_view, ledger)

        sells: list[SignalIntent] = []
        buys: list[SignalIntent] = []
        candidate_ids = sorted(
            set(market_view.eligible_instrument_ids()) | set(ledger.lots_by_instrument.keys())
        )

        for iid in candidate_ids:
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is None or bar.is_suspended:
                continue
            adj_df = market_view.get_adjusted_ohlcv(iid, mode="split_bonus_only")
            if len(adj_df) < slow_p:
                continue
            closes = pd.Series(adj_df["close"].astype(float).values)
            fast_s = sma(closes, fast_p)
            slow_s = sma(closes, slow_p)
            f_now, s_now = fast_s.iloc[-1], slow_s.iloc[-1]
            if pd.isna(f_now) or pd.isna(s_now):
                continue

            held_qty = ledger.held_quantity(iid)
            if held_qty > 0:
                if float(f_now) < float(s_now):
                    sells.append(
                        SignalIntent(
                            instrument_id=iid,
                            side="SELL",
                            close_position=True,
                            reason=f"SMA({fast_p}) < SMA({slow_p})",
                            exit_reason=ExitReason.SIGNAL,
                        )
                    )
            elif market_view.is_eligible(iid):
                if float(f_now) > float(s_now):
                    stop_px = _stop_loss_price(bar.close, self.params["stop_loss_pct"])
                    qty = _compute_conservative_buy_qty(
                        close_price=bar.close,
                        stop_loss=stop_px,
                        budget_cash=ledger.settled_cash,
                        portfolio_value=nav,
                        existing_stock_val=Decimal("0"),
                        config=config,
                        max_stock_pct=max_stock_pct,
                        max_risk_pct=max_risk_pct,
                        min_cash_reserve_pct=min_cash_pct,
                    )
                    if qty > 0:
                        spread_pct = (float(f_now) - float(s_now)) / float(s_now) * 100.0
                        buys.append(
                            SignalIntent(
                                instrument_id=iid,
                                side="BUY",
                                quantity=qty,
                                stop_loss=stop_px,
                                signal_score=spread_pct,
                                reason=f"SMA({fast_p}) > SMA({slow_p})",
                            )
                        )
        return sells + buys


class RSIMeanReversionStrategy(BacktestStrategy):
    """Causal Wilder RSI(14) mean-reversion strategy."""

    name = "rsi_mean_reversion"

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        period = int(params.get("rsi_period", 14))
        entry_rsi = float(params.get("entry_rsi", 35.0))
        exit_rsi = float(params.get("exit_rsi", 65.0))
        stop_pct = params.get("stop_loss_pct", 0.025)
        if period < 2 or not (0.0 < entry_rsi < exit_rsi < 100.0):
            raise ValueError("Require rsi_period >= 2 and 0 < entry_rsi < exit_rsi < 100")
        if stop_pct is not None and (not isinstance(stop_pct, int | float) or not (0.0 < float(stop_pct) < 1.0)):
            raise ValueError("stop_loss_pct must lie in (0, 1) or be None")
        return {
            "rsi_period": period,
            "entry_rsi": entry_rsi,
            "exit_rsi": exit_rsi,
            "stop_loss_pct": float(stop_pct) if stop_pct is not None else None,
        }

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        period = self.params["rsi_period"]
        entry_lvl = self.params["entry_rsi"]
        exit_lvl = self.params["exit_rsi"]
        max_stock_pct, max_risk_pct, min_cash_pct = _risk_limits_from_config(config)
        nav = _current_portfolio_nav(market_view, ledger)

        intents: list[SignalIntent] = []
        candidate_ids = sorted(
            set(market_view.eligible_instrument_ids()) | set(ledger.lots_by_instrument.keys())
        )
        for iid in candidate_ids:
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is None or bar.is_suspended:
                continue
            adj_df = market_view.get_adjusted_ohlcv(iid, mode="split_bonus_only")
            if len(adj_df) < period + 1:
                continue
            r_ser = rsi(pd.Series(adj_df["close"].astype(float).values), period=period)
            r_val = r_ser.iloc[-1]
            if pd.isna(r_val) or not math.isfinite(float(r_val)):
                continue

            held_qty = ledger.held_quantity(iid)
            if held_qty > 0 and float(r_val) >= exit_lvl:
                intents.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="SELL",
                        close_position=True,
                        reason=f"RSI({period})={float(r_val):.1f} >= {exit_lvl}",
                        exit_reason=ExitReason.SIGNAL,
                    )
                )
            elif held_qty == 0 and market_view.is_eligible(iid) and float(r_val) <= entry_lvl:
                stop_px = _stop_loss_price(bar.close, self.params["stop_loss_pct"])
                qty = _compute_conservative_buy_qty(
                    close_price=bar.close,
                    stop_loss=stop_px,
                    budget_cash=ledger.settled_cash,
                    portfolio_value=nav,
                    existing_stock_val=Decimal("0"),
                    config=config,
                    max_stock_pct=max_stock_pct,
                    max_risk_pct=max_risk_pct,
                    min_cash_reserve_pct=min_cash_pct,
                )
                if qty > 0:
                    intents.append(
                        SignalIntent(
                            instrument_id=iid,
                            side="BUY",
                            quantity=qty,
                            stop_loss=stop_px,
                            signal_score=float(100.0 - float(r_val)),
                            reason=f"RSI({period})={float(r_val):.1f} <= {entry_lvl}",
                        )
                    )
        return intents


class MomentumTopNStrategy(BacktestStrategy):
    """Periodic cross-sectional momentum rebalance via `MomentumStrategy.cross_sectional_momentum`."""

    name = "momentum_top_n"

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        lookback = int(params.get("lookback", 60))
        skip_recent = int(params.get("skip_recent", 5))
        top_n = int(params.get("top_n", 3))
        rebalance_every = int(params.get("rebalance_every_sessions", 20))
        stop_pct = params.get("stop_loss_pct", 0.025)
        if skip_recent < 0 or lookback <= skip_recent + 1:
            raise ValueError("Require skip_recent >= 0 and lookback > skip_recent + 1")
        if top_n < 1 or rebalance_every < 1:
            raise ValueError("top_n and rebalance_every_sessions must be >= 1")
        if stop_pct is not None and (not isinstance(stop_pct, int | float) or not (0.0 < float(stop_pct) < 1.0)):
            raise ValueError("stop_loss_pct must lie in (0, 1) or be None")
        return {
            "lookback": lookback,
            "skip_recent": skip_recent,
            "top_n": top_n,
            "rebalance_every_sessions": rebalance_every,
            "stop_loss_pct": float(stop_pct) if stop_pct is not None else None,
        }

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        step = max(
            0,
            sum(1 for d in market_view._sessions_up_to_date if d >= config.start_date) - 1,
        )
        if step % self.params["rebalance_every_sessions"] != 0:
            return []

        eligible = market_view.eligible_instrument_ids()
        series_map: dict[int, pd.Series] = {}
        latest_bars: dict[int, Decimal] = {}
        for iid in eligible:
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is None or bar.is_suspended:
                continue
            adj_df = market_view.get_adjusted_ohlcv(iid, mode="total_return")
            if len(adj_df) < self.params["lookback"]:
                continue
            s = pd.Series(
                adj_df["close"].astype(float).values,
                index=pd.Index(adj_df["date"].values),
            )
            series_map[iid] = s
            latest_bars[iid] = bar.close

        if len(series_map) < 2:
            return []

        panel = pd.DataFrame(series_map).sort_index()
        ranks = MomentumStrategy.cross_sectional_momentum(
            panel,
            lookback=self.params["lookback"],
            skip_recent=self.params["skip_recent"],
            top_pct=1.0,
            input_type="price",
        ).dropna()
        if ranks.empty:
            return []

        top_ids = list(ranks.sort_values(ascending=False).head(self.params["top_n"]).index)
        top_set = {int(x) for x in top_ids}

        intents: list[SignalIntent] = []
        for iid in sorted(list(ledger.lots_by_instrument.keys())):
            if iid not in top_set:
                intents.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="SELL",
                        close_position=True,
                        reason="Dropped from top-N cross-sectional momentum",
                        exit_reason=ExitReason.REBALANCE,
                    )
                )

        nav = _current_portfolio_nav(market_view, ledger)
        max_stock_pct, max_risk_pct, min_cash_pct = _risk_limits_from_config(config)
        to_buy = [int(iid) for iid in top_ids if ledger.held_quantity(int(iid)) == 0]
        if not to_buy:
            return intents

        per_slot_cash = ledger.settled_cash / Decimal(len(to_buy))
        for iid in to_buy:
            close_px = latest_bars.get(iid)
            if close_px is None:
                continue
            stop_px = _stop_loss_price(close_px, self.params["stop_loss_pct"])
            qty = _compute_conservative_buy_qty(
                close_price=close_px,
                stop_loss=stop_px,
                budget_cash=per_slot_cash,
                portfolio_value=nav,
                existing_stock_val=Decimal("0"),
                config=config,
                max_stock_pct=max_stock_pct,
                max_risk_pct=max_risk_pct,
                min_cash_reserve_pct=min_cash_pct,
            )
            if qty > 0:
                intents.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="BUY",
                        quantity=qty,
                        stop_loss=stop_px,
                        signal_score=float(ranks[iid] * 100.0),
                        reason=f"Top-{self.params['top_n']} momentum rank={float(ranks[iid]):.2f}",
                    )
                )
        return intents


class TechnicalScoreStrategy(BacktestStrategy):
    """Causal `TechnicalAnalyzer` composite technical score threshold strategy."""

    name = "technical_score"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(params)
        self._analyzer = TechnicalAnalyzer()

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        buy_t = float(params.get("buy_threshold", 65.0))
        sell_t = float(params.get("sell_threshold", 45.0))
        stop_pct = params.get("stop_loss_pct", 0.025)
        if not (0.0 <= sell_t < buy_t <= 100.0):
            raise ValueError("Require 0 <= sell_threshold < buy_threshold <= 100")
        if stop_pct is not None and (not isinstance(stop_pct, int | float) or not (0.0 < float(stop_pct) < 1.0)):
            raise ValueError("stop_loss_pct must lie in (0, 1) or be None")
        return {
            "buy_threshold": buy_t,
            "sell_threshold": sell_t,
            "stop_loss_pct": float(stop_pct) if stop_pct is not None else None,
        }

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        bm_df = market_view.get_benchmark_ohlcv_df()
        bench = bm_df if not bm_df.empty else None
        nav = _current_portfolio_nav(market_view, ledger)
        max_stock_pct, max_risk_pct, min_cash_pct = _risk_limits_from_config(config)

        intents: list[SignalIntent] = []
        candidate_ids = sorted(
            set(market_view.eligible_instrument_ids()) | set(ledger.lots_by_instrument.keys())
        )
        for iid in candidate_ids:
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is None or bar.is_suspended:
                continue
            adj_df = market_view.get_adjusted_ohlcv(iid, mode="split_bonus_only")
            if len(adj_df) < 50:
                continue
            meta = market_view.get_instrument_meta(iid)
            sym = meta.symbol if meta is not None else str(iid)
            tech = self._analyzer.analyze(adj_df, symbol=sym, benchmark_df=bench)
            if tech.insufficient_evidence:
                continue

            held_qty = ledger.held_quantity(iid)
            if held_qty > 0 and tech.score <= self.params["sell_threshold"]:
                intents.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="SELL",
                        close_position=True,
                        reason=f"Technical score {tech.score:.1f} <= {self.params['sell_threshold']}",
                        exit_reason=ExitReason.SIGNAL,
                    )
                )
            elif held_qty == 0 and market_view.is_eligible(iid) and tech.score >= self.params["buy_threshold"]:
                stop_px = _stop_loss_price(bar.close, self.params["stop_loss_pct"])
                qty = _compute_conservative_buy_qty(
                    close_price=bar.close,
                    stop_loss=stop_px,
                    budget_cash=ledger.settled_cash,
                    portfolio_value=nav,
                    existing_stock_val=Decimal("0"),
                    config=config,
                    max_stock_pct=max_stock_pct,
                    max_risk_pct=max_risk_pct,
                    min_cash_reserve_pct=min_cash_pct,
                )
                if qty > 0:
                    intents.append(
                        SignalIntent(
                            instrument_id=iid,
                            side="BUY",
                            quantity=qty,
                            stop_loss=stop_px,
                            signal_score=float(tech.score),
                            reason=f"Technical score {tech.score:.1f} >= {self.params['buy_threshold']}",
                        )
                    )
        return intents


def get_strategy(strategy_name: str, params: dict[str, Any] | None = None) -> BacktestStrategy:
    """Instantiate an allow-listed built-in strategy deterministically."""
    clean = strategy_name.strip().lower()
    if clean == "buy_and_hold":
        return BuyAndHoldStrategy(params)
    if clean == "sma_crossover":
        return SMACrossoverStrategy(params)
    if clean == "rsi_mean_reversion":
        return RSIMeanReversionStrategy(params)
    if clean == "momentum_top_n":
        return MomentumTopNStrategy(params)
    if clean == "technical_score":
        return TechnicalScoreStrategy(params)
    raise ValueError(f"Unsupported strategy_name={strategy_name!r}; allowed={sorted(ALLOWED_STRATEGIES)}")


class FactorQuintileStrategy(BacktestStrategy):
    """Causal cross-sectional factor quintile / equal-weight strategy for Stage 1.4 Level 3.

    Enforces `T+1` two-step rebalancing (`SELL` -> wait settlement lag -> `BUY`) so cash proceeds
    settled at `T+1+lag` pre-open never trigger false `INSUFFICIENT_CASH` rejections on buys.
    """

    name = "factor_quintile"

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        super().__init__(params)
        self._pending_buy_wave: tuple[int, list[tuple[int, float]], int] | None = None
        self.requested_buy_slots_count: int = 0

    def validate_params(self, params: dict[str, Any]) -> dict[str, Any]:
        mode = str(params.get("mode", "quintile")).strip().lower()
        if mode not in ("quintile", "equal_weight_all"):
            raise ValueError(f"FactorQuintileStrategy mode must be 'quintile' or 'equal_weight_all', got {mode!r}")
        signals_by_date = dict(params.get("signals_by_date") or {})
        quintiles_raw = params.get("quintiles_by_date")
        quintiles_by_date = dict(quintiles_raw) if quintiles_raw is not None else None
        if not signals_by_date and quintiles_by_date is None and mode == "quintile":
            raise ValueError("FactorQuintileStrategy requires signals_by_date or quintiles_by_date")

        target_quintile = int(params.get("target_quintile", 5))
        if target_quintile < 1 or target_quintile > 5:
            raise ValueError(f"target_quintile must lie in [1, 5], got {target_quintile}")

        rebalance_every = int(params.get("rebalance_every_sessions", 20))
        if rebalance_every < 1:
            raise ValueError(f"rebalance_every_sessions must be >= 1, got {rebalance_every}")

        stop_pct = params.get("stop_loss_pct")
        if stop_pct is not None and (not isinstance(stop_pct, int | float) or not (0.0 < float(stop_pct) < 1.0)):
            raise ValueError("stop_loss_pct must lie in (0, 1) or be None")

        cash_buffer_pct = float(params.get("cash_buffer_pct", 0.02))
        if not (0.0 <= cash_buffer_pct < 0.25):
            raise ValueError(f"cash_buffer_pct must lie in [0, 0.25), got {cash_buffer_pct}")

        max_positions = params.get("max_positions")
        if max_positions is not None and int(max_positions) < 1:
            raise ValueError("max_positions must be >= 1 when specified")

        return {
            "mode": mode,
            "signals_by_date": signals_by_date,
            "quintiles_by_date": quintiles_by_date,
            "target_quintile": target_quintile,
            "rebalance_every_sessions": rebalance_every,
            "stop_loss_pct": float(stop_pct) if stop_pct is not None else None,
            "cash_buffer_pct": cash_buffer_pct,
            "max_positions": int(max_positions) if max_positions is not None else None,
        }

    def _select_targets_on_date(
        self,
        market_view: PointInTimeMarketView,
    ) -> list[tuple[int, float]]:
        as_of: date = market_view.as_of_date
        eligible_active: dict[int, float] = {}
        for iid in market_view.eligible_instrument_ids():
            bar = market_view.get_raw_bar(iid, as_of)
            if bar is not None and not bar.is_suspended and bar.close > Decimal("0"):
                eligible_active[iid] = float(bar.close)

        if not eligible_active:
            return []

        scores_today: dict[int, float] = self.params["signals_by_date"].get(as_of, {})
        if self.params["mode"] == "equal_weight_all":
            if scores_today:
                pool = sorted(iid for iid in eligible_active if iid in scores_today)
                if not pool:
                    pool = sorted(eligible_active.keys())
            else:
                pool = sorted(eligible_active.keys())
            targets = [(iid, float(scores_today.get(iid, 1.0))) for iid in pool]
        else:
            q_map_all: dict[date, dict[int, int]] | None = self.params["quintiles_by_date"]
            tq: int = self.params["target_quintile"]
            if q_map_all is not None:
                q_today = q_map_all.get(as_of)
                if not q_today:
                    return []
                targets = [
                    (iid, float(scores_today.get(iid, float(tq))))
                    for iid, bkt in q_today.items()
                    if bkt == tq and iid in eligible_active
                ]
            else:
                if not scores_today:
                    return []
                valid_pairs = [
                    (iid, float(sc))
                    for iid, sc in scores_today.items()
                    if iid in eligible_active and math.isfinite(float(sc))
                ]
                if len(valid_pairs) < 5:
                    return []
                valid_pairs.sort(key=lambda x: (x[1], -x[0]))
                n_v = len(valid_pairs)
                lo_idx = int(math.floor(((tq - 1) / 5.0) * n_v))
                hi_idx = int(math.floor((tq / 5.0) * n_v)) if tq < 5 else n_v
                targets = valid_pairs[lo_idx:hi_idx]

        targets.sort(key=lambda x: (-x[1], x[0]))
        max_pos = self.params["max_positions"]
        if max_pos is not None:
            targets = targets[:max_pos]
        return targets

    def _emit_buy_wave(
        self,
        *,
        targets: list[tuple[int, float]],
        budget_cash: Decimal,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
        reason: str,
    ) -> list[SignalIntent]:
        if not targets or budget_cash <= Decimal("0"):
            return []

        nav = _current_portfolio_nav(market_view, ledger)
        if nav <= Decimal("0"):
            return []

        max_stock_pct, max_risk_pct, min_cash_pct = _risk_limits_from_config(config)
        buffer_mult = Decimal(str(max(0.0, 1.0 - float(self.params["cash_buffer_pct"]))))
        spendable_cash = quantize_decimal(budget_cash * buffer_mult, Decimal("0.01"))
        if config.enforce_risk_gates:
            reserve = nav * min_cash_pct
            spendable_cash = max(Decimal("0"), spendable_cash - reserve)
        if spendable_cash <= Decimal("0"):
            return []

        target_slot_val = nav / Decimal(len(targets))
        # Allocate available spendable cash cleanly in proportion to target weight shortfall
        shortfalls: list[tuple[int, float, Decimal, Decimal]] = []
        total_shortfall = Decimal("0")
        for iid, score in targets:
            bar = market_view.get_raw_bar(iid, market_view.as_of_date)
            if bar is None or bar.is_suspended or bar.close <= Decimal("0"):
                continue
            held_qty = ledger.held_quantity(iid)
            held_val = Decimal(held_qty) * bar.close
            deficit = max(Decimal("0"), target_slot_val - held_val)
            # For new slots or underweight targets allocate capital proportionally
            if deficit > Decimal("0"):
                shortfalls.append((iid, score, bar.close, deficit))
                total_shortfall += deficit

        if total_shortfall <= Decimal("0"):
            return []

        buys: list[SignalIntent] = []
        for iid, score, close_px, deficit in shortfalls:
            self.requested_buy_slots_count += 1
            alloc_cash = spendable_cash * (deficit / total_shortfall)
            stop_px = _stop_loss_price(close_px, self.params["stop_loss_pct"])
            held_val = Decimal(ledger.held_quantity(iid)) * close_px
            qty = _compute_conservative_buy_qty(
                close_price=close_px,
                stop_loss=stop_px,
                budget_cash=alloc_cash,
                portfolio_value=nav,
                existing_stock_val=held_val,
                config=config,
                max_stock_pct=max_stock_pct,
                max_risk_pct=max_risk_pct,
                min_cash_reserve_pct=Decimal("0"),  # reserve already subtracted cleanly from spendable_cash
            )
            if qty > 0:
                buys.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="BUY",
                        quantity=qty,
                        stop_loss=stop_px,
                        signal_score=score,
                        reason=reason,
                    )
                )
        return buys

    def generate_signals(
        self,
        market_view: PointInTimeMarketView,
        ledger: PortfolioLedger,
        config: BacktestConfig,
    ) -> list[SignalIntent]:
        step_idx = max(
            0,
            sum(1 for d in market_view._sessions_up_to_date if d >= config.start_date) - 1,
        )

        # Step 2 of T+1 two-step rebalance: emit pending BUY wave once settlement completes
        if self._pending_buy_wave is not None:
            sell_step, saved_targets, wait_lag = self._pending_buy_wave
            if (step_idx - sell_step) >= wait_lag:
                self._pending_buy_wave = None
                # Proceeds from SELLs filled at sell_step+1 settle before open of sell_step+1+wait_lag (= step_idx+1)
                expected_budget = ledger.settled_cash + ledger.unsettled_cash
                return self._emit_buy_wave(
                    targets=saved_targets,
                    budget_cash=expected_budget,
                    market_view=market_view,
                    ledger=ledger,
                    config=config,
                    reason=f"Factor {self.params['mode']} rebalance BUY wave post T+{wait_lag} settlement",
                )
            return []

        if step_idx % self.params["rebalance_every_sessions"] != 0:
            return []

        targets = self._select_targets_on_date(market_view)
        if not targets:
            return []

        target_set = {iid for iid, _ in targets}
        held_ids = sorted(ledger.lots_by_instrument.keys())
        nav = _current_portfolio_nav(market_view, ledger)
        target_slot_val = (nav / Decimal(len(targets))) if nav > Decimal("0") else Decimal("0")

        sell_intents: list[SignalIntent] = []
        for iid in held_ids:
            if iid not in target_set:
                sell_intents.append(
                    SignalIntent(
                        instrument_id=iid,
                        side="SELL",
                        close_position=True,
                        reason="Dropped from factor rebalance target set",
                        exit_reason=ExitReason.REBALANCE,
                    )
                )
            elif target_slot_val > Decimal("0"):
                bar = market_view.get_raw_bar(iid, market_view.as_of_date)
                if bar is not None and not bar.is_suspended and bar.close > Decimal("0"):
                    held_qty = ledger.held_quantity(iid)
                    held_val = Decimal(held_qty) * bar.close
                    if held_val > target_slot_val * Decimal("1.15"):
                        target_qty = int(target_slot_val // bar.close)
                        trim_qty = max(0, held_qty - target_qty)
                        if trim_qty > 0 and trim_qty < held_qty:
                            sell_intents.append(
                                SignalIntent(
                                    instrument_id=iid,
                                    side="SELL",
                                    quantity=trim_qty,
                                    close_position=False,
                                    reason="Trim overweight target position",
                                    exit_reason=ExitReason.REBALANCE,
                                )
                            )

        if sell_intents and config.settlement_lag_days >= 1:
            self._pending_buy_wave = (step_idx, targets, config.settlement_lag_days)
            return sell_intents

        return sell_intents + self._emit_buy_wave(
            targets=targets,
            budget_cash=ledger.settled_cash,
            market_view=market_view,
            ledger=ledger,
            config=config,
            reason=f"Factor {self.params['mode']} rebalance BUY",
        )

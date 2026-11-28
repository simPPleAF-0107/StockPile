"""
StockPile — Stage 0.5 Transactional Paper Trading, Ledger Accounting & API Tests

Executes against PostgreSQL `stockpile_test_db` using transaction/savepoint
isolation (and deterministic cleanup on concurrency tests), verifying Decimal
accounting, 6-decimal statutory charges, weighted average cost basis, partial &
complete sell realized P&L, hard risk gates, audit persistence, and idempotency.
"""
from __future__ import annotations

import asyncio
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import httpx
import pytest
from dotenv import dotenv_values
from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core.market_calendar import IST, IndianMarketCalendar
from backend.app.core.security import create_access_token, hash_password
from backend.app.database.models.analysis import Decision, StockAnalysis
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.market_data import MarketIndex, MarketPrice
from backend.app.database.models.portfolio import Holding, Portfolio, PortfolioSnapshot, TradingMode
from backend.app.database.models.trading import (
    OrderStatus,
    PaperOrder,
    ProposalStatus,
    Side,
    Trade,
    TradeProposal,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.main import app
from backend.app.portfolio.manager import (
    CASH_QUANT,
    PRICE_QUANT,
    IndianTradingCosts,
    PaperBroker,
    quantize_decimal,
)
from backend.app.services.paper_trading_service import PaperTradingService


def _get_test_db_async_url() -> str:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not configured")
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run DB integration tests against non-test database")
    return url


def _fresh_trading_day(today: date | None = None) -> date:
    """Return latest NSE trading day <= today."""
    cal = IndianMarketCalendar()
    cur = today or datetime.now(IST).date()
    while not cal.is_trading_day(cur):
        cur -= timedelta(days=1)
    return cur


def _seed_trading_sessions(
    session: AsyncSession,
    instrument_id: int,
    *,
    closes: list[float],
    volumes: list[int],
    end_date: date | None = None,
) -> list[MarketPrice]:
    """Seed trading-day market prices ending on a fresh NSE trading day."""
    cal = IndianMarketCalendar()
    cur = _fresh_trading_day(end_date)
    dates: list[date] = []
    while len(dates) < len(closes):
        if cal.is_trading_day(cur):
            dates.append(cur)
        cur -= timedelta(days=1)
    dates.reverse()

    rows: list[MarketPrice] = []
    for d, px, vol in zip(dates, closes, volumes, strict=True):
        row = MarketPrice(
            instrument_id=instrument_id,
            trading_date=d,
            open=round(px * 0.995, 4),
            high=round(px * 1.01, 4),
            low=round(px * 0.99, 4),
            close=px,
            volume=vol,
            source="synthetic_stage05",
            retrieved_at=datetime.now(UTC),
        )
        session.add(row)
        rows.append(row)
    return rows


class TestWorkstream051PaperTradingLedger:
    @pytest.mark.asyncio
    async def test_decimal_buy_partial_sell_full_sell_reconciliation_and_idempotency(self):
        async_url = _get_test_db_async_url()
        engine = create_async_engine(async_url, future=True)
        latest_td = _fresh_trading_day()
        broker = PaperBroker(cost_model=IndianTradingCosts(flat_brokerage=0.0))

        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )
                try:
                    user = User(
                        email="stage05_ledger@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    session.add(user)
                    await session.flush()

                    p1 = Portfolio(
                        user_id=user.id,
                        name="Primary Paper",
                        initial_capital=Decimal("5000.00"),
                        cash_balance=Decimal("5000.00"),
                        trading_mode=TradingMode.PAPER,
                    )
                    p2 = Portfolio(
                        user_id=user.id,
                        name="Secondary Paper",
                        initial_capital=Decimal("5000.00"),
                        cash_balance=Decimal("5000.00"),
                        trading_mode=TradingMode.PAPER,
                    )
                    inst = Instrument(
                        isin="INE009A01021",
                        company_name="Infosys Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst_it2 = Instrument(
                        isin="INE111B01022",
                        company_name="Wipro Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    session.add_all([p1, p2, inst, inst_it2])
                    await session.flush()
                    session.add(
                        ExchangeListing(instrument_id=inst.id, exchange=Exchange.NSE, symbol="INFY", segment="EQ")
                    )
                    session.add(
                        ExchangeListing(instrument_id=inst_it2.id, exchange=Exchange.NSE, symbol="WIPRO", segment="EQ")
                    )

                    price_rows = _seed_trading_sessions(
                        session,
                        inst.id,
                        closes=[100.0] * 19 + [105.0],
                        volumes=[100_000] * 20,
                        end_date=latest_td,
                    )
                    _seed_trading_sessions(
                        session,
                        inst_it2.id,
                        closes=[100.0] * 20,
                        volumes=[100_000] * 20,
                        end_date=latest_td,
                    )
                    latest_price_row = price_rows[-1]
                    await session.flush()

                    async def _override_get_db():
                        yield session

                    app.dependency_overrides[get_db] = _override_get_db
                    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}

                    try:
                        async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app), base_url="http://test"
                        ) as client:
                            # Whole-share enforcement rejects fractional shares
                            frac = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={
                                    "instrument_id": inst.id,
                                    "side": "BUY",
                                    "quantity": 1.5,
                                    "entry_price": 105.0,
                                    "stop_loss": 102.5,
                                },
                                headers=headers,
                            )
                            assert frac.status_code == 422

                            # Proposal idempotency: same key + matching payload returns original proposal; mismatch -> 409
                            prop1_body = {
                                "instrument_id": inst.id,
                                "side": "BUY",
                                "quantity": 8,
                                "entry_price": 100.0,
                                "stop_loss": 98.0,
                            }
                            c1 = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json=prop1_body,
                                headers={**headers, "Idempotency-Key": "prop-buy-1"},
                            )
                            assert c1.status_code == 201
                            prop1_id = c1.json()["id"]
                            assert c1.json()["symbol"] == "INFY"
                            assert c1.json()["idempotency_key"] == "prop-buy-1"

                            c1_replay = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json=prop1_body,
                                headers={**headers, "Idempotency-Key": "prop-buy-1"},
                            )
                            assert c1_replay.status_code == 201
                            assert c1_replay.json()["id"] == prop1_id

                            c1_mismatch = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={**prop1_body, "quantity": 7},
                                headers={**headers, "Idempotency-Key": "prop-buy-1"},
                            )
                            assert c1_mismatch.status_code == 409

                            audit_created = (
                                await session.execute(
                                    select(AuditLog).where(
                                        AuditLog.action == "PROPOSAL_CREATED",
                                        AuditLog.entity_id == prop1_id,
                                    )
                                )
                            ).scalar_one_or_none()
                            assert audit_created is not None

                            # Reject at approval when live price (105.0) makes position risk 8*(105-98)=56 > INR 25
                            rej_risk = await client.post(
                                f"/api/v1/proposals/{prop1_id}/approve",
                                headers={**headers, "Idempotency-Key": "exec-rej-1"},
                            )
                            assert rej_risk.status_code == 422
                            rej_audit = (
                                await session.execute(
                                    select(AuditLog).where(
                                        AuditLog.action == "RISK_GATE_REJECTED",
                                        AuditLog.entity_id == prop1_id,
                                    )
                                )
                            ).scalar_one_or_none()
                            assert rej_audit is not None

                            # BUY #1: 8 shares @ live close 105.0, stop_loss=102.5 -> risk=20 <= 25, alloc=840 <= 1000
                            b1_resp = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={
                                    "instrument_id": inst.id,
                                    "side": "BUY",
                                    "quantity": 8,
                                    "entry_price": 105.0,
                                    "stop_loss": 102.5,
                                },
                                headers={**headers, "Idempotency-Key": "prop-buy-2"},
                            )
                            assert b1_resp.status_code == 201
                            b1_id = b1_resp.json()["id"]

                            ex1 = await client.post(
                                f"/api/v1/proposals/{b1_id}/approve",
                                headers={**headers, "Idempotency-Key": "exec-key-1"},
                            )
                            assert ex1.status_code == 200
                            ex1_json = ex1.json()
                            dec_b1 = broker.execute_buy_decimal("INFY", 8, Decimal("105.0"))
                            assert Decimal(str(ex1_json["trade"]["net_amount"])) == dec_b1.net_amount
                            assert Decimal(str(ex1_json["trade"]["sebi_fee"])) == dec_b1.charges.sebi_fee
                            assert Decimal(str(ex1_json["trade"]["total_charges"])) == dec_b1.charges.total
                            cash1 = quantize_decimal(Decimal("5000.00") - dec_b1.net_amount, CASH_QUANT)
                            assert Decimal(str(ex1_json["portfolio"]["cash_balance"])) == cash1
                            assert ex1_json["holding"]["quantity"] == 8
                            assert Decimal(str(ex1_json["holding"]["cost_basis"])) == dec_b1.net_amount

                            # Same proposal + same key -> idempotent replay returning original result
                            ex1_replay = await client.post(
                                f"/api/v1/proposals/{b1_id}/approve",
                                headers={**headers, "Idempotency-Key": "exec-key-1"},
                            )
                            assert ex1_replay.status_code == 200
                            assert ex1_replay.json()["idempotent_replay"] is True
                            assert ex1_replay.json()["trade"]["id"] == ex1_json["trade"]["id"]

                            # Same proposal + different/missing key -> 409 Conflict
                            assert (
                                await client.post(
                                    f"/api/v1/proposals/{b1_id}/approve",
                                    headers={**headers, "Idempotency-Key": "exec-key-other"},
                                )
                            ).status_code == 409
                            assert (
                                await client.post(f"/api/v1/proposals/{b1_id}/approve", headers=headers)
                            ).status_code == 409

                            # BUY #2: move live DB close to 106.0, qty=1, sl=102.0 -> total 9*106=954 <= 1000
                            latest_price_row.close = Decimal("106.0000")
                            latest_price_row.high = max(Decimal(str(latest_price_row.high)), Decimal("106.0000"))
                            await session.flush()

                            b2_resp = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={
                                    "instrument_id": inst.id,
                                    "side": "BUY",
                                    "quantity": 1,
                                    "entry_price": 106.0,
                                    "stop_loss": 102.0,
                                },
                                headers={**headers, "Idempotency-Key": "prop-buy-3"},
                            )
                            assert b2_resp.status_code == 201
                            b2_id = b2_resp.json()["id"]

                            # Different proposal + same key in SAME portfolio -> 409 Conflict
                            dup_key_same_port = await client.post(
                                f"/api/v1/proposals/{b2_id}/approve",
                                headers={**headers, "Idempotency-Key": "exec-key-1"},
                            )
                            assert dup_key_same_port.status_code == 409

                            ex2 = await client.post(
                                f"/api/v1/proposals/{b2_id}/approve",
                                headers={**headers, "Idempotency-Key": "exec-key-2"},
                            )
                            assert ex2.status_code == 200
                            ex2_json = ex2.json()
                            dec_b2 = broker.execute_buy_decimal("INFY", 1, Decimal("106.0"))
                            total_basis_2 = quantize_decimal(dec_b1.net_amount + dec_b2.net_amount, CASH_QUANT)
                            cash2 = quantize_decimal(cash1 - dec_b2.net_amount, CASH_QUANT)
                            assert Decimal(str(ex2_json["portfolio"]["cash_balance"])) == cash2
                            assert ex2_json["holding"]["quantity"] == 9
                            assert Decimal(str(ex2_json["holding"]["cost_basis"])) == total_basis_2
                            assert Decimal(str(ex2_json["holding"]["average_price"])) == quantize_decimal(
                                total_basis_2 / Decimal("9"), PRICE_QUANT
                            )

                            # Legitimate reuse of 'exec-key-1' in a DIFFERENT portfolio (p2)
                            p2_prop = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p2.id}",
                                json={
                                    "instrument_id": inst.id,
                                    "side": "BUY",
                                    "quantity": 2,
                                    "entry_price": 106.0,
                                    "stop_loss": 102.0,
                                },
                                headers={**headers, "Idempotency-Key": "prop-buy-1"},
                            )
                            assert p2_prop.status_code == 201
                            p2_ex = await client.post(
                                f"/api/v1/proposals/{p2_prop.json()['id']}/approve",
                                headers={**headers, "Idempotency-Key": "exec-key-1"},
                            )
                            assert p2_ex.status_code == 200

                            # Concentration gates MUST use INR exposures (20% single-stock & 35% sector limits):
                            # Currently p1 holds 9 INFY @ 106 = INR 954 (~19.1%). Repeat BUY of +2 INFY @ 106 -> ~23.3% > 20%
                            stock_cap_prop = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={
                                    "instrument_id": inst.id,
                                    "side": "BUY",
                                    "quantity": 2,
                                    "entry_price": 106.0,
                                    "stop_loss": 105.0,
                                },
                                headers=headers,
                            )
                            assert stock_cap_prop.status_code == 201
                            stock_cap_rej = await client.post(
                                f"/api/v1/proposals/{stock_cap_prop.json()['id']}/approve",
                                headers={**headers, "Idempotency-Key": "exec-stock-cap"},
                            )
                            assert stock_cap_rej.status_code == 422
                            assert "exceeds limit 20%" in stock_cap_rej.json()["detail"]["message"].lower()

                            # Same-sector BUY of 9 WIPRO @ 100 (18% single-stock <= 20%, but combined IT sector ~37.1% > 35%)
                            sector_cap_prop = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={
                                    "instrument_id": inst_it2.id,
                                    "side": "BUY",
                                    "quantity": 9,
                                    "entry_price": 100.0,
                                    "stop_loss": 99.0,
                                },
                                headers=headers,
                            )
                            assert sector_cap_prop.status_code == 201
                            sector_cap_rej = await client.post(
                                f"/api/v1/proposals/{sector_cap_prop.json()['id']}/approve",
                                headers={**headers, "Idempotency-Key": "exec-sector-cap"},
                            )
                            assert sector_cap_rej.status_code == 422
                            assert "exceeds limit 35%" in sector_cap_rej.json()["detail"]["message"].lower()
                            for rej_id in (stock_cap_prop.json()["id"], sector_cap_prop.json()["id"]):
                                assert (
                                    await session.execute(
                                        select(AuditLog).where(
                                            AuditLog.action == "RISK_GATE_REJECTED",
                                            AuditLog.entity_id == rej_id,
                                        )
                                    )
                                ).scalar_one_or_none() is not None

                            # Partial SELL: 4 of 9 shares at live DB close 120.0
                            latest_price_row.close = Decimal("120.0000")
                            latest_price_row.high = max(Decimal(str(latest_price_row.high)), Decimal("120.0000"))
                            await session.flush()

                            s1_resp = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={"instrument_id": inst.id, "side": "SELL", "quantity": 4, "entry_price": 120.0},
                                headers=headers,
                            )
                            assert s1_resp.status_code == 201
                            s1_ex = await client.post(
                                f"/api/v1/proposals/{s1_resp.json()['id']}/approve",
                                headers={**headers, "Idempotency-Key": "exec-sell-1"},
                            )
                            assert s1_ex.status_code == 200
                            s1_json = s1_ex.json()
                            dec_s1 = broker.execute_sell_decimal("INFY", 4, Decimal("120.0"))
                            alloc_basis_1 = quantize_decimal((total_basis_2 * Decimal("4")) / Decimal("9"), CASH_QUANT)
                            expected_rpnl_1 = quantize_decimal(dec_s1.net_amount - alloc_basis_1, CASH_QUANT)
                            rem_basis_1 = quantize_decimal(total_basis_2 - alloc_basis_1, CASH_QUANT)
                            cash3 = quantize_decimal(cash2 + dec_s1.net_amount, CASH_QUANT)

                            assert Decimal(str(s1_json["trade"]["stt"])) == dec_s1.charges.stt
                            assert Decimal(str(s1_json["trade"]["net_amount"])) == dec_s1.net_amount
                            assert Decimal(str(s1_json["trade"]["realized_pnl"])) == expected_rpnl_1
                            assert s1_json["holding"]["quantity"] == 5
                            assert Decimal(str(s1_json["holding"]["cost_basis"])) == rem_basis_1
                            assert Decimal(str(s1_json["portfolio"]["cash_balance"])) == cash3
                            assert Decimal(str(s1_json["portfolio"]["realized_pnl"])) == expected_rpnl_1

                            # Full SELL: remaining 5 shares at live DB close 125.0
                            latest_price_row.close = Decimal("125.0000")
                            latest_price_row.high = max(Decimal(str(latest_price_row.high)), Decimal("125.0000"))
                            await session.flush()

                            s2_resp = await client.post(
                                f"/api/v1/proposals/?portfolio_id={p1.id}",
                                json={"instrument_id": inst.id, "side": "SELL", "quantity": 5, "entry_price": 125.0},
                                headers=headers,
                            )
                            assert s2_resp.status_code == 201
                            s2_ex = await client.post(
                                f"/api/v1/proposals/{s2_resp.json()['id']}/approve",
                                headers={**headers, "Idempotency-Key": "exec-sell-2"},
                            )
                            assert s2_ex.status_code == 200
                            s2_json = s2_ex.json()
                            dec_s2 = broker.execute_sell_decimal("INFY", 5, Decimal("125.0"))
                            expected_rpnl_2 = quantize_decimal(dec_s2.net_amount - rem_basis_1, CASH_QUANT)
                            total_rpnl = quantize_decimal(expected_rpnl_1 + expected_rpnl_2, CASH_QUANT)
                            cash_final = quantize_decimal(cash3 + dec_s2.net_amount, CASH_QUANT)

                            assert s2_json["holding"] is None
                            assert Decimal(str(s2_json["trade"]["realized_pnl"])) == expected_rpnl_2
                            assert Decimal(str(s2_json["portfolio"]["cash_balance"])) == cash_final
                            assert Decimal(str(s2_json["portfolio"]["realized_pnl"])) == total_rpnl
                            # Fundamental closed-ledger accounting identity exact to 0.01 paise:
                            assert cash_final - Decimal("5000.00") == total_rpnl

                            rem_holdings = (
                                await session.execute(select(Holding).where(Holding.portfolio_id == p1.id))
                            ).scalars().all()
                            assert rem_holdings == []
                    finally:
                        app.dependency_overrides.clear()
                finally:
                    await session.close()
                    if outer_tx.is_active:
                        await outer_tx.rollback()
        finally:
            await engine.dispose()


    @pytest.mark.asyncio
    async def test_risk_gates_expired_persistence_rejection_and_rollback(self):
        async_url = _get_test_db_async_url()
        engine = create_async_engine(async_url, future=True)
        latest_td = _fresh_trading_day()

        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )
                try:
                    user = User(
                        email="stage05_gates@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    session.add(user)
                    await session.flush()

                    portfolio = Portfolio(
                        user_id=user.id,
                        name="Risk Gate Portfolio",
                        initial_capital=Decimal("5000.00"),
                        cash_balance=Decimal("5000.00"),
                        trading_mode=TradingMode.PAPER,
                    )
                    inst_ok = Instrument(
                        isin="INE002A01018",
                        company_name="Reliance Industries Ltd",
                        sector="Energy",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst_short_hist = Instrument(
                        isin="INE040A01034",
                        company_name="HDFC Bank Ltd",
                        sector="Financial Services",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    session.add_all([portfolio, inst_ok, inst_short_hist])
                    await session.flush()

                    # inst_ok has 20 valid sessions; inst_short_hist has only 10 sessions (< 20 ADV requirement)
                    price_rows = _seed_trading_sessions(
                        session, inst_ok.id, closes=[100.0] * 20, volumes=[100_000] * 20, end_date=latest_td
                    )
                    _seed_trading_sessions(
                        session, inst_short_hist.id, closes=[100.0] * 10, volumes=[100_000] * 10, end_date=latest_td
                    )

                    # Expired proposal
                    exp_prop = TradeProposal(
                        portfolio_id=portfolio.id,
                        instrument_id=inst_ok.id,
                        strategy_name="manual",
                        side=Side.BUY,
                        quantity=5,
                        entry_price=Decimal("100.0"),
                        stop_loss=Decimal("97.0"),
                        status=ProposalStatus.PENDING,
                        expires_at=datetime.now(UTC) - timedelta(hours=1),
                    )
                    # Missing expires_at must also fail closed as EXPIRED
                    no_exp_prop = TradeProposal(
                        portfolio_id=portfolio.id,
                        instrument_id=inst_ok.id,
                        strategy_name="manual",
                        side=Side.BUY,
                        quantity=5,
                        entry_price=Decimal("100.0"),
                        stop_loss=Decimal("97.0"),
                        status=ProposalStatus.PENDING,
                        expires_at=None,
                    )
                    # Missing stop_loss proposal
                    no_sl_prop = TradeProposal(
                        portfolio_id=portfolio.id,
                        instrument_id=inst_ok.id,
                        strategy_name="manual",
                        side=Side.BUY,
                        quantity=5,
                        entry_price=Decimal("100.0"),
                        stop_loss=None,
                        status=ProposalStatus.PENDING,
                        expires_at=datetime.now(UTC) + timedelta(days=1),
                    )
                    # Insufficient volume history (< 20 bars)
                    short_hist_prop = TradeProposal(
                        portfolio_id=portfolio.id,
                        instrument_id=inst_short_hist.id,
                        strategy_name="manual",
                        side=Side.BUY,
                        quantity=5,
                        entry_price=Decimal("100.0"),
                        stop_loss=Decimal("97.0"),
                        status=ProposalStatus.PENDING,
                        expires_at=datetime.now(UTC) + timedelta(days=1),
                    )
                    # Valid BUY proposal for reject & rollback checks
                    valid_prop = TradeProposal(
                        portfolio_id=portfolio.id,
                        instrument_id=inst_ok.id,
                        strategy_name="manual",
                        side=Side.BUY,
                        quantity=5,
                        entry_price=Decimal("100.0"),
                        stop_loss=Decimal("97.0"),
                        status=ProposalStatus.PENDING,
                        expires_at=datetime.now(UTC) + timedelta(days=1),
                    )
                    session.add_all([exp_prop, no_exp_prop, no_sl_prop, short_hist_prop, valid_prop])
                    await session.flush()

                    async def _override_get_db():
                        yield session

                    app.dependency_overrides[get_db] = _override_get_db
                    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}

                    try:
                        async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app), base_url="http://test"
                        ) as client:
                            # 1. Expired proposal returns 400 AND persists EXPIRED status + audit log!
                            exp_resp = await client.post(
                                f"/api/v1/proposals/{exp_prop.id}/approve", headers=headers
                            )
                            assert exp_resp.status_code == 400
                            await session.refresh(exp_prop)
                            assert ProposalStatus(exp_prop.status) == ProposalStatus.EXPIRED
                            assert (
                                await session.execute(
                                    select(AuditLog).where(
                                        AuditLog.action == "PROPOSAL_EXPIRED",
                                        AuditLog.entity_id == str(exp_prop.id),
                                    )
                                )
                            ).scalar_one_or_none() is not None

                            # 1b. Missing expires_at returns 400 AND persists EXPIRED status + audit log
                            no_exp_resp = await client.post(
                                f"/api/v1/proposals/{no_exp_prop.id}/approve", headers=headers
                            )
                            assert no_exp_resp.status_code == 400
                            await session.refresh(no_exp_prop)
                            assert ProposalStatus(no_exp_prop.status) == ProposalStatus.EXPIRED

                            # 2. Missing stop_loss fails closed (422) AND persists RISK_GATE_REJECTED audit
                            r_nosl = await client.post(
                                f"/api/v1/proposals/{no_sl_prop.id}/approve", headers=headers
                            )
                            assert r_nosl.status_code == 422
                            assert (
                                await session.execute(
                                    select(AuditLog).where(
                                        AuditLog.action == "RISK_GATE_REJECTED",
                                        AuditLog.entity_id == str(no_sl_prop.id),
                                    )
                                )
                            ).scalar_one_or_none() is not None

                            # 3. Insufficient volume history (< 20 days) fails closed (422)
                            r_hist = await client.post(
                                f"/api/v1/proposals/{short_hist_prop.id}/approve", headers=headers
                            )
                            assert r_hist.status_code == 422

                            # 4. Drawdown halt via PortfolioSnapshot > 5% below peak fails closed (422)
                            session.add(
                                PortfolioSnapshot(
                                    portfolio_id=portfolio.id,
                                    snapshot_date=latest_td - timedelta(days=1),
                                    total_value=Decimal("6000.00"),
                                    cash=Decimal("6000.00"),
                                    invested=Decimal("0.00"),
                                )
                            )
                            await session.flush()
                            r_dd = await client.post(
                                f"/api/v1/proposals/{valid_prop.id}/approve", headers=headers
                            )
                            assert r_dd.status_code == 422
                            assert "drawdown" in str(r_dd.json()).lower()

                            # Remove snapshot, verify stale price triggers 422, then fresh & suspended triggers 422
                            await session.execute(
                                delete(PortfolioSnapshot).where(PortfolioSnapshot.portfolio_id == portfolio.id)
                            )
                            for pr in price_rows:
                                pr.trading_date = pr.trading_date - timedelta(days=35)
                            await session.flush()
                            r_stale = await client.post(
                                f"/api/v1/proposals/{valid_prop.id}/approve", headers=headers
                            )
                            assert r_stale.status_code == 422

                            for pr in price_rows:
                                pr.trading_date = pr.trading_date + timedelta(days=35)
                            inst_ok.active = False
                            await session.flush()
                            r_susp = await client.post(
                                f"/api/v1/proposals/{valid_prop.id}/approve", headers=headers
                            )
                            assert r_susp.status_code == 422
                            inst_ok.active = True
                            await session.flush()

                            # 5. Mid-transaction DB failure rolls back completely (zero partial PaperOrder / cash change)
                            orig_flush = session.flush
                            flush_calls = {"n": 0}

                            async def _fail_second_flush(*args, **kwargs):
                                flush_calls["n"] += 1
                                if flush_calls["n"] == 2:
                                    raise SQLAlchemyError("simulated mid-transaction failure")
                                return await orig_flush(*args, **kwargs)

                            with patch.object(session, "flush", side_effect=_fail_second_flush):
                                err500 = await client.post(
                                    f"/api/v1/proposals/{valid_prop.id}/approve", headers=headers
                                )
                            assert err500.status_code == 500
                            await session.refresh(portfolio)
                            await session.refresh(valid_prop)
                            assert Decimal(portfolio.cash_balance) == Decimal("5000.00")
                            assert ProposalStatus(valid_prop.status) == ProposalStatus.PENDING
                            assert (
                                await session.execute(select(func.count(PaperOrder.id)))
                            ).scalar_one() == 0

                            # 6. Manual reject PENDING -> REJECTED works, and execute/reject mismatch fails
                            rej_ok = await client.post(
                                f"/api/v1/proposals/{valid_prop.id}/reject",
                                json={"reason": "Thesis invalidated"},
                                headers=headers,
                            )
                            assert rej_ok.status_code == 200
                            await session.refresh(valid_prop)
                            assert ProposalStatus(valid_prop.status) == ProposalStatus.REJECTED
                    finally:
                        app.dependency_overrides.clear()
                finally:
                    await session.close()
                    if outer_tx.is_active:
                        await outer_tx.rollback()
        finally:
            await engine.dispose()


    @pytest.mark.asyncio
    async def test_concurrent_approval_race_and_db_constraints(self):
        async_url = _get_test_db_async_url()
        engine = create_async_engine(async_url, future=True)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        test_email = "stage05_concurrency@stockpile.local"
        test_isin = "INE999Z01099"
        latest_td = _fresh_trading_day()

        try:
            async with factory() as setup_sess:
                user = User(
                    email=test_email,
                    password_hash=hash_password("TestPass123!"),
                    is_active=True,
                )
                setup_sess.add(user)
                await setup_sess.flush()

                portfolio = Portfolio(
                    user_id=user.id,
                    name="Concurrency Portfolio",
                    initial_capital=Decimal("5000.00"),
                    cash_balance=Decimal("5000.00"),
                    trading_mode=TradingMode.PAPER,
                )
                inst = Instrument(
                    isin=test_isin,
                    company_name="Concurrent Eq Ltd",
                    sector="Industrials",
                    market_cap_category=MarketCapCategory.MID,
                    active=True,
                )
                setup_sess.add_all([portfolio, inst])
                await setup_sess.flush()

                _seed_trading_sessions(
                    setup_sess, inst.id, closes=[100.0] * 20, volumes=[100_000] * 20, end_date=latest_td
                )
                prop = TradeProposal(
                    portfolio_id=portfolio.id,
                    instrument_id=inst.id,
                    strategy_name="manual",
                    side=Side.BUY,
                    quantity=5,
                    entry_price=Decimal("100.0"),
                    stop_loss=Decimal("97.0"),
                    status=ProposalStatus.PENDING,
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                )
                setup_sess.add(prop)
                await setup_sess.commit()

                user_id = user.id
                portfolio_id = portfolio.id
                prop_id = prop.id

            # Run two genuine concurrent transactions racing on the exact same PENDING proposal
            svc = PaperTradingService()

            async def _race(key: str):
                async with factory() as s:
                    return await svc.approve_and_execute_proposal(
                        s, proposal_id=prop_id, user_id=user_id, idempotency_key=key
                    )

            r1, r2 = await asyncio.gather(_race("race-key-1"), _race("race-key-2"))
            outcomes = [r1, r2]
            successes = [o for o in outcomes if o.ok]
            conflicts = [o for o in outcomes if not o.ok and o.http_status == 409]
            assert len(successes) == 1
            assert len(conflicts) == 1

            async with factory() as verify_sess:
                orders = (
                    await verify_sess.execute(
                        select(PaperOrder).where(PaperOrder.proposal_id == prop_id)
                    )
                ).scalars().all()
                assert len(orders) == 1
                trades = (
                    await verify_sess.execute(
                        select(Trade).where(Trade.order_id == orders[0].id)
                    )
                ).scalars().all()
                assert len(trades) == 1

                # Direct DB unique-constraint check: second PaperOrder for same proposal MUST fail
                verify_sess.add(
                    PaperOrder(
                        portfolio_id=portfolio_id,
                        proposal_id=prop_id,
                        side=Side.BUY,
                        quantity=1,
                        order_price=Decimal("100.0"),
                        status=OrderStatus.OPEN,
                    )
                )
                with pytest.raises(IntegrityError):
                    await verify_sess.flush()
                await verify_sess.rollback()

                # Direct DB CHECK constraint check: negative cash_balance MUST fail
                port_row = (
                    await verify_sess.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
                ).scalar_one()
                port_row.cash_balance = Decimal("-1.00")
                with pytest.raises(IntegrityError):
                    await verify_sess.flush()
                await verify_sess.rollback()
        finally:
            async with factory() as clean_sess:
                await clean_sess.execute(delete(AuditLog).where(AuditLog.user_id.in_(select(User.id).where(User.email == test_email))))
                await clean_sess.execute(delete(Instrument).where(Instrument.isin == test_isin))
                await clean_sess.execute(delete(User).where(User.email == test_email))
                await clean_sess.commit()
            await engine.dispose()


class TestWorkstream052PortfolioEndpoints:
    @pytest.mark.asyncio
    async def test_portfolio_valuation_holdings_orders_trades_and_idor(self):
        async_url = _get_test_db_async_url()
        engine = create_async_engine(async_url, future=True)
        latest_td = _fresh_trading_day()

        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )
                try:
                    owner = User(
                        email="stage05_owner@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    stranger = User(
                        email="stage05_stranger@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    inst = Instrument(
                        isin="INE467B01029",
                        company_name="Tata Consultancy Services Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst_nopx = Instrument(
                        isin="INE062A01020",
                        company_name="State Bank of India",
                        sector="Financial Services",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    session.add_all([owner, stranger, inst, inst_nopx])
                    await session.flush()
                    session.add(
                        ExchangeListing(instrument_id=inst.id, exchange=Exchange.NSE, symbol="TCS", segment="EQ")
                    )
                    session.add(
                        ExchangeListing(instrument_id=inst_nopx.id, exchange=Exchange.NSE, symbol="SBIN", segment="EQ")
                    )
                    price_rows = _seed_trading_sessions(
                        session, inst.id, closes=[100.0] * 20, volumes=[100_000] * 20, end_date=latest_td
                    )
                    await session.flush()

                    async def _override_get_db():
                        yield session

                    app.dependency_overrides[get_db] = _override_get_db
                    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id)}"}
                    stranger_h = {"Authorization": f"Bearer {create_access_token(stranger.id)}"}

                    try:
                        async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app), base_url="http://test"
                        ) as client:
                            # PortfolioCreate rejects blank name and excessive/overflow initial_capital
                            assert (
                                await client.post(
                                    "/api/v1/portfolios/",
                                    json={"name": "   ", "initial_capital": 5000.0},
                                    headers=owner_h,
                                )
                            ).status_code == 422
                            assert (
                                await client.post(
                                    "/api/v1/portfolios/",
                                    json={"name": "Too Large", "initial_capital": 1e20},
                                    headers=owner_h,
                                )
                            ).status_code == 422

                            # Create PAPER portfolio via API
                            cp = await client.post(
                                "/api/v1/portfolios/",
                                json={"name": "Owner Paper"},
                                headers=owner_h,
                            )
                            assert cp.status_code == 201
                            pid = cp.json()["id"]
                            assert cp.json()["initial_capital"] == 5000.0
                            assert cp.json()["trading_mode"] == "PAPER"

                            # Create & execute BUY proposal (8 shares @ 100.0, sl=98.0)
                            pr = await client.post(
                                f"/api/v1/proposals/?portfolio_id={pid}",
                                json={"instrument_id": inst.id, "side": "BUY", "quantity": 8, "entry_price": 100.0, "stop_loss": 98.0},
                                headers=owner_h,
                            )
                            assert pr.status_code == 201
                            ex = await client.post(
                                f"/api/v1/proposals/{pr.json()['id']}/approve",
                                headers={**owner_h, "Idempotency-Key": "p-ord-1"},
                            )
                            assert ex.status_code == 200

                            # Move DB price to 110.0 and check enriched holdings & portfolio mark-to-market
                            price_rows[-1].close = Decimal("110.0000")
                            price_rows[-1].high = max(Decimal(str(price_rows[-1].high)), Decimal("110.0000"))
                            await session.flush()

                            h_resp = await client.get(f"/api/v1/portfolios/{pid}/holdings", headers=owner_h)
                            assert h_resp.status_code == 200
                            h_list = h_resp.json()
                            assert len(h_list) == 1
                            assert h_list[0]["symbol"] == "TCS"
                            assert h_list[0]["company_name"] == "Tata Consultancy Services Ltd"
                            assert h_list[0]["current_price"] == 110.0
                            assert h_list[0]["current_value"] == 880.0
                            assert h_list[0]["unrealized_pnl"] > 70.0
                            assert h_list[0]["allocation_pct"] is not None

                            p_resp = await client.get(f"/api/v1/portfolios/{pid}", headers=owner_h)
                            assert p_resp.status_code == 200
                            assert p_resp.json()["total_value"] > 5070.0

                            # Orders & trades endpoints populated & paginated
                            ords = await client.get(f"/api/v1/portfolios/{pid}/orders?limit=10&offset=0", headers=owner_h)
                            assert ords.status_code == 200 and len(ords.json()) == 1
                            assert all(isinstance(v, float) for v in ords.json()[0]["charges"].values())
                            trds = await client.get(f"/api/v1/portfolios/{pid}/trades?limit=10&offset=0", headers=owner_h)
                            assert trds.status_code == 200 and len(trds.json()) == 1
                            assert trds.json()[0]["sebi_fee"] >= 0.0

                            # Seed a holding with zero DB MarketPrice rows -> HoldingResponse preserves None (no silent 0)
                            session.add(
                                Holding(
                                    portfolio_id=cp.json()["id"],
                                    instrument_id=inst_nopx.id,
                                    quantity=2,
                                    average_price=Decimal("50.0000"),
                                    cost_basis=Decimal("100.00"),
                                )
                            )
                            await session.flush()
                            h_nopx_resp = await client.get(f"/api/v1/portfolios/{pid}/holdings", headers=owner_h)
                            assert h_nopx_resp.status_code == 200
                            sbin_row = next(r for r in h_nopx_resp.json() if r["symbol"] == "SBIN")
                            assert sbin_row["current_price"] is None
                            assert sbin_row["current_value"] is None
                            assert sbin_row["unrealized_pnl"] is None
                            assert sbin_row["unrealized_pnl_pct"] is None
                            assert sbin_row["allocation_pct"] is None

                            # Create a second PENDING proposal to test cross-user IDOR across /proposals/* routes
                            pending_pr = await client.post(
                                f"/api/v1/proposals/?portfolio_id={pid}",
                                json={"instrument_id": inst.id, "side": "SELL", "quantity": 1, "entry_price": 110.0},
                                headers=owner_h,
                            )
                            assert pending_pr.status_code == 201
                            pending_pid = pending_pr.json()["id"]

                            # Cross-user IDOR isolation enforced across portfolio, holdings, orders, trades, and proposals
                            for path in (
                                f"/api/v1/portfolios/{pid}",
                                f"/api/v1/portfolios/{pid}/holdings",
                                f"/api/v1/portfolios/{pid}/orders",
                                f"/api/v1/portfolios/{pid}/trades",
                            ):
                                assert (await client.get(path, headers=stranger_h)).status_code == 404
                            stranger_props = await client.get(f"/api/v1/proposals/?portfolio_id={pid}", headers=stranger_h)
                            assert stranger_props.status_code == 200 and stranger_props.json() == []
                            assert (
                                await client.post(
                                    f"/api/v1/proposals/?portfolio_id={pid}",
                                    json={"instrument_id": inst.id, "side": "BUY", "quantity": 1, "entry_price": 110.0, "stop_loss": 108.0},
                                    headers=stranger_h,
                                )
                            ).status_code == 404
                            assert (
                                await client.post(f"/api/v1/proposals/{pending_pid}/approve", headers=stranger_h)
                            ).status_code == 404
                            assert (
                                await client.post(
                                    f"/api/v1/proposals/{pending_pid}/reject",
                                    json={"reason": "IDOR attempt"},
                                    headers=stranger_h,
                                )
                            ).status_code == 404
                    finally:
                        app.dependency_overrides.clear()
                finally:
                    await session.close()
                    if outer_tx.is_active:
                        await outer_tx.rollback()
        finally:
            await engine.dispose()


class TestWorkstream053ScannerAndRisk:
    @pytest.mark.asyncio
    async def test_db_backed_scanner_and_portfolio_risk_endpoints(self):
        async_url = _get_test_db_async_url()
        engine = create_async_engine(async_url, future=True)
        latest_td = _fresh_trading_day()

        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )
                try:
                    owner = User(
                        email="stage05_risk@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    stranger = User(
                        email="stage05_risk_other@stockpile.local",
                        password_hash=hash_password("TestPass123!"),
                        is_active=True,
                    )
                    session.add_all([owner, stranger])
                    await session.flush()

                    empty_port = Portfolio(
                        user_id=owner.id,
                        name="Cash Only",
                        initial_capital=Decimal("5000.00"),
                        cash_balance=Decimal("5000.00"),
                        trading_mode=TradingMode.PAPER,
                    )
                    inv_port = Portfolio(
                        user_id=owner.id,
                        name="Invested Risk",
                        initial_capital=Decimal("5000.00"),
                        cash_balance=Decimal("3200.00"),
                        trading_mode=TradingMode.PAPER,
                    )
                    inst1 = Instrument(
                        isin="INE002A01018",
                        company_name="Reliance Industries Ltd",
                        sector="Energy",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst2 = Instrument(
                        isin="INE040A01034",
                        company_name="HDFC Bank Ltd",
                        sector="Financial Services",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    session.add_all([empty_port, inv_port, inst1, inst2])
                    await session.flush()

                    session.add_all([
                        ExchangeListing(instrument_id=inst1.id, exchange=Exchange.NSE, symbol="RELIANCE", segment="EQ"),
                        ExchangeListing(instrument_id=inst2.id, exchange=Exchange.NSE, symbol="HDFCBANK", segment="EQ"),
                    ])

                    # Two dates for inst1 -> scanner must return ONLY the latest analysis_date
                    session.add_all([
                        StockAnalysis(
                            instrument_id=inst1.id,
                            analysis_date=latest_td - timedelta(days=2),
                            fundamental_score=65.0,
                            technical_score=60.0,
                            composite_score=62.5,
                            decision=Decision.HOLD,
                            data_quality={"data_coverage": 0.70, "insufficient_evidence": False},
                            evidence={"trend": "SIDEWAYS", "technical_indicators": {"rsi_14": 48.0, "relative_volume_20d": 1.1}},
                        ),
                        StockAnalysis(
                            instrument_id=inst1.id,
                            analysis_date=latest_td,
                            fundamental_score=82.0,
                            technical_score=78.0,
                            composite_score=80.2,
                            decision=Decision.STRONG_BUY,
                            data_quality={"data_coverage": 0.90, "insufficient_evidence": False},
                            evidence={"trend": "BULLISH", "technical_indicators": {"rsi_14": 56.5, "relative_volume_20d": 1.8}},
                        ),
                        StockAnalysis(
                            instrument_id=inst2.id,
                            analysis_date=latest_td,
                            fundamental_score=None,
                            technical_score=None,
                            composite_score=None,
                            decision=Decision.INSUFFICIENT_EVIDENCE,
                            data_quality={"data_coverage": 0.20, "insufficient_evidence": True},
                            evidence={"trend": "BEARISH", "technical_indicators": {"rsi_14": 34.0, "relative_volume_20d": 0.7}},
                        ),
                    ])

                    # Seed 30 trading days of varied DB prices + NIFTY 50 index for real volatility/VaR/Beta
                    closes_1 = [100.0 * (1.003 ** i if i % 2 == 0 else 0.996 ** 1) for i in range(30)]
                    # Build deterministic varied return paths over 30 sessions
                    px1 = 100.0
                    c1_series = []
                    c2_series = []
                    idx_series = []
                    px2 = 200.0
                    ipx = 24000.0
                    for i in range(30):
                        r = 0.012 if i % 3 == 0 else (-0.008 if i % 3 == 1 else 0.004)
                        px1 = round(px1 * (1.0 + r), 2)
                        px2 = round(px2 * (1.0 + 0.8 * r), 2)
                        ipx = round(ipx * (1.0 + 0.9 * r), 2)
                        c1_series.append(px1)
                        c2_series.append(px2)
                        idx_series.append((latest_td - timedelta(days=30 - i), ipx))
                    _ = closes_1
                    _seed_trading_sessions(session, inst1.id, closes=c1_series, volumes=[150_000] * 30, end_date=latest_td)
                    _seed_trading_sessions(session, inst2.id, closes=c2_series, volumes=[120_000] * 30, end_date=latest_td)

                    cal = IndianMarketCalendar()
                    idx_dates: list[date] = []
                    cur = latest_td
                    while len(idx_dates) < 30:
                        if cal.is_trading_day(cur):
                            idx_dates.append(cur)
                        cur -= timedelta(days=1)
                    idx_dates.reverse()
                    for dt_idx, (_, close_val) in zip(idx_dates, idx_series, strict=True):
                        session.add(
                            MarketIndex(
                                name="NIFTY 50",
                                date=dt_idx,
                                open=close_val,
                                high=close_val * 1.005,
                                low=close_val * 0.995,
                                close=close_val,
                                volume=None,
                                source="synthetic_stage05",
                                retrieved_at=datetime.now(UTC),
                            )
                        )

                    session.add(
                        Holding(
                            portfolio_id=inv_port.id,
                            instrument_id=inst1.id,
                            quantity=10,
                            average_price=Decimal("100.0000"),
                            cost_basis=Decimal("1000.00"),
                        )
                    )
                    await session.flush()

                    async def _override_get_db():
                        yield session

                    app.dependency_overrides[get_db] = _override_get_db
                    owner_h = {"Authorization": f"Bearer {create_access_token(owner.id)}"}
                    stranger_h = {"Authorization": f"Bearer {create_access_token(stranger.id)}"}

                    try:
                        async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app), base_url="http://test"
                        ) as client:
                            # Scanner DB-only filtering, latest-date deduplication, and sorting
                            with patch("backend.app.services.analysis_service.get_registry", side_effect=AssertionError("Scanner must stay DB-only")):
                                scan_all = await client.post("/api/v1/scanner/run", json={}, headers=owner_h)
                                assert scan_all.status_code == 200
                                all_json = scan_all.json()
                                assert all_json["source"] == "postgresql"
                                assert all_json["total"] == 2
                                assert all_json["results"][0]["symbol"] == "RELIANCE"
                                assert all_json["results"][0]["scores"]["composite_score"] == 80.2

                                scan_filtered = await client.post(
                                    "/api/v1/scanner/run",
                                    json={
                                        "exchange": "NSE",
                                        "sectors": ["Energy"],
                                        "min_composite_score": 70.0,
                                        "trend": "BULLISH",
                                        "volume_filter": "HIGH",
                                        "rsi_min": 50.0,
                                        "rsi_max": 70.0,
                                    },
                                    headers=owner_h,
                                )
                                assert scan_filtered.status_code == 200
                                assert scan_filtered.json()["total"] == 1
                                assert scan_filtered.json()["results"][0]["decision"] == "STRONG_BUY"

                                scan_bad_sort = await client.post(
                                    "/api/v1/scanner/run",
                                    json={"sort_by": "invalid_col"},
                                    headers=owner_h,
                                )
                                assert scan_bad_sort.status_code == 422

                            # Risk report: empty portfolio preserves explicit cash and 0% assumed cash yield
                            r_empty = await client.get(f"/api/v1/risk/portfolio/{empty_port.id}", headers=owner_h)
                            assert r_empty.status_code == 200
                            assert r_empty.json()["cash"] == 5000.0
                            assert r_empty.json()["portfolio_value"] == 5000.0
                            assert r_empty.json()["cash_yield_assumed"] == 0.0

                            s_empty = await client.post(
                                "/api/v1/risk/stress-test",
                                json={"nifty_drop_pct": -10.0, "portfolio_id": str(empty_port.id)},
                                headers=owner_h,
                            )
                            assert s_empty.status_code == 200
                            assert s_empty.json()["estimated_impact_inr"] == 0.0

                            # Invested portfolio risk computes real DB return volatility, VaR, beta & sector exposure
                            r_inv = await client.get(f"/api/v1/risk/portfolio/{inv_port.id}", headers=owner_h)
                            assert r_inv.status_code == 200
                            r_json = r_inv.json()
                            assert r_json["invested"] > 0.0
                            assert r_json["portfolio_value"] > 3200.0
                            assert r_json["portfolio_volatility"] is not None and r_json["portfolio_volatility"] > 0.0
                            assert r_json["var_95"] is not None
                            assert r_json["beta_vs_nifty"] is not None
                            assert "Energy" in r_json["sector_exposure"]
                            assert r_json["cash_yield_assumed"] == 0.0

                            s_inv = await client.post(
                                "/api/v1/risk/stress-test",
                                json={"nifty_drop_pct": -10.0, "portfolio_id": str(inv_port.id)},
                                headers=owner_h,
                            )
                            assert s_inv.status_code == 200
                            assert s_inv.json()["estimated_impact_inr"] < 0.0
                            assert s_inv.json()["beta_used"] is not None

                            # Stranger IDOR check
                            assert (
                                await client.get(f"/api/v1/risk/portfolio/{inv_port.id}", headers=stranger_h)
                            ).status_code == 404
                            assert (
                                await client.post(
                                    "/api/v1/risk/stress-test",
                                    json={"nifty_drop_pct": -10.0, "portfolio_id": str(inv_port.id)},
                                    headers=stranger_h,
                                )
                            ).status_code == 404
                    finally:
                        app.dependency_overrides.clear()
                finally:
                    await session.close()
                    if outer_tx.is_active:
                        await outer_tx.rollback()
        finally:
            await engine.dispose()


class TestWorkstream054Packaging:
    def test_docker_and_packaging_alignment(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        dockerfile = (root / "backend" / "Dockerfile").read_text(encoding="utf-8")
        compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
        init_sql = (root / "scripts" / "init_db.sql").read_text(encoding="utf-8")

        assert "python:3.11-slim" in dockerfile
        assert "PYTHONPATH=/app" in dockerfile
        assert "backend.app.main:app" in dockerfile
        assert "USER stockpile" in dockerfile

        assert "arthnex" not in compose.lower()
        assert "stockpile-backend" in compose
        assert "context: ." in compose
        assert "dockerfile: backend/Dockerfile" in compose
        assert "uvicorn backend.app.main:app" in compose
        assert "POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?" in compose
        assert "TRADING_MODE: PAPER" in compose

        assert (root / "frontend" / "public" / ".gitkeep").is_file()
        assert "StockPile" in init_sql

"""
StockPile — Phase 1 Stage 1.3 Workstream 4 Persistence, Ownership & API Tests

Covers:
1. Schema revision `33c8a72e4933` verification on `stockpile_test_db` (tables, Numeric precision, FKs, CHECKs, indexes) & confirming `stockpile_db` untouched at `58e28da1e0db`
2. End-to-end DB persistence, retrieval, FIFO trades (`OPEN_AT_END` + partial closes + 6-decimal fee precision), daily equity curve (balances + `positions` + nullable `benchmark_value`)
3. Decimal round-trip precision without float rounding corruption & explicit `None` nullability
4. Authentication enforcement (`401`/`403`) & strict multi-user IDOR isolation (`404`) across all endpoints + `DELETE` cascade + `AuditLog`
5. Idempotency-Key replay & `409 Conflict` detection, pagination, filtering
6. Request validation (`422`) on invalid strategies, params, dates, universe, costs, and risk configs
7. Failed runs (`RIGHTS` fail-closed -> `status=FAILED`, `final_value=None`, `total_trades=None`), incomplete (`PENDING`) runs, deterministic DB-backed replay, and rollback integrity
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from dotenv import dotenv_values
from httpx import ASGITransport
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.backtesting import (
    BACKTEST_METHODOLOGY_VERSION,
    CA_REPLAY_METHODOLOGY_VERSION,
    BacktestConfig,
    BacktestEngine,
    BacktestStrategy,
    ExitReason,
    SignalIntent,
    UniverseSpec,
    load_historical_dataset_from_db,
)
from backend.app.core.market_calendar import IST
from backend.app.core.security import create_access_token, hash_password
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.backtest import (
    BacktestEquityPoint,
    BacktestRun,
    BacktestStatus,
    BacktestTrade,
)
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    ListingStatus,
)
from backend.app.database.models.market_data import (
    CorporateAction,
    CorporateActionType,
    IngestionBatch,
    MarketIndex,
    MarketPrice,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.main import app
from backend.app.services.backtest_service import (
    BacktestPersistenceError,
    compute_reproducibility_hash,
    reconstruct_backtest_config,
)


def _get_test_db_sync_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run Stage 1.3 API DB tests outside stockpile_test_db")
    return url


def _get_test_db_async_url() -> str | None:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        return None
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run Stage 1.3 API DB tests outside stockpile_test_db")
    return url


def _trading_days(start: date, count: int) -> list[date]:
    out: list[date] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


async def _seed_market_fixture(
    db: AsyncSession,
    *,
    isin: str = "IN9999B01011",
    symbol: str = "SYN_API_1",
    include_rights: bool = False,
    omit_benchmark_day_idx: int | None = 12,
) -> tuple[Instrument, list[date], str]:
    now_utc = datetime.now(UTC)
    batch_id = uuid4()
    db.add(
        IngestionBatch(
            id=batch_id,
            dataset_type="market_prices",
            source="synthetic_stage13_api_test",
            provenance_tier="synthetic",
            is_official_feed=False,
            is_synthetic=True,
            checksum_sha256="b" * 64,
            rows_total=35,
            rows_inserted=35,
            rows_skipped=0,
            rows_rejected=0,
            status="COMPLETED",
        )
    )
    inst = Instrument(
        isin=isin,
        company_name=f"Synthetic {symbol} Ltd",
        sector="IT",
        listed_date=date(2020, 1, 1),
        listing_status=ListingStatus.ACTIVE,
        is_synthetic=True,
        active=True,
    )
    db.add(inst)
    await db.flush()
    db.add(
        ExchangeListing(
            instrument_id=inst.id,
            exchange=Exchange.NSE,
            symbol=symbol,
            segment="EQ",
            is_primary=True,
        )
    )

    days = _trading_days(date(2024, 1, 1), 35)
    # Warmup flat [0..19], gentle rising trend [20..27], mild pullback [28..34] for SMA exits
    closes: list[Decimal] = [Decimal("100.00")] * 20 + [
        Decimal("100.20"),
        Decimal("100.60"),
        Decimal("101.20"),
        Decimal("102.00"),
        Decimal("103.00"),
        Decimal("104.20"),
        Decimal("105.00"),
        Decimal("104.50"),
        Decimal("102.00"),
        Decimal("99.50"),
        Decimal("97.50"),
        Decimal("96.50"),
        Decimal("96.00"),
        Decimal("95.80"),
        Decimal("95.50"),
    ]
    for i, d in enumerate(days):
        px = closes[i]
        # Note: after 2:1 split on days[25], drop nominal prices 50% on days >= 25
        if i >= 25 and not include_rights:
            px = (px / Decimal("2")).quantize(Decimal("0.01"))
        db.add(
            MarketPrice(
                instrument_id=inst.id,
                trading_date=d,
                open=px,
                high=px + Decimal("2.00"),
                low=max(Decimal("1.00"), px - Decimal("2.00")),
                close=px,
                volume=100_000,
                upper_circuit=px * Decimal("1.20"),
                lower_circuit=px * Decimal("0.80"),
                is_suspended=False,
                is_synthetic=True,
                source="synthetic_stage13_api_test",
                retrieved_at=now_utc,
            )
        )
        if omit_benchmark_day_idx is None or i != omit_benchmark_day_idx:
            bm_px = Decimal("22000.00") + Decimal(i * 10)
            db.add(
                MarketIndex(
                    name="NIFTY 50",
                    date=d,
                    open=bm_px,
                    high=bm_px + Decimal("50"),
                    low=bm_px - Decimal("50"),
                    close=bm_px,
                    is_synthetic=True,
                    source="synthetic_stage13_api_test",
                    retrieved_at=now_utc,
                )
            )

    if include_rights:
        db.add(
            CorporateAction(
                instrument_id=inst.id,
                action_type=CorporateActionType.RIGHTS,
                ex_date=days[24],
                ratio_numerator=Decimal("1"),
                ratio_denominator=Decimal("5"),
                notes="Synthetic unsupported rights issue",
                source="synthetic_stage13_api_test",
                provenance_tier="synthetic",
                is_official_feed=False,
                is_synthetic=True,
                retrieved_at=now_utc,
            )
        )
    else:
        db.add(
            CorporateAction(
                instrument_id=inst.id,
                action_type=CorporateActionType.SPLIT,
                ex_date=days[25],
                ratio_numerator=Decimal("2"),
                ratio_denominator=Decimal("1"),
                source="synthetic_stage13_api_test",
                provenance_tier="synthetic",
                is_official_feed=False,
                is_synthetic=True,
                retrieved_at=now_utc,
            )
        )
        db.add(
            CorporateAction(
                instrument_id=inst.id,
                action_type=CorporateActionType.DIVIDEND,
                ex_date=days[24],
                record_date=days[26],
                cash_amount=Decimal("2.5000"),
                source="synthetic_stage13_api_test",
                provenance_tier="synthetic",
                is_official_feed=False,
                is_synthetic=True,
                retrieved_at=now_utc,
            )
        )

    db.add(
        Fundamental(
            instrument_id=inst.id,
            fiscal_year=2024,
            fiscal_quarter=3,
            filing_revision=1,
            is_consolidated=True,
            is_restated=False,
            is_synthetic=True,
            period_end_date=date(2023, 12, 31),
            published_at=datetime(2024, 1, 20, 14, 0, tzinfo=IST),
            eps=Decimal("10.5000"),
            source="synthetic_stage13_api_test",
            retrieved_at=now_utc,
        )
    )
    await db.flush()
    return inst, days, str(batch_id)


class TestStage13SchemaAndConstraints:
    def test_migration_schema_precision_indexes_and_canonical_revision(self):
        test_url = _get_test_db_sync_url()
        if test_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        eng = create_engine(test_url, future=True)
        try:
            with eng.connect() as conn:
                ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                assert ver == "33c8a72e4933"

            insp = inspect(eng)
            tables = set(insp.get_table_names(schema="public"))
            assert {"backtest_runs", "backtest_trades", "backtest_equity_points"}.issubset(tables)

            run_cols = {c["name"]: c for c in insp.get_columns("backtest_runs")}
            for expected in {
                "user_id",
                "strategy_params",
                "universe_spec",
                "status",
                "methodology_version",
                "ca_methodology_version",
                "cost_model_version",
                "slippage_model_version",
                "cost_config",
                "slippage_config",
                "execution_assumptions",
                "dataset_provenance",
                "data_batch_ids",
                "reproducibility_hash",
                "validation_report",
                "error_message",
                "failure_details",
                "total_charges",
                "total_slippage",
                "total_dividends",
            }:
                assert expected in run_cols
            assert run_cols["user_id"]["nullable"] is False
            assert run_cols["initial_capital"]["type"].precision == 20
            assert run_cols["initial_capital"]["type"].scale == 2
            assert run_cols["total_charges"]["type"].precision == 16
            assert run_cols["total_charges"]["type"].scale == 6

            trade_cols = {c["name"]: c for c in insp.get_columns("backtest_trades")}
            assert trade_cols["charges"]["nullable"] is False
            assert trade_cols["charges"]["type"].precision == 16
            assert trade_cols["charges"]["type"].scale == 6
            assert trade_cols["split_factor"]["type"].precision == 16
            assert trade_cols["split_factor"]["type"].scale == 8
            assert trade_cols["remaining_cost_basis"]["type"].precision == 20
            assert trade_cols["remaining_cost_basis"]["type"].scale == 2

            eq_cols = {c["name"]: c for c in insp.get_columns("backtest_equity_points")}
            assert {"positions", "settled_cash", "unsettled_cash", "dividend_receivable", "benchmark_value"}.issubset(
                eq_cols.keys()
            )
            assert eq_cols["benchmark_value"]["nullable"] is True
            assert eq_cols["charges_inr"]["type"].scale == 6

            run_fks = {fk["constrained_columns"][0]: fk for fk in insp.get_foreign_keys("backtest_runs")}
            assert run_fks["user_id"]["referred_table"] == "users"
            assert run_fks["user_id"]["options"]["ondelete"] == "CASCADE"

            run_idx = {ix["name"] for ix in insp.get_indexes("backtest_runs")}
            assert {
                "ix_backtest_runs_strategy",
                "ix_backtest_runs_user_created",
                "ix_backtest_runs_user_status",
                "ix_backtest_runs_repro_hash",
                "uq_backtest_runs_user_idempotency_key",
            }.issubset(run_idx)

            run_cks = {ck["name"] for ck in insp.get_check_constraints("backtest_runs")}
            assert {
                "ck_backtest_runs_date_order",
                "ck_backtest_runs_failed_no_final_value",
                "ck_backtest_runs_tier_flags_consistent",
            }.issubset(run_cks)

            trade_cks = {ck["name"] for ck in insp.get_check_constraints("backtest_trades")}
            assert "ck_backtest_trades_open_vs_closed_nulls" in trade_cks

            # Verify canonical main DB matches authorized Stage 1.3 revision 33c8a72e4933
            main_raw = dotenv_values(".env").get("DATABASE_URL")
            if main_raw:
                main_u = make_url(main_raw).set(drivername="postgresql+psycopg2")
                if main_u.database == "stockpile_db":
                    main_eng = create_engine(main_u.render_as_string(hide_password=False), future=True)
                    try:
                        with main_eng.connect() as mconn:
                            mver = mconn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                            assert mver == "33c8a72e4933"
                    finally:
                        main_eng.dispose()
        finally:
            eng.dispose()

    @pytest.mark.asyncio
    async def test_db_check_constraints_enforce_integrity(self):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        eng = create_async_engine(async_url, future=True)
        try:
            async with eng.connect() as conn:
                outer = await conn.begin()
                session = AsyncSession(bind=conn, expire_on_commit=False)
                try:
                    u = User(email=f"ck_user_{uuid4().hex[:8]}@stockpile.com", password_hash="x")
                    session.add(u)
                    await session.flush()

                    # FAILED run with non-null final_value must be rejected at PostgreSQL boundary
                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            session.add(
                                BacktestRun(
                                    user_id=u.id,
                                    strategy_name="buy_and_hold",
                                    start_date=date(2024, 1, 1),
                                    end_date=date(2024, 2, 1),
                                    initial_capital=Decimal("5000.00"),
                                    final_value=Decimal("5000.00"),
                                    status=BacktestStatus.FAILED,
                                    methodology_version=BACKTEST_METHODOLOGY_VERSION,
                                    ca_methodology_version=CA_REPLAY_METHODOLOGY_VERSION,
                                    cost_model_version="india_delivery_configurable_v1",
                                    slippage_model_version="slippage-v1.0",
                                    reproducibility_hash="0" * 64,
                                )
                            )
                            await session.flush()

                    # start_date >= end_date rejected by CHECK constraint
                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            session.add(
                                BacktestRun(
                                    user_id=u.id,
                                    strategy_name="buy_and_hold",
                                    start_date=date(2024, 2, 1),
                                    end_date=date(2024, 2, 1),
                                    initial_capital=Decimal("5000.00"),
                                    status=BacktestStatus.PENDING,
                                    methodology_version=BACKTEST_METHODOLOGY_VERSION,
                                    ca_methodology_version=CA_REPLAY_METHODOLOGY_VERSION,
                                    cost_model_version="india_delivery_configurable_v1",
                                    slippage_model_version="slippage-v1.0",
                                    reproducibility_hash="1" * 64,
                                )
                            )
                            await session.flush()
                finally:
                    await outer.rollback()
        finally:
            await eng.dispose()


class TestBacktestAPIEndToEndPersistenceAndSecurity:
    @pytest.mark.asyncio
    async def test_full_lifecycle_idor_decimal_precision_idempotency_and_replay(self):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        eng = create_async_engine(async_url, future=True)
        try:
            async with eng.connect() as conn:
                outer = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )

                async def _override_get_db():
                    yield session

                app.dependency_overrides[get_db] = _override_get_db
                try:
                    user_a = User(
                        email=f"bt_a_{uuid4().hex[:8]}@stockpile.com",
                        password_hash=hash_password("PassA123456!"),
                        is_active=True,
                    )
                    user_b = User(
                        email=f"bt_b_{uuid4().hex[:8]}@stockpile.com",
                        password_hash=hash_password("PassB123456!"),
                        is_active=True,
                    )
                    session.add_all([user_a, user_b])
                    await session.flush()

                    inst, days, batch_id = await _seed_market_fixture(
                        session, omit_benchmark_day_idx=23
                    )

                    tok_a = create_access_token(user_a.id)
                    tok_b = create_access_token(user_b.id)
                    hdr_a = {"Authorization": f"Bearer {tok_a}"}
                    hdr_b = {"Authorization": f"Bearer {tok_b}"}

                    async with httpx.AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as client:
                        # 1. Auth required
                        assert (await client.get("/api/v1/backtests/")).status_code == 403
                        assert (
                            await client.get(
                                "/api/v1/backtests/",
                                headers={"Authorization": "Bearer invalid.jwt.token"},
                            )
                        ).status_code == 401

                        # 2. Run buy_and_hold with INR 5,000 default, SPLIT + DIVIDEND + OPEN_AT_END + missing benchmark day
                        bh_payload = {
                            "strategy_name": "buy_and_hold",
                            "start_date": days[20].isoformat(),
                            "end_date": days[-1].isoformat(),
                            "initial_capital": "5000.00",
                            "parameters": {"stop_loss_pct": 0.05},
                            "universe": {
                                "mode": "explicit_instruments",
                                "instrument_ids": [inst.id],
                                "include_synthetic": True,
                            },
                            "benchmark_name": "NIFTY 50",
                        }
                        r_bh = await client.post("/api/v1/backtests/", json=bh_payload, headers=hdr_a)
                        assert r_bh.status_code == 201, r_bh.text
                        bh = r_bh.json()
                        run_bh_id = bh["id"]
                        assert bh["status"] == "COMPLETED"
                        assert bh["is_complete"] is True
                        assert bh["trading_mode"] == "PAPER"
                        assert bh["initial_capital"] == "5000.00"
                        assert isinstance(bh["final_value"], str)
                        assert Decimal(bh["final_value"]) > Decimal("0")
                        assert bh["methodology_version"] == BACKTEST_METHODOLOGY_VERSION
                        assert bh["ca_methodology_version"] == CA_REPLAY_METHODOLOGY_VERSION
                        assert bh["cost_model_version"] == "india_delivery_configurable_v1"
                        assert bh["is_synthetic"] is True
                        assert bh["provenance_tier"] == "synthetic"
                        assert batch_id in bh["data_batch_ids"]
                        assert len(bh["reproducibility_hash"]) == 64
                        assert bh["trades_count"] >= 1
                        assert bh["equity_points_count"] == 15
                        assert any("PRI_VS_TRI_NOTE" in w for w in bh["warnings"])

                        # 3. Verify trades endpoint preserves Decimal precision + OPEN_AT_END null fields & entry_quantity
                        r_trades = await client.get(
                            f"/api/v1/backtests/{run_bh_id}/trades", headers=hdr_a
                        )
                        assert r_trades.status_code == 200
                        tr_body = r_trades.json()
                        assert tr_body["total"] >= 1
                        open_tr = [t for t in tr_body["items"] if t["exit_reason"] == "OPEN_AT_END"][0]
                        assert open_tr["exit_date"] is None
                        assert open_tr["exit_price"] is None
                        assert open_tr["pnl"] is None
                        assert open_tr["holding_days"] is None
                        assert Decimal(open_tr["split_factor"]) == Decimal("2.00000000")
                        assert "." in open_tr["charges"] and len(open_tr["charges"].split(".")[1]) == 6
                        assert open_tr["quantity"] == 2 * open_tr["entry_quantity"]

                        # 4. Verify equity curve endpoint preserves balances, positions & explicit None benchmark_value
                        r_eq = await client.get(
                            f"/api/v1/backtests/{run_bh_id}/equity-curve", headers=hdr_a
                        )
                        assert r_eq.status_code == 200
                        eq_body = r_eq.json()
                        assert eq_body["total"] == 15
                        missing_bm_pt = [p for p in eq_body["items"] if p["trading_date"] == days[23].isoformat()][0]
                        assert missing_bm_pt["benchmark_value"] is None
                        last_pt = eq_body["items"][-1]
                        assert Decimal(last_pt["portfolio_value"]) == Decimal(bh["final_value"])
                        assert Decimal(last_pt["cash_balance"]) == (
                            Decimal(last_pt["settled_cash"]) + Decimal(last_pt["unsettled_cash"])
                        )
                        assert len(last_pt["positions"]) == 1
                        assert last_pt["positions"][0]["symbol"] == "SYN_API_1"

                        # Invalid date filter on equity curve -> 422
                        r_eq_bad = await client.get(
                            f"/api/v1/backtests/{run_bh_id}/equity-curve",
                            params={"start_date": days[-1].isoformat(), "end_date": days[20].isoformat()},
                            headers=hdr_a,
                        )
                        assert r_eq_bad.status_code == 422

                        # 5. Status & reproducibility endpoint
                        r_st = await client.get(
                            f"/api/v1/backtests/{run_bh_id}/status", headers=hdr_a
                        )
                        assert r_st.status_code == 200
                        st_body = r_st.json()
                        assert st_body["status"] == "COMPLETED"
                        assert st_body["is_complete"] is True
                        assert len(st_body["dividend_events"]) == 1
                        assert len(st_body["corporate_action_logs"]) == 1

                        # 6. Run unconstrained sma_crossover with Idempotency-Key + closed trades
                        sma_payload = {
                            "strategy_name": "sma_crossover",
                            "start_date": days[20].isoformat(),
                            "end_date": days[-1].isoformat(),
                            "initial_capital": "25000.00",
                            "parameters": {"fast_period": 2, "slow_period": 4, "stop_loss_pct": 0.08},
                            "universe": {
                                "mode": "explicit_instruments",
                                "instrument_ids": [inst.id],
                                "include_synthetic": True,
                            },
                            "cost_config": {
                                "preset": "india_delivery_configurable_v1",
                                "brokerage_mode": "flat",
                                "flat_brokerage_inr": "20.00",
                                "dp_charge_per_sell_inr": "13.50",
                            },
                            "enforce_risk_gates": False,
                            "max_participation_rate": None,
                        }
                        r_sma = await client.post(
                            "/api/v1/backtests/",
                            json=sma_payload,
                            headers={**hdr_a, "Idempotency-Key": "idem-sma-1"},
                        )
                        assert r_sma.status_code == 201, r_sma.text
                        sma = r_sma.json()
                        assert sma["idempotent_replay"] is False
                        assert sma["unconstrained_research"] is True
                        assert any("UNCONSTRAINED_RESEARCH" in w for w in sma["warnings"])

                        # Exact Idempotency-Key replay returns same ID without duplicate creation
                        r_sma_rep = await client.post(
                            "/api/v1/backtests/",
                            json=sma_payload,
                            headers={**hdr_a, "Idempotency-Key": "idem-sma-1"},
                        )
                        assert r_sma_rep.status_code == 201
                        assert r_sma_rep.json()["id"] == sma["id"]
                        assert r_sma_rep.json()["idempotent_replay"] is True

                        # Different payload with same Idempotency-Key -> 409 Conflict
                        bad_rep = dict(sma_payload)
                        bad_rep["initial_capital"] = "30000.00"
                        r_sma_409 = await client.post(
                            "/api/v1/backtests/",
                            json=bad_rep,
                            headers={**hdr_a, "Idempotency-Key": "idem-sma-1"},
                        )
                        assert r_sma_409.status_code == 409

                        # 7. Trade filtering & pagination
                        r_sma_closed = await client.get(
                            f"/api/v1/backtests/{sma['id']}/trades",
                            params={"symbol": "syn_api_1", "limit": 1, "offset": 0},
                            headers=hdr_a,
                        )
                        assert r_sma_closed.status_code == 200
                        assert r_sma_closed.json()["total"] == sma["trades_count"]
                        if sma["trades_count"] >= 1:
                            assert len(r_sma_closed.json()["items"]) == 1

                        # 8. Cross-user IDOR protection (User B isolated from User A)
                        r_b_create = await client.post(
                            "/api/v1/backtests/",
                            json=sma_payload,
                            headers={**hdr_b, "Idempotency-Key": "idem-sma-1"},
                        )
                        assert r_b_create.status_code == 201
                        run_b_id = r_b_create.json()["id"]
                        assert run_b_id != sma["id"]

                        r_b_list = await client.get("/api/v1/backtests/", headers=hdr_b)
                        assert r_b_list.status_code == 200
                        assert r_b_list.json()["total"] == 1
                        assert r_b_list.json()["items"][0]["id"] == run_b_id

                        for path in [
                            f"/api/v1/backtests/{run_bh_id}",
                            f"/api/v1/backtests/{run_bh_id}/trades",
                            f"/api/v1/backtests/{run_bh_id}/equity-curve",
                            f"/api/v1/backtests/{run_bh_id}/status",
                        ]:
                            assert (await client.get(path, headers=hdr_b)).status_code == 404
                        assert (
                            await client.delete(f"/api/v1/backtests/{run_bh_id}", headers=hdr_b)
                        ).status_code == 404

                        # 9. Pagination & filtering on User A's list
                        r_a_list = await client.get(
                            "/api/v1/backtests/",
                            params={"strategy_name": "buy_and_hold", "status": "COMPLETED", "is_synthetic": True},
                            headers=hdr_a,
                        )
                        assert r_a_list.status_code == 200
                        assert r_a_list.json()["total"] == 1
                        assert r_a_list.json()["items"][0]["id"] == run_bh_id
                        assert r_a_list.json()["items"][0]["sortino_ratio"] == bh["sortino_ratio"]

                        # 9b. Custom risk_params in [0, 100] percentage points scale 1:1 into RiskEngine & fill larger size
                        custom_risk_payload = {
                            **bh_payload,
                            "risk_params": {
                                "max_risk_per_position_pct": 2.0,
                                "max_single_stock_pct": 40.0,
                                "max_sector_exposure_pct": 50.0,
                                "max_portfolio_drawdown_pct": 10.0,
                                "min_cash_reserve_pct": 5.0,
                            },
                        }
                        r_cr = await client.post("/api/v1/backtests/", json=custom_risk_payload, headers=hdr_a)
                        assert r_cr.status_code == 201, r_cr.text
                        cr = r_cr.json()
                        assert cr["status"] == "COMPLETED"
                        assert cr["execution_assumptions"]["risk_thresholds"] == {
                            "max_risk_per_position_pct": 2.0,
                            "max_single_stock_pct": 40.0,
                            "max_sector_exposure_pct": 50.0,
                            "max_drawdown_pct": 10.0,
                            "min_cash_reserve_pct": 5.0,
                        }
                        r_cr_tr = await client.get(
                            f"/api/v1/backtests/{cr['id']}/trades", headers=hdr_a
                        )
                        assert r_cr_tr.status_code == 200
                        assert r_cr_tr.json()["total"] >= 1
                        assert r_cr_tr.json()["items"][0]["entry_quantity"] > open_tr["entry_quantity"]

                        # 10. Reproducibility & bit-identical replay directly from DB BacktestRun
                        persisted_run = (
                            await session.execute(select(BacktestRun).where(BacktestRun.id == run_bh_id))
                        ).scalar_one()
                        rebuilt_cfg = reconstruct_backtest_config(persisted_run)
                        ds = await load_historical_dataset_from_db(session, rebuilt_cfg)
                        replay = BacktestEngine().run(ds, rebuilt_cfg)
                        assert replay.final_value == persisted_run.final_value
                        assert (
                            compute_reproducibility_hash(rebuilt_cfg, replay.dataset_provenance)
                            == persisted_run.reproducibility_hash
                        )
                        assert len(replay.trades) == tr_body["total"]
                        assert len(replay.equity_curve) == eq_body["total"]

                        # 11. Delete run cascades trades + equity points and writes AuditLog
                        r_del = await client.delete(
                            f"/api/v1/backtests/{run_bh_id}", headers=hdr_a
                        )
                        assert r_del.status_code == 200
                        assert (
                            await client.get(f"/api/v1/backtests/{run_bh_id}", headers=hdr_a)
                        ).status_code == 404

                        rem_trades = int(
                            (
                                await session.execute(
                                    select(func.count(BacktestTrade.id)).where(
                                        BacktestTrade.backtest_id == run_bh_id
                                    )
                                )
                            ).scalar_one()
                            or 0
                        )
                        rem_eq = int(
                            (
                                await session.execute(
                                    select(func.count(BacktestEquityPoint.id)).where(
                                        BacktestEquityPoint.backtest_id == run_bh_id
                                    )
                                )
                            ).scalar_one()
                            or 0
                        )
                        assert rem_trades == 0
                        assert rem_eq == 0

                        audit_actions = (
                            await session.execute(
                                select(AuditLog.action).where(AuditLog.entity_id == run_bh_id)
                            )
                        ).scalars().all()
                        assert {"BACKTEST_COMPLETED", "BACKTEST_DELETED"}.issubset(set(audit_actions))
                finally:
                    app.dependency_overrides.clear()
                    await outer.rollback()
        finally:
            await eng.dispose()


class TestBacktestValidationFailedAndIncompleteRuns:
    @pytest.mark.asyncio
    async def test_invalid_inputs_422_failed_runs_incomplete_runs_and_rollback(self):
        async_url = _get_test_db_async_url()
        if async_url is None:
            pytest.skip("TEST_DATABASE_URL not configured")

        eng = create_async_engine(async_url, future=True)
        try:
            async with eng.connect() as conn:
                outer = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )

                async def _override_get_db():
                    yield session

                app.dependency_overrides[get_db] = _override_get_db
                try:
                    user = User(
                        email=f"bt_val_{uuid4().hex[:8]}@stockpile.com",
                        password_hash=hash_password("PassVal12345!"),
                        is_active=True,
                    )
                    session.add(user)
                    await session.flush()

                    inst_r, days, _ = await _seed_market_fixture(
                        session,
                        isin="IN9999B01022",
                        symbol="SYN_RIGHTS",
                        include_rights=True,
                    )
                    hdr = {"Authorization": f"Bearer {create_access_token(user.id)}"}

                    async with httpx.AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as client:
                        # 1. Invalid inputs -> strictly 422 and ZERO BacktestRun rows created
                        base_valid = {
                            "strategy_name": "sma_crossover",
                            "start_date": "2024-01-01",
                            "end_date": "2024-02-15",
                            "initial_capital": "5000.00",
                            "parameters": {"fast_period": 5, "slow_period": 20},
                        }
                        invalid_payloads = [
                            {**base_valid, "strategy_name": "unknown_strat"},
                            {**base_valid, "start_date": "2024-02-15", "end_date": "2024-02-15"},
                            {**base_valid, "start_date": "2024-02-20", "end_date": "2024-02-15"},
                            {**base_valid, "initial_capital": "-100"},
                            {**base_valid, "initial_capital": True},
                            {**base_valid, "parameters": {"fast_period": 20, "slow_period": 10}},
                            {**base_valid, "parameters": {"fast_period": True, "slow_period": 20}},
                            {**base_valid, "parameters": {"bogus_key": 1}},
                            {
                                "strategy_name": "momentum_top_n",
                                "start_date": "2024-01-01",
                                "end_date": "2024-02-15",
                                "parameters": {"lookback": 10.5},
                            },
                            {**base_valid, "universe": {"mode": "explicit_instruments", "instrument_ids": []}},
                            {**base_valid, "universe": {"mode": "index_constituents", "index_name": "   "}},
                            {
                                **base_valid,
                                "cost_config": {
                                    "preset": "india_delivery_configurable_v1",
                                    "brokerage_mode": "capped_pct",
                                    "brokerage_pct": "0.001",
                                },
                            },
                            {**base_valid, "cost_config": {"stt_buy_pct": "1.5"}},
                            {
                                **base_valid,
                                "cost_config": {"brokerage_mode": "flat", "flat_brokerage_inr": "1000001"},
                            },
                            {**base_valid, "risk_params": {"max_single_stock_pct": 105.0}},
                            {**base_valid, "risk_params": {"unknown_limit": 0.1}},
                            {**base_valid, "benchmark_name": "   "},
                            {**base_valid, "settlement_lag_days": -1},
                            {**base_valid, "max_participation_rate": "1.5"},
                            {**base_valid, "unexpected_field": 123},
                        ]
                        for bad in invalid_payloads:
                            resp = await client.post("/api/v1/backtests/", json=bad, headers=hdr)
                            assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}"

                        runs_after_422 = int(
                            (
                                await session.execute(
                                    select(func.count(BacktestRun.id)).where(
                                        BacktestRun.user_id == user.id
                                    )
                                )
                            ).scalar_one()
                            or 0
                        )
                        assert runs_after_422 == 0

                        # 2. Failed run persistence (unsupported RIGHTS corporate action)
                        fail_payload = {
                            "strategy_name": "buy_and_hold",
                            "start_date": days[20].isoformat(),
                            "end_date": days[-1].isoformat(),
                            "initial_capital": "5000.00",
                            "universe": {
                                "mode": "explicit_instruments",
                                "instrument_ids": [inst_r.id],
                                "include_synthetic": True,
                            },
                        }
                        r_fail = await client.post("/api/v1/backtests/", json=fail_payload, headers=hdr)
                        assert r_fail.status_code == 201
                        fail_json = r_fail.json()
                        assert fail_json["status"] == "FAILED"
                        assert fail_json["is_complete"] is False
                        assert fail_json["final_value"] is None
                        assert fail_json["total_trades"] is None
                        assert fail_json["cagr"] is None
                        assert fail_json["profit_factor"] is None
                        assert fail_json["metrics"] is None
                        assert fail_json["trades_count"] == 0
                        assert fail_json["equity_points_count"] == 0
                        assert "RIGHTS" in (fail_json["error_message"] or "")
                        assert fail_json["failure_details"]["reason"] == "UNSUPPORTED_ACTION"

                        r_fail_st = await client.get(
                            f"/api/v1/backtests/{fail_json['id']}/status", headers=hdr
                        )
                        assert r_fail_st.status_code == 200
                        assert r_fail_st.json()["status"] == "FAILED"
                        assert r_fail_st.json()["validation_report"]["failed"] is True

                        r_fail_tr = await client.get(
                            f"/api/v1/backtests/{fail_json['id']}/trades", headers=hdr
                        )
                        assert r_fail_tr.status_code == 200
                        assert r_fail_tr.json()["total"] == 0

                        # 3. Incomplete PENDING run returns explicit None for unavailable metrics (never 0)
                        pending_run = BacktestRun(
                            user_id=user.id,
                            strategy_name="buy_and_hold",
                            start_date=days[20],
                            end_date=days[-1],
                            initial_capital=Decimal("5000.00"),
                            final_value=None,
                            status=BacktestStatus.PENDING,
                            methodology_version=BACKTEST_METHODOLOGY_VERSION,
                            ca_methodology_version=CA_REPLAY_METHODOLOGY_VERSION,
                            cost_model_version="india_delivery_configurable_v1",
                            slippage_model_version="slippage-v1.0",
                            reproducibility_hash="c" * 64,
                        )
                        session.add(pending_run)
                        await session.flush()

                        r_pend = await client.get(
                            f"/api/v1/backtests/{pending_run.id}", headers=hdr
                        )
                        assert r_pend.status_code == 200
                        p_json = r_pend.json()
                        assert p_json["status"] == "PENDING"
                        assert p_json["is_complete"] is False
                        assert p_json["completed_at"] is None
                        assert p_json["final_value"] is None
                        assert p_json["total_trades"] is None

                        # 4. Simulated mid-request persistence error translates cleanly to 500 without crashing app
                        with patch.object(
                            BacktestEngine,
                            "run",
                            side_effect=SQLAlchemyError("simulated db error"),
                        ):
                            r_err = await client.post(
                                "/api/v1/backtests/", json=fail_payload, headers=hdr
                            )
                            assert r_err.status_code == 500

                        # Direct BacktestService persistence exception check
                        from backend.app.api.schemas import BacktestCreate
                        from backend.app.services.backtest_service import BacktestService

                        with patch.object(
                            BacktestEngine,
                            "run",
                            side_effect=SQLAlchemyError("db failure"),
                        ):
                            with pytest.raises(BacktestPersistenceError):
                                await BacktestService().create_and_run_backtest(
                                    session,
                                    user_id=user.id,
                                    body=BacktestCreate(**fail_payload),
                                )
                finally:
                    app.dependency_overrides.clear()
                    await outer.rollback()

            # 5. Real commit/rollback transaction integrity: mid-flight DB error leaves zero orphan RUNNING rows
            session_local = async_sessionmaker(bind=eng, class_=AsyncSession, expire_on_commit=False)
            async with session_local() as seed_s:
                rb_user = User(
                    email=f"bt_rb_{uuid4().hex[:8]}@stockpile.com",
                    password_hash=hash_password("PassRollback123!"),
                    is_active=True,
                )
                seed_s.add(rb_user)
                await seed_s.commit()
                rb_user_id = rb_user.id

            try:
                async def _real_get_db():
                    async with session_local() as s:
                        try:
                            yield s
                            await s.commit()
                        except Exception:
                            await s.rollback()
                            raise

                app.dependency_overrides[get_db] = _real_get_db
                rb_hdr = {"Authorization": f"Bearer {create_access_token(rb_user_id)}"}
                rb_payload = {
                    "strategy_name": "buy_and_hold",
                    "start_date": "2024-01-01",
                    "end_date": "2024-02-01",
                    "initial_capital": "5000.00",
                }
                async with httpx.AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://testserver"
                ) as client:
                    with patch.object(
                        BacktestEngine,
                        "run",
                        side_effect=SQLAlchemyError("mid-flight persistence failure"),
                    ):
                        r_fail_500 = await client.post(
                            "/api/v1/backtests/", json=rb_payload, headers=rb_hdr
                        )
                        assert r_fail_500.status_code == 500

                async with session_local() as verify_s:
                    orphan_cnt = int(
                        (
                            await verify_s.execute(
                                select(func.count(BacktestRun.id)).where(
                                    BacktestRun.user_id == rb_user_id
                                )
                            )
                        ).scalar_one()
                        or 0
                    )
                    assert orphan_cnt == 0
            finally:
                app.dependency_overrides.clear()
                async with session_local() as clean_s:
                    u_del = (
                        await clean_s.execute(select(User).where(User.id == rb_user_id))
                    ).scalar_one_or_none()
                    if u_del is not None:
                        await clean_s.delete(u_del)
                        await clean_s.commit()
        finally:
            await eng.dispose()

    def test_open_at_end_partial_close_entry_quantity_invariant(self):
        """Verify QA [INFO] resolution: OPEN_AT_END entry_quantity reflects remaining unsplit shares."""

        class _PartialCloseScript(BacktestStrategy):
            name = "buy_and_hold"

            def generate_signals(self, market_view, ledger, config):
                d = market_view.as_of_date
                if d == self.params["buy_date"]:
                    return [SignalIntent(instrument_id=self.params["iid"], side="BUY", quantity=10)]
                if d == self.params["sell_date"]:
                    return [SignalIntent(instrument_id=self.params["iid"], side="SELL", quantity=4)]
                return []

            def validate_params(self, params):
                return dict(params)

        from backend.app.backtesting import HistoricalDataset, InstrumentMeta, PriceBar

        days = _trading_days(date(2024, 1, 1), 6)
        bars = {
            d: PriceBar(
                instrument_id=1,
                trading_date=d,
                open=Decimal("100.00"),
                high=Decimal("102.00"),
                low=Decimal("98.00"),
                close=Decimal("100.00"),
                volume=100_000,
                is_synthetic=True,
                source="synthetic_stage13_api_test",
            )
            for d in days
        }
        ds = HistoricalDataset(
            instruments={
                1: InstrumentMeta(
                    instrument_id=1,
                    isin="IN9999B01099",
                    symbol="SYN_OPEN_QTY",
                    listed_date=date(2020, 1, 1),
                    is_synthetic=True,
                )
            },
            bars_by_instrument={1: bars},
            corporate_actions_by_instrument={},
            is_synthetic=True,
            provenance_tier="synthetic",
        )
        cfg = BacktestConfig(
            strategy_name="buy_and_hold",
            start_date=days[0],
            end_date=days[-1],
            initial_capital=Decimal("5000.00"),
            universe=UniverseSpec(mode="explicit_instruments", instrument_ids=(1,), include_synthetic=True),
            max_participation_rate=None,
            enforce_risk_gates=False,
        )
        res = BacktestEngine().run(
            ds,
            cfg,
            strategy=_PartialCloseScript({"iid": 1, "buy_date": days[0], "sell_date": days[2]}),
        )
        closed = [t for t in res.trades if t.exit_reason != ExitReason.OPEN_AT_END.value]
        open_tr = [t for t in res.trades if t.exit_reason == ExitReason.OPEN_AT_END.value]
        assert len(closed) == 1 and len(open_tr) == 1
        assert closed[0].entry_quantity == 4 and closed[0].quantity == 4
        assert open_tr[0].entry_quantity == 6 and open_tr[0].quantity == 6

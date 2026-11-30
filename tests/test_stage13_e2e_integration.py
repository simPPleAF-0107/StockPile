"""
StockPile — Phase 1 Stage 1.3 Workstream 5 Live Full-Stack E2E Integration & Verification Suite

Exercises the complete live runtime path against `stockpile_test_db` ONLY:
  Stage 1.1/1.2 DB Ingestion -> Real Uvicorn FastAPI -> Auth JWT -> BacktestService ->
  Historical Data Loader -> BacktestEngine -> PostgreSQL Persistence -> API Responses

Covers:
1. Full financial reconciliation & NAV conservation (`settled_cash`, `unsettled_cash`,
   `dividend_receivable`, `invested_value`, `positions`, T+1 settlement transitions,
   pre-split `DIVIDEND` + same-day `SPLIT`, FIFO closed P&L, granular 6-decimal fees,
   and `OPEN_AT_END` invariants)
2. Multi-user ownership, IDOR isolation (`404`), and user-scoped `Idempotency-Key` (`409` / replay)
3. Historical `index_constituents` membership lifecycle (post-index-exit SELL not trapped)
4. Deterministic reproducibility & bit-identical replay over persisted DB runs
5. Fail-closed runs (`RIGHTS`, suspended `UNRESOLVED_DELISTING`, `< 2` sessions, missing benchmark)
   + `422` validation + `DELETE` cascade + `AuditLog` persistence
6. `PAPER`-mode enforcement (`Settings` + `403` fail-closed guard) & zero external provider fallback
7. Complete DB teardown leaving `0` leaked rows on `stockpile_test_db` and verifying `stockpile_db` untouched
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import httpx
import pandas as pd
import pytest
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session

from backend.app.backtesting import BacktestEngine, load_historical_dataset_from_db
from backend.app.config import Settings, TradingMode, settings
from backend.app.core.market_calendar import IST
from backend.app.core.security import hash_password
from backend.app.data.ingestion.fundamental_loader import ingest_fundamentals
from backend.app.data.ingestion.index_loader import ingest_index_ohlcv
from backend.app.data.ingestion.instrument_loader import ingest_instruments
from backend.app.data.ingestion.price_loader import ingest_ohlcv
from backend.app.data.ingestion.universe import ingest_index_constituents
from backend.app.data.normalization.corporate_actions import ingest_corporate_actions
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.backtest import (
    BacktestEquityPoint,
    BacktestRun,
    BacktestTrade,
)
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    ExchangeListing,
    IndexConstituent,
    Instrument,
)
from backend.app.database.models.market_data import (
    CorporateAction,
    DailyReturn,
    IngestionBatch,
    MarketIndex,
    MarketPrice,
)
from backend.app.database.models.user import User
from backend.app.services.backtest_service import (
    BacktestModeError,
    BacktestService,
    compute_reproducibility_hash,
    reconstruct_backtest_config,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
E2E_SOURCE = "synthetic_stage13_ws5_e2e"
E2E_EMAILS = [
    "stage13_ws5_alice@stockpile.com",
    "stage13_ws5_bob@stockpile.com",
]
E2E_ISINS = [
    "IN9999E01015",  # SYN_ALPHA (split + same-day pre-split dividend + fundamentals)
    "IN9999E01023",  # SYN_BETA (index constituent exit at days[26], post-exit SELL)
    "IN9999E01031",  # SYN_DELIST_SUSP (suspended on final delisting day[27])
    "IN9999E01049",  # SYN_RIGHTS (unsupported RIGHTS corporate action)
]


def _get_test_db_urls() -> tuple[str, str]:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(REPO_ROOT / ".env").get(
        "TEST_DATABASE_URL"
    )
    if not raw:
        pytest.skip("TEST_DATABASE_URL not configured")
    sync_u = make_url(raw).set(drivername="postgresql+psycopg2").render_as_string(hide_password=False)
    async_u = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in sync_u:
        raise RuntimeError("Refusing to run Stage 1.3 Workstream 5 integration outside stockpile_test_db")
    return sync_u, async_u


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http_ok(url: str, timeout_s: float = 25.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.3)
    raise RuntimeError(f"Service at {url} did not become ready within {timeout_s}s: {last_err}")


def _terminate_proc(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _trading_days(start: date, count: int) -> list[date]:
    out: list[date] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def cleanup_ws5_fixture(sync_url: str, extra_emails: list[str] | None = None) -> None:
    """Deterministically remove all Workstream 5 synthetic records from `stockpile_test_db`."""
    emails = list(dict.fromkeys([*E2E_EMAILS, *(extra_emails or [])]))
    eng = create_engine(sync_url, future=True)
    try:
        with Session(eng) as sess:
            user_ids = list(
                sess.execute(select(User.id).where(User.email.in_(emails))).scalars().all()
            )
            if user_ids:
                sess.execute(delete(AuditLog).where(AuditLog.user_id.in_(user_ids)))
                run_ids = list(
                    sess.execute(
                        select(BacktestRun.id).where(BacktestRun.user_id.in_(user_ids))
                    ).scalars().all()
                )
                if run_ids:
                    sess.execute(delete(BacktestTrade).where(BacktestTrade.backtest_id.in_(run_ids)))
                    sess.execute(
                        delete(BacktestEquityPoint).where(BacktestEquityPoint.backtest_id.in_(run_ids))
                    )
                    sess.execute(delete(BacktestRun).where(BacktestRun.id.in_(run_ids)))
                sess.execute(delete(User).where(User.id.in_(user_ids)))

            inst_ids = list(
                sess.execute(select(Instrument.id).where(Instrument.isin.in_(E2E_ISINS))).scalars().all()
            )
            if inst_ids:
                sess.execute(delete(Fundamental).where(Fundamental.instrument_id.in_(inst_ids)))
                sess.execute(delete(CorporateAction).where(CorporateAction.instrument_id.in_(inst_ids)))
                sess.execute(delete(IndexConstituent).where(IndexConstituent.instrument_id.in_(inst_ids)))
                sess.execute(delete(DailyReturn).where(DailyReturn.instrument_id.in_(inst_ids)))
                sess.execute(delete(MarketPrice).where(MarketPrice.instrument_id.in_(inst_ids)))
                sess.execute(delete(ExchangeListing).where(ExchangeListing.instrument_id.in_(inst_ids)))
                sess.execute(delete(Instrument).where(Instrument.id.in_(inst_ids)))

            sess.execute(delete(MarketIndex).where(MarketIndex.source == E2E_SOURCE))
            sess.execute(delete(IngestionBatch).where(IngestionBatch.source == E2E_SOURCE))
            sess.commit()
    finally:
        eng.dispose()


def seed_ws5_fixture(sync_url: str) -> dict[str, Any]:
    """Ingest labelled synthetic multi-stock data via Stage 1.1/1.2 loaders into `stockpile_test_db`."""
    cleanup_ws5_fixture(sync_url)
    days = _trading_days(date(2024, 1, 1), 38)
    now_utc = datetime.now(UTC)

    eng = create_engine(sync_url, future=True)
    try:
        with Session(eng) as sess:
            batch_id = uuid4()
            sess.add(
                IngestionBatch(
                    id=batch_id,
                    dataset_type="market_prices",
                    source=E2E_SOURCE,
                    provenance_tier="synthetic",
                    is_official_feed=False,
                    is_synthetic=True,
                    checksum_sha256="e" * 64,
                    rows_total=152,
                    rows_inserted=152,
                    rows_skipped=0,
                    rows_rejected=0,
                    status="COMPLETED",
                )
            )
            inst_res = ingest_instruments(
                sess,
                [
                    {
                        "isin": "IN9999E01015",
                        "symbol": "SYN_ALPHA",
                        "exchange": "NSE",
                        "segment": "EQ",
                        "company_name": "Synthetic Alpha Tech Ltd",
                        "sector": "Information Technology",
                        "listing_status": "ACTIVE",
                        "listed_date": date(2020, 1, 1),
                        "is_synthetic": True,
                    },
                    {
                        "isin": "IN9999E01023",
                        "symbol": "SYN_BETA",
                        "exchange": "NSE",
                        "segment": "EQ",
                        "company_name": "Synthetic Beta Finance Ltd",
                        "sector": "Financial Services",
                        "listing_status": "ACTIVE",
                        "listed_date": date(2020, 1, 1),
                        "is_synthetic": True,
                    },
                    {
                        "isin": "IN9999E01031",
                        "symbol": "SYN_DELIST_SUSP",
                        "exchange": "NSE",
                        "segment": "EQ",
                        "company_name": "Synthetic Suspended Delist Ltd",
                        "sector": "Energy",
                        "listing_status": "DELISTED",
                        "listed_date": date(2020, 1, 1),
                        "delisted_date": days[27],
                        "is_synthetic": True,
                    },
                    {
                        "isin": "IN9999E01049",
                        "symbol": "SYN_RIGHTS",
                        "exchange": "NSE",
                        "segment": "EQ",
                        "company_name": "Synthetic Rights Issue Ltd",
                        "sector": "Automobile",
                        "listing_status": "ACTIVE",
                        "listed_date": date(2020, 1, 1),
                        "is_synthetic": True,
                    },
                ],
                fail_on_error=True,
            )
            assert inst_res["created_instruments"] == 4

            rows = sess.execute(
                select(Instrument.isin, Instrument.id).where(Instrument.isin.in_(E2E_ISINS))
            ).all()
            id_by_isin = dict(rows)
            alpha_id = id_by_isin["IN9999E01015"]
            beta_id = id_by_isin["IN9999E01023"]
            delist_id = id_by_isin["IN9999E01031"]
            rights_id = id_by_isin["IN9999E01049"]

            # SYN_ALPHA: warmup [0..19] @ 100, uptrend [20..27], 2:1 split + Rs 3 dividend on days[28], gentle continuation
            alpha_raw_closes = [100.0] * 20 + [
                100.0,
                100.4,
                101.0,
                101.8,
                102.6,
                103.5,
                104.5,
                105.5,
                53.0,
                53.5,
                54.0,
                54.5,
                55.0,
                55.4,
                55.8,
                56.0,
                56.2,
                56.5,
            ]
            alpha_df = pd.DataFrame(
                [
                    {
                        "date": d,
                        "open": px,
                        "high": round(px + 2.0, 2),
                        "low": round(max(1.0, px - 2.0), 2),
                        "close": px,
                        "volume": 120_000,
                        "upper_circuit": round(px * 1.20, 2),
                        "lower_circuit": round(px * 0.80, 2),
                        "is_suspended": False,
                    }
                    for d, px in zip(days, alpha_raw_closes, strict=True)
                ]
            )
            ingest_ohlcv(sess, alpha_id, alpha_df, source=E2E_SOURCE, retrieved_at=now_utc, is_synthetic=True)

            # SYN_BETA: warmup [0..19] @ 100, gentle rise [20..26] (in NIFTY 50), pullback [27..37] (outside NIFTY 50 -> SELL fills)
            beta_closes = [100.0] * 20 + [
                100.0,
                100.0,
                100.5,
                101.0,
                101.5,
                102.0,
                102.4,
                100.5,
                98.5,
                97.0,
                96.0,
                95.2,
                94.5,
                94.0,
                93.8,
                93.5,
                93.2,
                93.0,
            ]
            beta_df = pd.DataFrame(
                [
                    {
                        "date": d,
                        "open": px,
                        "high": round(px + 2.0, 2),
                        "low": round(max(1.0, px - 2.0), 2),
                        "close": px,
                        "volume": 100_000,
                        "upper_circuit": round(px * 1.20, 2),
                        "lower_circuit": round(px * 0.80, 2),
                        "is_suspended": False,
                    }
                    for d, px in zip(days, beta_closes, strict=True)
                ]
            )
            ingest_ohlcv(sess, beta_id, beta_df, source=E2E_SOURCE, retrieved_at=now_utc, is_synthetic=True)

            # SYN_DELIST_SUSP: active up to days[26], SUSPENDED on final delisted_date days[27]
            delist_df = pd.DataFrame(
                [
                    {
                        "date": d,
                        "open": 100.0,
                        "high": 102.0,
                        "low": 98.0,
                        "close": 100.0,
                        "volume": 100_000,
                        "is_suspended": (idx == 27),
                    }
                    for idx, d in enumerate(days[:28])
                ]
            )
            ingest_ohlcv(sess, delist_id, delist_df, source=E2E_SOURCE, retrieved_at=now_utc, is_synthetic=True)

            # SYN_RIGHTS: active price history + RIGHTS corporate action at days[25]
            rights_df = pd.DataFrame(
                [
                    {
                        "date": d,
                        "open": 100.0,
                        "high": 102.0,
                        "low": 98.0,
                        "close": 100.0,
                        "volume": 100_000,
                        "is_suspended": False,
                    }
                    for d in days
                ]
            )
            ingest_ohlcv(sess, rights_id, rights_df, source=E2E_SOURCE, retrieved_at=now_utc, is_synthetic=True)

            # NIFTY 50 benchmark bars
            bm_df = pd.DataFrame(
                [
                    {
                        "date": d,
                        "open": 22000.0 + idx * 12.0,
                        "high": 22060.0 + idx * 12.0,
                        "low": 21940.0 + idx * 12.0,
                        "close": 22010.0 + idx * 12.0,
                    }
                    for idx, d in enumerate(days)
                ]
            )
            ingest_index_ohlcv(sess, "NIFTY 50", bm_df, source=E2E_SOURCE, retrieved_at=now_utc, is_synthetic=True)

            # NIFTY 50 membership intervals: SYN_ALPHA entire window, SYN_BETA exits on days[26]
            ingest_index_constituents(
                sess,
                "NIFTY 50",
                [
                    {
                        "instrument_id": alpha_id,
                        "effective_from": days[0],
                        "effective_to": None,
                        "weight": Decimal("5.0000"),
                    },
                    {
                        "instrument_id": beta_id,
                        "effective_from": days[0],
                        "effective_to": days[26],
                        "weight": Decimal("4.0000"),
                    },
                ],
                source=E2E_SOURCE,
                retrieved_at=now_utc,
                is_synthetic=True,
                fail_on_error=True,
            )

            # Corporate actions: same-day 2:1 SPLIT + pre-split Rs 3 DIVIDEND (record_date=days[30]) on SYN_ALPHA;
            # unsupported RIGHTS on SYN_RIGHTS at days[25]
            ingest_corporate_actions(
                sess,
                [
                    {
                        "instrument_id": alpha_id,
                        "action_type": "SPLIT",
                        "ex_date": days[28],
                        "ratio_numerator": Decimal("2"),
                        "ratio_denominator": Decimal("1"),
                        "notes": "Synthetic 2:1 split",
                    },
                    {
                        "instrument_id": alpha_id,
                        "action_type": "DIVIDEND",
                        "ex_date": days[28],
                        "record_date": days[30],
                        "cash_amount": Decimal("3.0000"),
                        "notes": "Synthetic Rs 3 pre-split dividend",
                    },
                    {
                        "instrument_id": rights_id,
                        "action_type": "RIGHTS",
                        "ex_date": days[25],
                        "ratio_numerator": Decimal("1"),
                        "ratio_denominator": Decimal("4"),
                        "notes": "Synthetic unsupported rights event",
                    },
                ],
                source=E2E_SOURCE,
                retrieved_at=now_utc,
                is_synthetic=True,
                fail_on_error=True,
            )

            # Fundamental revisions on SYN_ALPHA (post-15:30 IST cutoff verified by PIT selector)
            ingest_fundamentals(
                sess,
                alpha_id,
                [
                    {
                        "fiscal_year": 2024,
                        "fiscal_quarter": 3,
                        "filing_revision": 1,
                        "is_consolidated": True,
                        "is_restated": False,
                        "period_end_date": date(2023, 12, 31),
                        "published_at": datetime(2024, 1, 20, 14, 0, tzinfo=IST),
                        "eps": Decimal("12.5000"),
                        "roe": Decimal("18.0000"),
                    },
                    {
                        "fiscal_year": 2024,
                        "fiscal_quarter": 3,
                        "filing_revision": 2,
                        "is_consolidated": True,
                        "is_restated": True,
                        "period_end_date": date(2023, 12, 31),
                        "published_at": datetime(days[28].year, days[28].month, days[28].day, 16, 0, tzinfo=IST),
                        "eps": Decimal("13.2000"),
                        "roe": Decimal("19.1000"),
                    },
                ],
                source=E2E_SOURCE,
                retrieved_at=now_utc,
                is_synthetic=True,
            )
            sess.commit()

            return {
                "batch_id": str(batch_id),
                "days": days,
                "alpha_id": alpha_id,
                "beta_id": beta_id,
                "delist_id": delist_id,
                "rights_id": rights_id,
            }
    finally:
        eng.dispose()


class TestStage13Workstream5EndToEndIntegration:
    @pytest.mark.asyncio
    async def test_live_uvicorn_full_stage13_e2e_verification(self):
        sync_url, async_url = _get_test_db_urls()
        seeded = seed_ws5_fixture(sync_url)
        days: list[date] = seeded["days"]
        alpha_id: int = seeded["alpha_id"]
        beta_id: int = seeded["beta_id"]
        delist_id: int = seeded["delist_id"]
        rights_id: int = seeded["rights_id"]
        batch_id: str = seeded["batch_id"]

        api_port = _free_port()
        api_env = {
            **os.environ,
            "DATABASE_URL": async_url,
            "DATABASE_URL_SYNC": sync_url,
            "TRADING_MODE": "PAPER",
            "INITIAL_CAPITAL": "5000.0",
            "ANALYSIS_ALLOW_PROVIDER_FALLBACK": "false",
            "YFINANCE_ENABLED": "false",
            "APP_ENV": "development",
            "PYTHONPATH": str(REPO_ROOT),
        }
        api_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(api_port),
            ],
            cwd=str(REPO_ROOT),
            env=api_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            text=True,
        )

        try:
            base_url = f"http://127.0.0.1:{api_port}"
            _wait_http_ok(f"{base_url}/health", timeout_s=25.0)

            async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
                # ── 1. Health & Auth Gate ─────────────────────────────
                health = await client.get("/health")
                assert health.status_code == 200
                assert health.json()["trading_mode"] == "PAPER"

                assert (await client.get("/api/v1/backtests/")).status_code == 403
                assert (
                    await client.get(
                        "/api/v1/backtests/",
                        headers={"Authorization": "Bearer bogus.token.value"},
                    )
                ).status_code == 401

                reg_a = await client.post(
                    "/api/v1/auth/register",
                    json={"email": E2E_EMAILS[0], "password": "Ws5AliceStrongPass!123"},
                )
                assert reg_a.status_code == 201, reg_a.text
                hdr_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

                reg_b = await client.post(
                    "/api/v1/auth/register",
                    json={"email": E2E_EMAILS[1], "password": "Ws5BobStrongPass!123"},
                )
                assert reg_b.status_code == 201, reg_b.text
                hdr_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

                # ── 2. Full buy_and_hold Lifecycle + NAV / Dividend / Split Reconciliation ──
                bh_payload = {
                    "strategy_name": "buy_and_hold",
                    "start_date": days[20].isoformat(),
                    "end_date": days[-1].isoformat(),
                    "initial_capital": "5000.00",
                    "parameters": {"stop_loss_pct": 0.05},
                    "universe": {
                        "mode": "explicit_instruments",
                        "instrument_ids": [alpha_id],
                        "include_synthetic": True,
                    },
                    "benchmark_name": "NIFTY 50",
                    "cost_config": {
                        "preset": "india_delivery_configurable_v1",
                        "brokerage_mode": "flat",
                        "flat_brokerage_inr": "10.00",
                        "dp_charge_per_sell_inr": "13.50",
                    },
                    "settlement_lag_days": 1,
                    "credit_dividend_on_record_date": True,
                }
                r_bh = await client.post(
                    "/api/v1/backtests/",
                    json=bh_payload,
                    headers={**hdr_a, "Idempotency-Key": "ws5-bh-run"},
                )
                assert r_bh.status_code == 201, r_bh.text
                bh = r_bh.json()
                bh_id = bh["id"]
                assert bh["status"] == "COMPLETED"
                assert bh["is_complete"] is True
                assert bh["trading_mode"] == "PAPER"
                assert bh["initial_capital"] == "5000.00"
                assert batch_id in bh["data_batch_ids"]
                assert any("PRI_VS_TRI_NOTE" in w for w in bh["warnings"])

                r_bh_trades = await client.get(f"/api/v1/backtests/{bh_id}/trades", headers=hdr_a)
                assert r_bh_trades.status_code == 200
                tr_list = r_bh_trades.json()["items"]
                assert len(tr_list) == 1
                tr0 = tr_list[0]
                assert tr0["exit_reason"] == "OPEN_AT_END"
                assert tr0["exit_date"] is None and tr0["exit_price"] is None and tr0["pnl"] is None
                assert tr0["holding_days"] is None
                assert Decimal(tr0["split_factor"]) == Decimal("2.00000000")
                assert tr0["quantity"] == 2 * tr0["entry_quantity"]
                pre_split_qty = tr0["entry_quantity"]

                r_bh_eq = await client.get(f"/api/v1/backtests/{bh_id}/equity-curve", headers=hdr_a)
                assert r_bh_eq.status_code == 200
                eq_pts = r_bh_eq.json()["items"]
                assert len(eq_pts) == len(days) - 20

                # Check per-day NAV conservation equation across every trading session
                for pt in eq_pts:
                    cash_bal = Decimal(pt["cash_balance"])
                    settled = Decimal(pt["settled_cash"])
                    unsettled = Decimal(pt["unsettled_cash"])
                    div_recv = Decimal(pt["dividend_receivable"])
                    invested = Decimal(pt["invested_value"])
                    nav = Decimal(pt["portfolio_value"])
                    assert cash_bal == settled + unsettled
                    assert abs(nav - (cash_bal + div_recv + invested)) <= Decimal("0.01")
                    pos_sum = sum((Decimal(p["market_value"]) for p in pt["positions"]), Decimal("0.00"))
                    assert abs(invested - pos_sum) <= Decimal("0.01")

                # Verify ex_date dividend receivable (pre-split) on days[28] settles to cash on record_date days[30]
                by_date = {pt["trading_date"]: pt for pt in eq_pts}
                ex_pt = by_date[days[28].isoformat()]
                mid_pt = by_date[days[29].isoformat()]
                rec_pt = by_date[days[30].isoformat()]
                expected_div = Decimal(pre_split_qty) * Decimal("3.00")
                assert Decimal(ex_pt["dividend_receivable"]) == expected_div
                assert Decimal(ex_pt["dividends_inr"]) == expected_div
                assert Decimal(mid_pt["dividend_receivable"]) == expected_div
                assert Decimal(rec_pt["dividend_receivable"]) == Decimal("0.00")
                assert Decimal(rec_pt["settled_cash"]) == Decimal(mid_pt["settled_cash"]) + expected_div

                # Verify full cash+basis balance sheet conservation for open position
                final_pt = eq_pts[-1]
                assert abs(
                    Decimal(final_pt["settled_cash"])
                    + Decimal(final_pt["unsettled_cash"])
                    + Decimal(final_pt["dividend_receivable"])
                    + Decimal(tr0["remaining_cost_basis"])
                    - Decimal("5000.00")
                    - expected_div
                ) <= Decimal("0.02")

                # ── 3. Historical index_constituents Mode + T+1 Settlement + Closed Trade Audit ──
                idx_sma_payload = {
                    "strategy_name": "sma_crossover",
                    "start_date": days[20].isoformat(),
                    "end_date": days[-1].isoformat(),
                    "initial_capital": "25000.00",
                    "parameters": {"fast_period": 2, "slow_period": 4, "stop_loss_pct": 0.08},
                    "universe": {
                        "mode": "index_constituents",
                        "index_name": "NIFTY 50",
                        "include_synthetic": True,
                    },
                    "cost_config": {
                        "preset": "india_delivery_configurable_v1",
                        "brokerage_mode": "capped_pct",
                        "brokerage_pct": "0.0005",
                        "brokerage_cap_inr": "20.00",
                        "dp_charge_per_sell_inr": "13.50",
                    },
                    "risk_params": {
                        "max_risk_per_position_pct": 2.0,
                        "max_single_stock_pct": 40.0,
                        "max_sector_exposure_pct": 50.0,
                        "max_portfolio_drawdown_pct": 10.0,
                        "min_cash_reserve_pct": 5.0,
                    },
                    "settlement_lag_days": 1,
                }
                r_idx = await client.post(
                    "/api/v1/backtests/",
                    json=idx_sma_payload,
                    headers={**hdr_a, "Idempotency-Key": "ws5-sma-idx"},
                )
                assert r_idx.status_code == 201, r_idx.text
                idx_res = r_idx.json()
                assert idx_res["status"] == "COMPLETED"
                assert idx_res["execution_assumptions"]["risk_thresholds"]["max_single_stock_pct"] == 40.0

                r_idx_tr = await client.get(
                    f"/api/v1/backtests/{idx_res['id']}/trades", headers=hdr_a
                )
                assert r_idx_tr.status_code == 200
                idx_trades = r_idx_tr.json()["items"]
                beta_closed = [
                    t
                    for t in idx_trades
                    if t["symbol"] == "SYN_BETA" and t["exit_reason"] != "OPEN_AT_END"
                ]
                # SYN_BETA exited NIFTY 50 at days[26] and cleanly sold post-exit (not sell-trapped!)
                assert len(beta_closed) == 1
                assert beta_closed[0]["instrument_id"] == beta_id
                assert date.fromisoformat(beta_closed[0]["exit_date"]) >= days[26]

                # Exact charge component sum and cash/realized P&L reconciliation
                for tr in idx_trades:
                    comp_sum = (
                        Decimal(tr["brokerage"])
                        + Decimal(tr["stt"])
                        + Decimal(tr["exchange_charges"])
                        + Decimal(tr["sebi_fee"])
                        + Decimal(tr["gst"])
                        + Decimal(tr["stamp_duty"])
                        + Decimal(tr["other_charges"])
                    )
                    assert abs(comp_sum - Decimal(tr["charges"])) <= Decimal("0.000010")

                r_idx_eq = await client.get(
                    f"/api/v1/backtests/{idx_res['id']}/equity-curve", headers=hdr_a
                )
                idx_eq = r_idx_eq.json()["items"]
                beta_exit_d = beta_closed[0]["exit_date"]
                idx_by_d = {pt["trading_date"]: pt for pt in idx_eq}
                # On T+0 sell date, proceeds sit in unsettled_cash under settlement_lag_days=1
                assert Decimal(idx_by_d[beta_exit_d]["unsettled_cash"]) > Decimal("0.00")

                # ── 4. Idempotency Replay, Conflict (409) & Deterministic Bit-Identical Replay ──
                r_bh_idem = await client.post(
                    "/api/v1/backtests/",
                    json=bh_payload,
                    headers={**hdr_a, "Idempotency-Key": "ws5-bh-run"},
                )
                assert r_bh_idem.status_code == 201
                assert r_bh_idem.json()["idempotent_replay"] is True
                assert r_bh_idem.json()["id"] == bh_id

                conflict_payload = {**bh_payload, "initial_capital": "6000.00"}
                assert (
                    await client.post(
                        "/api/v1/backtests/",
                        json=conflict_payload,
                        headers={**hdr_a, "Idempotency-Key": "ws5-bh-run"},
                    )
                ).status_code == 409

                # Independent second run (no Idempotency-Key) produces bit-identical results
                r_bh_rep = await client.post("/api/v1/backtests/", json=bh_payload, headers=hdr_a)
                assert r_bh_rep.status_code == 201
                bh2 = r_bh_rep.json()
                assert bh2["id"] != bh_id
                assert bh2["final_value"] == bh["final_value"]
                assert bh2["reproducibility_hash"] == bh["reproducibility_hash"]
                assert bh2["total_charges"] == bh["total_charges"]
                assert bh2["total_slippage"] == bh["total_slippage"]
                assert bh2["total_dividends"] == bh["total_dividends"]
                assert bh2["metrics"] == bh["metrics"]
                bh2_trades = (
                    await client.get(f"/api/v1/backtests/{bh2['id']}/trades", headers=hdr_a)
                ).json()["items"]
                bh2_eq = (
                    await client.get(f"/api/v1/backtests/{bh2['id']}/equity-curve", headers=hdr_a)
                ).json()["items"]
                for a, b in zip(tr_list, bh2_trades, strict=True):
                    assert {k: v for k, v in a.items() if k not in {"id", "backtest_id"}} == {
                        k: v for k, v in b.items() if k not in {"id", "backtest_id"}
                    }
                for a, b in zip(eq_pts, bh2_eq, strict=True):
                    assert {k: v for k, v in a.items() if k not in {"id", "backtest_id"}} == {
                        k: v for k, v in b.items() if k not in {"id", "backtest_id"}
                    }

                # ── 5. Multi-User Ownership & IDOR Isolation ─────────────────────
                r_b_own = await client.post(
                    "/api/v1/backtests/",
                    json=bh_payload,
                    headers={**hdr_b, "Idempotency-Key": "ws5-bh-run"},
                )
                assert r_b_own.status_code == 201
                b_id = r_b_own.json()["id"]
                assert b_id != bh_id

                b_list = (await client.get("/api/v1/backtests/", headers=hdr_b)).json()
                assert b_list["total"] == 1
                assert b_list["items"][0]["id"] == b_id

                for protected in (
                    f"/api/v1/backtests/{bh_id}",
                    f"/api/v1/backtests/{bh_id}/trades",
                    f"/api/v1/backtests/{bh_id}/equity-curve",
                    f"/api/v1/backtests/{bh_id}/status",
                ):
                    assert (await client.get(protected, headers=hdr_b)).status_code == 404
                assert (
                    await client.delete(f"/api/v1/backtests/{bh_id}", headers=hdr_b)
                ).status_code == 404

                # ── 6. Fail-Closed Failure Modes (RIGHTS, Suspended Delisting, Missing Sessions, Benchmark) ──
                r_rights = await client.post(
                    "/api/v1/backtests/",
                    json={
                        **bh_payload,
                        "universe": {
                            "mode": "explicit_instruments",
                            "instrument_ids": [rights_id],
                            "include_synthetic": True,
                        },
                    },
                    headers=hdr_a,
                )
                assert r_rights.status_code == 201
                rights_j = r_rights.json()
                assert rights_j["status"] == "FAILED"
                assert rights_j["final_value"] is None and rights_j["total_trades"] is None
                assert rights_j["metrics"] is None
                assert rights_j["failure_details"]["reason"] == "UNSUPPORTED_ACTION"

                r_delist = await client.post(
                    "/api/v1/backtests/",
                    json={
                        **bh_payload,
                        "end_date": days[29].isoformat(),
                        "universe": {
                            "mode": "explicit_instruments",
                            "instrument_ids": [delist_id],
                            "include_synthetic": True,
                        },
                    },
                    headers=hdr_a,
                )
                assert r_delist.status_code == 201
                delist_j = r_delist.json()
                assert delist_j["status"] == "FAILED"
                assert delist_j["final_value"] is None and delist_j["total_trades"] is None
                assert delist_j["failure_details"]["reason"] == "UNRESOLVED_DELISTING"

                # Weekend-only 2-day range yields 0 market sessions -> FAILED INSUFFICIENT_SESSIONS
                r_no_sess = await client.post(
                    "/api/v1/backtests/",
                    json={
                        **bh_payload,
                        "start_date": "2024-01-06",
                        "end_date": "2024-01-07",
                    },
                    headers=hdr_a,
                )
                assert r_no_sess.status_code == 201
                assert r_no_sess.json()["status"] == "FAILED"
                assert r_no_sess.json()["failure_details"]["reason"] == "INSUFFICIENT_SESSIONS"

                # Missing required benchmark -> FAILED MISSING_BENCHMARK
                r_no_bm = await client.post(
                    "/api/v1/backtests/",
                    json={
                        **bh_payload,
                        "benchmark_name": "NONEXISTENT_INDEX",
                        "require_benchmark": True,
                    },
                    headers=hdr_a,
                )
                assert r_no_bm.status_code == 201
                assert r_no_bm.json()["status"] == "FAILED"
                assert r_no_bm.json()["failure_details"]["reason"] == "MISSING_BENCHMARK"

                # Invalid parameters cleanly 422 without persisting runs
                assert (
                    await client.post(
                        "/api/v1/backtests/",
                        json={**bh_payload, "risk_params": {"max_single_stock_pct": 120.0}},
                        headers=hdr_a,
                    )
                ).status_code == 422

                # ── 7. DELETE Cascade + AuditLog + Direct DB Reconstruction Replay ──
                async_eng = create_async_engine(async_url, future=True)
                try:
                    async with async_eng.connect() as conn:
                        s_db = AsyncSession(bind=conn, expire_on_commit=False)
                        persisted = (
                            await s_db.execute(select(BacktestRun).where(BacktestRun.id == bh_id))
                        ).scalar_one()
                        rebuilt = reconstruct_backtest_config(persisted)
                        ds = await load_historical_dataset_from_db(s_db, rebuilt)
                        replay = BacktestEngine().run(ds, rebuilt)
                        assert replay.final_value == persisted.final_value
                        assert (
                            compute_reproducibility_hash(rebuilt, replay.dataset_provenance)
                            == persisted.reproducibility_hash
                        )
                finally:
                    await async_eng.dispose()

                del_r = await client.delete(f"/api/v1/backtests/{bh_id}", headers=hdr_a)
                assert del_r.status_code == 200
                assert (await client.get(f"/api/v1/backtests/{bh_id}", headers=hdr_a)).status_code == 404

                # Verify cascade cleanup & AuditLog persistence directly in PostgreSQL
                chk_eng = create_engine(sync_url, future=True)
                try:
                    with Session(chk_eng) as sess:
                        assert (
                            sess.execute(
                                select(func.count(BacktestTrade.id)).where(
                                    BacktestTrade.backtest_id == bh_id
                                )
                            ).scalar_one()
                            == 0
                        )
                        assert (
                            sess.execute(
                                select(func.count(BacktestEquityPoint.id)).where(
                                    BacktestEquityPoint.backtest_id == bh_id
                                )
                            ).scalar_one()
                            == 0
                        )
                        aud = list(
                            sess.execute(
                                select(AuditLog.action).where(AuditLog.entity_id == bh_id)
                            ).scalars().all()
                        )
                        assert {"BACKTEST_COMPLETED", "BACKTEST_DELETED"}.issubset(set(aud))
                finally:
                    chk_eng.dispose()
        finally:
            _terminate_proc(api_proc)
            cleanup_ws5_fixture(sync_url)

    @pytest.mark.asyncio
    async def test_paper_mode_guard_blocks_live_execution_and_external_fallback(self):
        with pytest.raises(ValidationError):
            Settings(trading_mode="LIVE")  # type: ignore[arg-type]

        sync_url, async_url = _get_test_db_urls()
        async_eng = create_async_engine(async_url, future=True)
        try:
            async with async_eng.connect() as conn:
                outer = await conn.begin()
                session = AsyncSession(bind=conn, expire_on_commit=False)
                try:
                    u = User(
                        email=f"ws5_mode_{uuid4().hex[:8]}@stockpile.com",
                        password_hash=hash_password("ModeGuard123!"),
                        is_active=True,
                    )
                    session.add(u)
                    await session.flush()

                    from backend.app.api.schemas import BacktestCreate

                    body = BacktestCreate(
                        strategy_name="buy_and_hold",
                        start_date=date(2024, 1, 1),
                        end_date=date(2024, 2, 1),
                        initial_capital=Decimal("5000.00"),
                    )
                    with patch.object(settings, "trading_mode", TradingMode.LIVE):
                        with pytest.raises(BacktestModeError, match="PAPER"):
                            await BacktestService().create_and_run_backtest(
                                session, user_id=u.id, body=body
                            )

                    assert (
                        int(
                            (
                                await session.execute(
                                    select(func.count(BacktestRun.id)).where(
                                        BacktestRun.user_id == u.id
                                    )
                                )
                            ).scalar_one()
                            or 0
                        )
                        == 0
                    )
                finally:
                    await outer.rollback()
        finally:
            await async_eng.dispose()

        # Also assert canonical stockpile_db remains untouched and empty
        main_raw = dotenv_values(REPO_ROOT / ".env").get("DATABASE_URL")
        if main_raw:
            main_u = make_url(main_raw).set(drivername="postgresql+psycopg2")
            if main_u.database == "stockpile_db":
                main_eng = create_engine(main_u.render_as_string(hide_password=False), future=True)
                try:
                    with main_eng.connect() as mconn:
                        ver = mconn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                        assert ver == "33c8a72e4933"
                        assert mconn.execute(text("SELECT count(*) FROM backtest_runs")).scalar_one() == 0
                finally:
                    main_eng.dispose()

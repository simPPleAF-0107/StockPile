"""
StockPile — Phase 0 Stage 0.7 Live Full-Stack End-to-End Acceptance Suite

Exercises real multi-process Uvicorn FastAPI + Next.js (`next start`) proxy
against cleanly migrated PostgreSQL (`stockpile_test_db`) using deterministic,
explicitly labelled synthetic NSE/BSE equity and index fixtures
(`source="synthetic_stage07_acceptance"`). Never touches `stockpile` or `munchly`.
"""
from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import bcrypt
import httpx
import pytest
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from backend.app.api.auth import REFRESH_COOKIE_NAME
from backend.app.config import Settings
from backend.app.core.market_calendar import IST, IndianMarketCalendar
from backend.app.database.models.analysis import NewsEvent, StockAnalysis
from backend.app.database.models.audit import AuditLog
from backend.app.database.models.fundamental import Fundamental
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.market_data import DailyReturn, MarketIndex, MarketPrice
from backend.app.database.models.user import User

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
SYNTH_SOURCE = "synthetic_stage07_acceptance"

SYNTH_EMAILS = [
    "stage07_user@stockpile.com",
    "stage07_legacy@stockpile.com",
    "stage07_stranger@stockpile.com",
]
SYNTH_ISINS = [
    "IN9999S01018",  # SYNTH_INFY (NSE, IT)
    "IN9999S01026",  # SYNTH_TCS (NSE, IT)
    "IN9999S01034",  # SYNTH_BSEEQ (BSE, Industrials)
    "IN9999S01042",  # SYNTH_NODATA (NSE, Financial Services, 0 fundamentals)
    "IN9999S01059",  # SYNTH_THIN (NSE, Energy, 10 bars)
]
SYNTH_INDEX_NAMES = ["NIFTY 50", "SENSEX"]


def get_test_db_urls() -> tuple[str, str]:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(REPO_ROOT / ".env").get(
        "TEST_DATABASE_URL"
    )
    if not raw:
        pytest.skip("TEST_DATABASE_URL not configured")
    if "stockpile_test_db" not in raw:
        raise RuntimeError("Refusing to run Stage 0.7 acceptance outside stockpile_test_db")
    sync_url = raw.replace("+asyncpg", "")
    async_url = (
        raw
        if "+asyncpg" in raw
        else raw.replace("postgresql://", "postgresql+asyncpg://", 1)
    )
    return sync_url, async_url


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _recent_trading_days(count: int) -> list[date]:
    cal = IndianMarketCalendar()
    cur = datetime.now(IST).date()
    while not cal.is_trading_day(cur):
        cur -= timedelta(days=1)
    days: list[date] = []
    while len(days) < count:
        if cal.is_trading_day(cur):
            days.append(cur)
        cur -= timedelta(days=1)
    days.reverse()
    return days


def cleanup_acceptance_fixture(sync_url: str, extra_emails: list[str] | None = None) -> None:
    """Deterministically remove all synthetic Stage 0.7 rows from `stockpile_test_db`."""
    emails = list(dict.fromkeys([*SYNTH_EMAILS, *(extra_emails or [])]))
    engine = create_engine(sync_url, future=True)
    try:
        with Session(engine) as sess:
            user_ids = list(
                sess.execute(select(User.id).where(User.email.in_(emails))).scalars().all()
            )
            if user_ids:
                sess.execute(delete(AuditLog).where(AuditLog.user_id.in_(user_ids)))
            sess.execute(delete(User).where(User.email.in_(emails)))

            inst_ids = list(
                sess.execute(
                    select(Instrument.id).where(Instrument.isin.in_(SYNTH_ISINS))
                ).scalars().all()
            )
            if inst_ids:
                sess.execute(delete(StockAnalysis).where(StockAnalysis.instrument_id.in_(inst_ids)))
                sess.execute(delete(NewsEvent).where(NewsEvent.instrument_id.in_(inst_ids)))
                sess.execute(delete(Fundamental).where(Fundamental.instrument_id.in_(inst_ids)))
                sess.execute(delete(DailyReturn).where(DailyReturn.instrument_id.in_(inst_ids)))
                sess.execute(delete(MarketPrice).where(MarketPrice.instrument_id.in_(inst_ids)))
            sess.execute(delete(Instrument).where(Instrument.isin.in_(SYNTH_ISINS)))
            sess.execute(
                delete(MarketIndex).where(MarketIndex.source == SYNTH_SOURCE)
            )
            sess.commit()
    finally:
        engine.dispose()


def seed_acceptance_fixture(sync_url: str) -> dict[str, Any]:
    """Seed labelled synthetic NSE/BSE instruments, prices, indices, fundamentals & legacy user."""
    cleanup_acceptance_fixture(sync_url)
    days_220 = _recent_trading_days(220)
    now_utc = datetime.now(UTC)

    engine = create_engine(sync_url, future=True)
    try:
        with Session(engine) as sess:
            legacy_hash = bcrypt.hashpw(b"LegacyStage07Pass!", bcrypt.gensalt()).decode("utf-8")
            legacy_user = User(
                email="stage07_legacy@stockpile.com",
                password_hash=legacy_hash,
                is_active=True,
            )
            sess.add(legacy_user)

            inst_specs = [
                ("IN9999S01018", "Synthetic Infosys Ltd", "Information Technology", MarketCapCategory.LARGE, Exchange.NSE, "SYNTH_INFY"),
                ("IN9999S01026", "Synthetic TCS Ltd", "Information Technology", MarketCapCategory.LARGE, Exchange.NSE, "SYNTH_TCS"),
                ("IN9999S01034", "Synthetic BSE Eq Ltd", "Industrials", MarketCapCategory.MID, Exchange.BSE, "SYNTH_BSEEQ"),
                ("IN9999S01042", "Synthetic Zero-Fund Bank Ltd", "Financial Services", MarketCapCategory.LARGE, Exchange.NSE, "SYNTH_NODATA"),
                ("IN9999S01059", "Synthetic Thin Liquidity Eq", "Energy", MarketCapCategory.SMALL, Exchange.NSE, "SYNTH_THIN"),
            ]
            inst_by_sym: dict[str, Instrument] = {}
            for isin, name, sector, mcap, exch, sym in inst_specs:
                inst = Instrument(
                    isin=isin,
                    company_name=name,
                    sector=sector,
                    market_cap_category=mcap,
                    active=True,
                )
                sess.add(inst)
                sess.flush()
                sess.add(
                    ExchangeListing(instrument_id=inst.id, exchange=exch, symbol=sym, segment="EQ")
                )
                inst_by_sym[sym] = inst

            # Indices: 220 trading sessions (strictly valid synthetic benchmark progression)
            for idx_num, dt in enumerate(days_220):
                wave = ((idx_num % 7) - 3) * 140.0
                n_close = round(22000.0 + idx_num * 9.0 + wave, 2)
                s_close = round(72000.0 + idx_num * 29.0 + wave * 3.0, 2)
                sess.add(
                    MarketIndex(
                        name="NIFTY 50",
                        date=dt,
                        open=round(n_close * 0.997, 2),
                        high=round(n_close * 1.006, 2),
                        low=round(n_close * 0.994, 2),
                        close=n_close,
                        volume=None,
                        source=SYNTH_SOURCE,
                        retrieved_at=now_utc,
                    )
                )
                sess.add(
                    MarketIndex(
                        name="SENSEX",
                        date=dt,
                        open=round(s_close * 0.997, 2),
                        high=round(s_close * 1.006, 2),
                        low=round(s_close * 0.994, 2),
                        close=s_close,
                        volume=None,
                        source=SYNTH_SOURCE,
                        retrieved_at=now_utc,
                    )
                )

            def _seed_series(sym: str, bar_dates: list[date], start_px: float, step: float, vol: int) -> float:
                iid = inst_by_sym[sym].id
                base_offset = len(days_220) - len(bar_dates)
                closes: list[float] = []
                for idx_num, dt in enumerate(bar_dates):
                    g_idx = idx_num + base_offset
                    mkt_osc = ((g_idx % 7) - 3) * 0.70
                    idio_osc = ((idx_num % 5) - 2) * 0.15
                    c = round(start_px + idx_num * step + mkt_osc + idio_osc, 2)
                    closes.append(c)
                    sess.add(
                        MarketPrice(
                            instrument_id=iid,
                            trading_date=dt,
                            open=round(c * 0.996, 2),
                            high=round(c * 1.012, 2),
                            low=round(c * 0.992, 2),
                            close=c,
                            volume=vol,
                            source=SYNTH_SOURCE,
                            retrieved_at=now_utc,
                        )
                    )
                    if idx_num > 0:
                        ret_1d = round((c / closes[idx_num - 1]) - 1.0, 6)
                        sess.add(
                            DailyReturn(instrument_id=iid, date=dt, return_1d=ret_1d)
                        )
                return closes[-1]

            infy_last = _seed_series("SYNTH_INFY", days_220, 100.0, 0.16, 150_000)
            tcs_last = _seed_series("SYNTH_TCS", days_220, 100.0, 0.08, 120_000)
            bse_last = _seed_series("SYNTH_BSEEQ", days_220, 100.0, 0.06, 110_000)
            _seed_series("SYNTH_NODATA", days_220[-60:], 100.0, 0.04, 90_000)
            _seed_series("SYNTH_THIN", days_220[-10:], 100.0, 0.05, 80_000)

            # Fundamentals for SYNTH_INFY, SYNTH_TCS, SYNTH_BSEEQ (strictly historical published_at)
            for sym, scale in (("SYNTH_INFY", 1.0), ("SYNTH_TCS", 1.2), ("SYNTH_BSEEQ", 0.7)):
                iid = inst_by_sym[sym].id
                for fy, rev_mult in ((2025, 1.0), (2026, 1.16)):
                    sess.add(
                        Fundamental(
                            instrument_id=iid,
                            fiscal_year=fy,
                            fiscal_quarter=None,
                            period_end_date=date(fy, 3, 31),
                            published_at=datetime(fy, 5, 15, 12, 0, tzinfo=UTC),
                            revenue=round(10000.0 * scale * rev_mult, 2),
                            operating_profit=round(2600.0 * scale * rev_mult, 2),
                            net_profit=round(1900.0 * scale * rev_mult, 2),
                            eps=round(45.0 * rev_mult, 2),
                            book_value=round(350.0 * rev_mult, 2),
                            roe=22.4,
                            roce=25.1,
                            debt_to_equity=0.12 if fy == 2026 else 0.18,
                            operating_margin=26.0,
                            free_cash_flow=round(1750.0 * scale * rev_mult, 2),
                            promoter_holding_pct=52.5,
                            promoter_pledge_pct=0.0,
                            dividend_yield=1.8,
                            pe_ratio=21.5,
                            pb_ratio=4.2,
                            ev_ebitda=14.1,
                            current_ratio=2.4 if fy == 2026 else 2.1,
                            interest_coverage=28.0,
                            source_url="synthetic://stage07-acceptance",
                        )
                    )

            # Positive news headlines for SYNTH_INFY
            sess.add_all([
                NewsEvent(
                    instrument_id=inst_by_sym["SYNTH_INFY"].id,
                    headline="Synthetic Infosys reports strong digital deal pipeline and margin expansion",
                    source=SYNTH_SOURCE,
                    sentiment=0.75,
                    impact="HIGH",
                    published_at=now_utc - timedelta(days=2),
                    processed_at=now_utc,
                ),
                NewsEvent(
                    instrument_id=inst_by_sym["SYNTH_INFY"].id,
                    headline="Synthetic Infosys announces stable revenue outlook with low debt",
                    source=SYNTH_SOURCE,
                    sentiment=0.6,
                    impact="MEDIUM",
                    published_at=now_utc - timedelta(days=1),
                    processed_at=now_utc,
                ),
            ])
            sess.commit()

            return {
                "instrument_ids": {sym: inst.id for sym, inst in inst_by_sym.items()},
                "latest_closes": {
                    "SYNTH_INFY": infy_last,
                    "SYNTH_TCS": tcs_last,
                    "SYNTH_BSEEQ": bse_last,
                },
            }
    finally:
        engine.dispose()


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
        time.sleep(0.35)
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


class TestStage07LiveEndToEndAcceptance:
    def test_production_safety_and_live_mode_rejection(self):
        with pytest.raises(ValidationError):
            Settings(trading_mode="LIVE")  # type: ignore[arg-type]

        prod_settings = Settings(
            app_env="production",
            yfinance_enabled=True,
            analysis_allow_provider_fallback=True,
        )
        assert prod_settings.is_external_provider_permitted is False

        default_dev = Settings(app_env="development")
        assert default_dev.analysis_allow_provider_fallback is False
        assert default_dev.is_external_provider_permitted is False

    @pytest.mark.asyncio
    async def test_full_stack_live_uvicorn_plus_nextjs_acceptance_journeys(self):
        sync_url, async_url = get_test_db_urls()
        assert (FRONTEND_DIR / ".next").is_dir(), "Run `npm run build` in frontend/ first"

        seeded = seed_acceptance_fixture(sync_url)
        infy_id = seeded["instrument_ids"]["SYNTH_INFY"]
        tcs_id = seeded["instrument_ids"]["SYNTH_TCS"]
        thin_id = seeded["instrument_ids"]["SYNTH_THIN"]
        infy_px = float(seeded["latest_closes"]["SYNTH_INFY"])
        tcs_px = float(seeded["latest_closes"]["SYNTH_TCS"])

        api_port = _free_port()
        web_port = _free_port()

        api_env = {
            **os.environ,
            "DATABASE_URL": async_url,
            "DATABASE_URL_SYNC": sync_url,
            "TRADING_MODE": "PAPER",
            "INITIAL_CAPITAL": "5000.0",
            "ANALYSIS_ALLOW_PROVIDER_FALLBACK": "false",
            "APP_ENV": "development",
            "PYTHONPATH": str(REPO_ROOT),
        }
        web_env = {
            **os.environ,
            "BACKEND_INTERNAL_URL": f"http://127.0.0.1:{api_port}",
            "NEXT_PUBLIC_API_URL": "/api/v1",
            "PORT": str(web_port),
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
        next_bin = FRONTEND_DIR / "node_modules" / "next" / "dist" / "bin" / "next"
        web_proc = subprocess.Popen(
            ["node", str(next_bin), "start", "-p", str(web_port), "-H", "127.0.0.1"],
            cwd=str(FRONTEND_DIR),
            env=web_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            text=True,
        )

        try:
            _wait_http_ok(f"http://127.0.0.1:{api_port}/health", timeout_s=25.0)
            _wait_http_ok(f"http://127.0.0.1:{web_port}/login", timeout_s=25.0)

            base_web = f"http://127.0.0.1:{web_port}"
            api_base = f"{base_web}/api/v1"

            async with httpx.AsyncClient(base_url=base_web, timeout=20.0) as client:
                # Verify Next.js serves every Stage 0.6 route cleanly without legacy branding
                for route in (
                    "/",
                    "/login",
                    "/register",
                    "/market-scanner",
                    "/stock-analysis",
                    "/portfolio",
                    "/approvals",
                    "/risk-centre",
                    "/assistant",
                ):
                    page_resp = await client.get(route)
                    assert page_resp.status_code == 200, f"Route {route} returned {page_resp.status_code}"
                    assert "StockPile" in page_resp.text
                    assert "ArthNex AI" not in page_resp.text

                # Direct backend health reports PAPER mode
                health = httpx.get(f"http://127.0.0.1:{api_port}/health", timeout=5.0)
                assert health.status_code == 200
                assert health.json()["trading_mode"] == "PAPER"

                # Proxy prefix restriction blocks non-/api/v1 and encoded dot-segment paths
                assert (await client.get("/api/openapi.json")).status_code == 400
                assert (await client.get("/api/v1/%2e%2e/docs")).status_code == 400

                # ── JOURNEY 1: Auth Lifecycle Across Live Next.js Proxy ──
                unauth_ports = await client.get(f"{api_base}/portfolios/")
                assert unauth_ports.status_code in (401, 403)

                long_pw = "Stage07StrongPassphrase-" + ("A" * 80)
                reg = await client.post(
                    f"{api_base}/auth/register",
                    json={"email": "stage07_user@stockpile.com", "password": long_pw},
                )
                assert reg.status_code == 201
                access_1 = reg.json()["access_token"]
                assert REFRESH_COOKIE_NAME in reg.cookies
                set_cookie_hdr = (reg.headers.get("set-cookie") or "").lower()
                assert "httponly" in set_cookie_hdr
                assert "samesite=lax" in set_cookie_hdr

                # Verify DB hash uses Argon2id (not bcrypt)
                sync_eng = create_engine(sync_url, future=True)
                try:
                    with Session(sync_eng) as sess:
                        reg_user = sess.execute(
                            select(User).where(User.email == "stage07_user@stockpile.com")
                        ).scalar_one()
                        assert reg_user.password_hash.startswith("$argon2id$")
                finally:
                    sync_eng.dispose()

                # Simulate page refresh: drop Bearer token and recover exclusively from HttpOnly cookie
                refresh_resp = await client.post(f"{api_base}/auth/refresh", json={})
                assert refresh_resp.status_code == 200
                access_2 = refresh_resp.json()["access_token"]
                assert access_2 != access_1

                me_resp = await client.get(
                    f"{api_base}/auth/me", headers={"Authorization": f"Bearer {access_2}"}
                )
                assert me_resp.status_code == 200
                assert me_resp.json()["email"] == "stage07_user@stockpile.com"

                # Legacy bcrypt user logs in & upgrades transparently to Argon2id
                async with httpx.AsyncClient(base_url=base_web, timeout=20.0) as leg_client:
                    leg_login = await leg_client.post(
                        f"{api_base}/auth/login",
                        json={"email": "stage07_legacy@stockpile.com", "password": "LegacyStage07Pass!"},
                    )
                    assert leg_login.status_code == 200
                sync_eng = create_engine(sync_url, future=True)
                try:
                    with Session(sync_eng) as sess:
                        leg_row = sess.execute(
                            select(User).where(User.email == "stage07_legacy@stockpile.com")
                        ).scalar_one()
                        assert leg_row.password_hash.startswith("$argon2id$")
                finally:
                    sync_eng.dispose()

                # Logout clears cookie; post-logout cookie refresh must 401
                out_resp = await client.post(f"{api_base}/auth/logout", json={})
                assert out_resp.status_code == 200
                post_out = await client.post(f"{api_base}/auth/refresh", json={})
                assert post_out.status_code == 401

                # Re-login primary acceptance user & register stranger user
                relogin = await client.post(
                    f"{api_base}/auth/login",
                    json={"email": "stage07_user@stockpile.com", "password": long_pw},
                )
                assert relogin.status_code == 200
                auth_h = {"Authorization": f"Bearer {relogin.json()['access_token']}"}

                async with httpx.AsyncClient(base_url=base_web, timeout=20.0) as stranger_client:
                    s_reg = await stranger_client.post(
                        f"{api_base}/auth/register",
                        json={"email": "stage07_stranger@stockpile.com", "password": "StrangerPass123!"},
                    )
                    assert s_reg.status_code == 201
                    stranger_h = {"Authorization": f"Bearer {s_reg.json()['access_token']}"}

                # ── JOURNEY 2: Market Research, Search, Analysis, Scanner ──
                mkt_resp = await client.get(f"{api_base}/market/overview", headers=auth_h)
                assert mkt_resp.status_code == 200
                mkt_json = mkt_resp.json()
                assert mkt_json["nifty_50"] is not None and mkt_json["sensex"] is not None
                assert mkt_json["source"] == "postgresql"
                assert mkt_json["warnings"] == []

                inst_resp = await client.get(
                    f"{api_base}/market/instruments?query=SYNTH_", headers=auth_h
                )
                assert inst_resp.status_code == 200
                syms = {row["symbol"]: row["exchange"] for row in inst_resp.json()}
                assert syms["SYNTH_INFY"] == "NSE"
                assert syms["SYNTH_BSEEQ"] == "BSE"

                # Full analysis on strong NSE fixture
                an_infy = await client.get(
                    f"{api_base}/analysis/SYNTH_INFY?exchange=NSE", headers=auth_h
                )
                assert an_infy.status_code == 200
                infy_json = an_infy.json()
                assert infy_json["instrument_id"] == infy_id
                assert infy_json["scores"]["ml_score"] is None
                assert infy_json["scores"]["composite_score"] is not None
                assert infy_json["data_coverage"] > 0.5
                assert len(infy_json["evidence"]) > 0
                assert infy_json["persisted"] is True
                assert infy_json["source"] == "postgresql"

                # Full analysis on BSE fixture
                an_bse = await client.get(
                    f"{api_base}/analysis/SYNTH_BSEEQ?exchange=BSE", headers=auth_h
                )
                assert an_bse.status_code == 200
                assert an_bse.json()["persisted"] is True

                # Insufficient fundamental data fixture: never fabricates fundamental or composite score
                an_nodata = await client.get(
                    f"{api_base}/analysis/SYNTH_NODATA?exchange=NSE", headers=auth_h
                )
                assert an_nodata.status_code == 200
                nodata_json = an_nodata.json()
                assert nodata_json["scores"]["ml_score"] is None
                assert nodata_json["scores"]["fundamental_score"] is None
                fund_nodata = await client.get(
                    f"{api_base}/analysis/SYNTH_NODATA/fundamental?exchange=NSE", headers=auth_h
                )
                assert fund_nodata.status_code == 200
                assert fund_nodata.json()["insufficient_evidence"] is True
                assert fund_nodata.json()["score"] is None
                assert fund_nodata.json()["data_quality"]["periods"] == 0

                # Missing symbol stays 404 (external providers disabled)
                missing_sym = await client.get(
                    f"{api_base}/analysis/NOT_IN_DB_XYZ?exchange=NSE", headers=auth_h
                )
                assert missing_sym.status_code == 404

                # Scanner queries persisted stock_analyses with BSE exchange propagation
                scan_resp = await client.post(
                    f"{api_base}/scanner/run",
                    json={"sort_by": "composite_score", "limit": 50},
                    headers=auth_h,
                )
                assert scan_resp.status_code == 200
                scan_rows = {r["symbol"]: r for r in scan_resp.json()["results"]}
                assert "SYNTH_INFY" in scan_rows
                assert scan_rows["SYNTH_BSEEQ"]["exchange"] == "BSE"
                assert (
                    await client.post(
                        f"{api_base}/scanner/run", json={"sort_by": "invalid_col"}, headers=auth_h
                    )
                ).status_code == 422

                # ── JOURNEY 3: Complete Paper Trading Lifecycle (INR 5,000) ──
                assert (
                    await client.post(
                        f"{api_base}/portfolios/",
                        json={"name": "   ", "initial_capital": 5000.0},
                        headers=auth_h,
                    )
                ).status_code == 422

                p_create = await client.post(
                    f"{api_base}/portfolios/",
                    json={"name": "Acceptance Paper", "initial_capital": 5000.0},
                    headers=auth_h,
                )
                assert p_create.status_code == 201
                port_json = p_create.json()
                pid = port_json["id"]
                assert port_json["trading_mode"] == "PAPER"
                assert port_json["cash_balance"] == 5000.0

                # Reject fractional shares
                assert (
                    await client.post(
                        f"{api_base}/proposals/?portfolio_id={pid}",
                        json={
                            "instrument_id": infy_id,
                            "side": "BUY",
                            "quantity": 1.5,
                            "entry_price": infy_px,
                            "stop_loss": round(infy_px - 2.0, 2),
                        },
                        headers=auth_h,
                    )
                ).status_code == 422

                # Create valid BUY proposal: 7 shares (~₹945 <= 20% of ₹5000), stop_loss infy_px-2 (risk=₹14 <= ₹25)
                buy_sl = round(infy_px - 2.0, 2)
                p_buy = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={
                        "instrument_id": infy_id,
                        "side": "BUY",
                        "quantity": 7,
                        "entry_price": infy_px,
                        "stop_loss": buy_sl,
                    },
                    headers={**auth_h, "Idempotency-Key": "s07-prop-buy1"},
                )
                assert p_buy.status_code == 201
                buy_prop_id = p_buy.json()["id"]

                # Approve BUY + verify execution
                ex_buy = await client.post(
                    f"{api_base}/proposals/{buy_prop_id}/approve",
                    headers={**auth_h, "Idempotency-Key": "s07-exec-buy1"},
                )
                assert ex_buy.status_code == 200
                ex_buy_json = ex_buy.json()
                assert ex_buy_json["status"] == "EXECUTED"
                assert ex_buy_json["trade"]["stamp_duty"] > 0.0
                assert ex_buy_json["trade"]["total_charges"] > 0.0
                assert ex_buy_json["holding"]["quantity"] == 7

                # Replay idempotency key returns identical result without duplicate trade
                ex_replay = await client.post(
                    f"{api_base}/proposals/{buy_prop_id}/approve",
                    headers={**auth_h, "Idempotency-Key": "s07-exec-buy1"},
                )
                assert ex_replay.status_code == 200
                assert ex_replay.json()["idempotent_replay"] is True
                assert ex_replay.json()["trade"]["id"] == ex_buy_json["trade"]["id"]

                # Partial SELL (3 of 7 shares)
                p_sell1 = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={"instrument_id": infy_id, "side": "SELL", "quantity": 3, "entry_price": infy_px},
                    headers=auth_h,
                )
                assert p_sell1.status_code == 201
                ex_sell1 = await client.post(
                    f"{api_base}/proposals/{p_sell1.json()['id']}/approve",
                    headers={**auth_h, "Idempotency-Key": "s07-exec-sell1"},
                )
                assert ex_sell1.status_code == 200
                assert ex_sell1.json()["trade"]["stt"] > 0.0
                assert ex_sell1.json()["holding"]["quantity"] == 4
                assert ex_sell1.json()["trade"]["realized_pnl"] is not None

                # Reuse portfolio-scoped idempotency key on different proposal -> 409 Conflict
                p_sell2 = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={"instrument_id": infy_id, "side": "SELL", "quantity": 4, "entry_price": infy_px},
                    headers=auth_h,
                )
                assert p_sell2.status_code == 201
                sell2_id = p_sell2.json()["id"]
                assert (
                    await client.post(
                        f"{api_base}/proposals/{sell2_id}/approve",
                        headers={**auth_h, "Idempotency-Key": "s07-exec-buy1"},
                    )
                ).status_code == 409

                # Concurrent double-approval race over HTTP/Next.js proxy -> exactly 1 succeeds, 1 conflicts
                r_a, r_b = await asyncio.gather(
                    client.post(
                        f"{api_base}/proposals/{sell2_id}/approve",
                        headers={**auth_h, "Idempotency-Key": "s07-race-a"},
                    ),
                    client.post(
                        f"{api_base}/proposals/{sell2_id}/approve",
                        headers={**auth_h, "Idempotency-Key": "s07-race-b"},
                    ),
                )
                statuses = sorted([r_a.status_code, r_b.status_code])
                assert statuses == [200, 409]

                # Closed ledger reconciliation identity exact to ₹0.01
                p_after = (await client.get(f"{api_base}/portfolios/{pid}", headers=auth_h)).json()
                assert (await client.get(f"{api_base}/portfolios/{pid}/holdings", headers=auth_h)).json() == []
                orders = (await client.get(f"{api_base}/portfolios/{pid}/orders", headers=auth_h)).json()
                trades = (await client.get(f"{api_base}/portfolios/{pid}/trades", headers=auth_h)).json()
                assert len(orders) == 3 and len(trades) == 3
                cash_final = Decimal(str(p_after["cash_balance"]))
                rpnl_total = Decimal(str(p_after["realized_pnl"]))
                assert abs((cash_final - Decimal("5000.00")) - rpnl_total) <= Decimal("0.01")

                # ── JOURNEY 4: Risk, Stress Test & Hard Rejection Gates ──
                # Re-enter valid 7-share position (~₹945 <= 20% cap) to test invested risk + concentration gates
                p_buy2 = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={
                        "instrument_id": infy_id,
                        "side": "BUY",
                        "quantity": 7,
                        "entry_price": infy_px,
                        "stop_loss": round(infy_px - 2.0, 2),
                    },
                    headers=auth_h,
                )
                assert p_buy2.status_code == 201
                assert (
                    await client.post(
                        f"{api_base}/proposals/{p_buy2.json()['id']}/approve",
                        headers={**auth_h, "Idempotency-Key": "s07-exec-buy2"},
                    )
                ).status_code == 200

                risk_resp = await client.get(f"{api_base}/risk/portfolio/{pid}", headers=auth_h)
                assert risk_resp.status_code == 200
                r_json = risk_resp.json()
                assert r_json["concentration"]["num_holdings"] == 1
                assert r_json["cash_yield_assumed"] == 0.0
                assert r_json["beta_vs_nifty"] is not None
                assert r_json["max_drawdown"] <= 0.0

                stress_resp = await client.post(
                    f"{api_base}/risk/stress-test",
                    json={"nifty_drop_pct": -10.0, "portfolio_id": pid},
                    headers=auth_h,
                )
                assert stress_resp.status_code == 200
                assert stress_resp.json()["estimated_impact_inr"] < 0.0

                # Prohibited #1: Thin volume history (<20 sessions) fails closed 422
                thin_prop = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={
                        "instrument_id": thin_id,
                        "side": "BUY",
                        "quantity": 5,
                        "entry_price": 100.4,
                        "stop_loss": 97.5,
                    },
                    headers=auth_h,
                )
                assert thin_prop.status_code == 201
                thin_rej = await client.post(
                    f"{api_base}/proposals/{thin_prop.json()['id']}/approve",
                    headers={**auth_h, "Idempotency-Key": "s07-rej-thin"},
                )
                assert thin_rej.status_code == 422

                # Prohibited #2: Exceeding 20% single-stock cap on repeat BUY fails closed 422
                cap_prop = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={
                        "instrument_id": infy_id,
                        "side": "BUY",
                        "quantity": 2,
                        "entry_price": infy_px,
                        "stop_loss": round(infy_px - 1.0, 2),
                    },
                    headers=auth_h,
                )
                assert cap_prop.status_code == 201
                cap_rej = await client.post(
                    f"{api_base}/proposals/{cap_prop.json()['id']}/approve",
                    headers={**auth_h, "Idempotency-Key": "s07-rej-cap"},
                )
                assert cap_rej.status_code == 422
                assert "20%" in str(cap_rej.json()).lower()

                # Prohibited #3: Same-sector >35% check via SYNTH_TCS (single stock ~18.8% <= 20%, combined IT ~37.7% > 35%)
                sec_prop = await client.post(
                    f"{api_base}/proposals/?portfolio_id={pid}",
                    json={
                        "instrument_id": tcs_id,
                        "side": "BUY",
                        "quantity": 8,
                        "entry_price": tcs_px,
                        "stop_loss": round(tcs_px - 1.0, 2),
                    },
                    headers=auth_h,
                )
                assert sec_prop.status_code == 201
                sec_rej = await client.post(
                    f"{api_base}/proposals/{sec_prop.json()['id']}/approve",
                    headers={**auth_h, "Idempotency-Key": "s07-rej-sector"},
                )
                assert sec_rej.status_code == 422
                assert "35%" in str(sec_rej.json()).lower()

                # Verify Cross-User IDOR isolation across private routes
                for idor_get in (
                    f"{api_base}/portfolios/{pid}",
                    f"{api_base}/portfolios/{pid}/holdings",
                    f"{api_base}/portfolios/{pid}/orders",
                    f"{api_base}/portfolios/{pid}/trades",
                    f"{api_base}/risk/portfolio/{pid}",
                ):
                    assert (await client.get(idor_get, headers=stranger_h)).status_code == 404
                assert (
                    await client.post(
                        f"{api_base}/risk/stress-test",
                        json={"nifty_drop_pct": -10.0, "portfolio_id": pid},
                        headers=stranger_h,
                    )
                ).status_code == 404
                assert (
                    await client.post(
                        f"{api_base}/proposals/{cap_prop.json()['id']}/approve",
                        headers=stranger_h,
                    )
                ).status_code == 404

                # Verify RISK_GATE_REJECTED AuditLogs were persisted for prohibited trades
                sync_eng = create_engine(sync_url, future=True)
                try:
                    with Session(sync_eng) as sess:
                        rej_audits = sess.execute(
                            select(AuditLog).where(AuditLog.action == "RISK_GATE_REJECTED")
                        ).scalars().all()
                        assert len(rej_audits) >= 3
                finally:
                    sync_eng.dispose()
        finally:
            _terminate_proc(web_proc)
            _terminate_proc(api_proc)
            cleanup_acceptance_fixture(sync_url)

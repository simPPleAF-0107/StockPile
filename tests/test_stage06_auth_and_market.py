"""
StockPile — Stage 0.6 Auth (Argon2id + Cookie Refresh) & DB Instrument Search Tests
"""
from __future__ import annotations

import os
from datetime import timedelta
from unittest.mock import patch

import bcrypt
import httpx
import pytest
from dotenv import dotenv_values
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from backend.app.api.auth import REFRESH_COOKIE_NAME
from backend.app.core.security import (
    create_access_token,
    hash_password,
    password_needs_rehash,
    verify_password,
)
from backend.app.database.models.instrument import (
    Exchange,
    ExchangeListing,
    Instrument,
    MarketCapCategory,
)
from backend.app.database.models.user import User
from backend.app.database.session import get_db
from backend.app.main import app


def _get_test_db_async_url() -> str:
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not configured")
    url = make_url(raw).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
    if "stockpile_test_db" not in url:
        raise RuntimeError("Refusing to run DB integration tests against non-test database")
    return url


class TestArgon2idPasswordMigration:
    def test_argon2id_supports_long_passwords_without_72_byte_truncation(self):
        prefix = "S" * 72
        pw_a = prefix + "-alpha-passphrase"
        pw_b = prefix + "-bravo-passphrase"
        hashed_a = hash_password(pw_a)

        assert hashed_a.startswith("$argon2id$")
        assert verify_password(pw_a, hashed_a) is True
        assert verify_password(pw_b, hashed_a) is False
        assert password_needs_rehash(hashed_a) is False

    def test_legacy_bcrypt_verifies_under_72_bytes_and_flags_rehash(self):
        legacy_pw = "LegacyBcryptPass123!"
        legacy_hash = bcrypt.hashpw(legacy_pw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        assert verify_password(legacy_pw, legacy_hash) is True
        assert verify_password("WrongPass!", legacy_hash) is False
        # Fail closed if someone passes >72 bytes against a legacy bcrypt hash
        assert verify_password(legacy_pw + ("X" * 65), legacy_hash) is False
        assert password_needs_rehash(legacy_hash) is True


class TestAuthCookieFlowAndInstrumentSearch:
    @pytest.mark.asyncio
    async def test_register_login_rehash_cookie_refresh_logout_and_instrument_search(self):
        async_url = _get_test_db_async_url()
        engine = create_async_engine(async_url, future=True)

        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(
                    bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )
                try:
                    # Seed legacy bcrypt user + active/inactive instruments
                    legacy_pw = "MigrateMe123!"
                    legacy_hash = bcrypt.hashpw(
                        legacy_pw.encode("utf-8"), bcrypt.gensalt()
                    ).decode("utf-8")
                    legacy_user = User(
                        email="stage06_legacy@stockpile.com",
                        password_hash=legacy_hash,
                        is_active=True,
                    )
                    inst_infy = Instrument(
                        isin="INE009A01021",
                        company_name="Infosys Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.LARGE,
                        active=True,
                    )
                    inst_inactive = Instrument(
                        isin="INE009A01099",
                        company_name="Delisted Eq Ltd",
                        sector="Information Technology",
                        market_cap_category=MarketCapCategory.SMALL,
                        active=False,
                    )
                    session.add_all([legacy_user, inst_infy, inst_inactive])
                    await session.flush()
                    session.add(
                        ExchangeListing(
                            instrument_id=inst_infy.id,
                            exchange=Exchange.NSE,
                            symbol="INFY",
                            segment="EQ",
                        )
                    )
                    session.add(
                        ExchangeListing(
                            instrument_id=inst_inactive.id,
                            exchange=Exchange.NSE,
                            symbol="DELIST",
                            segment="EQ",
                        )
                    )
                    await session.flush()

                    async def _override_get_db():
                        yield session

                    app.dependency_overrides[get_db] = _override_get_db
                    try:
                        async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app), base_url="http://test"
                        ) as client:
                            # 1. Register new user with 100-char Argon2id passphrase + HttpOnly refresh cookie
                            long_pw = "Passphrase-" + ("X" * 89)
                            reg = await client.post(
                                "/api/v1/auth/register",
                                json={"email": "stage06_new@stockpile.com", "password": long_pw},
                            )
                            assert reg.status_code == 201
                            reg_json = reg.json()
                            assert reg_json["token_type"] == "bearer"
                            assert reg.cookies.get(REFRESH_COOKIE_NAME)

                            # Newly stored DB hash uses Argon2id (not bcrypt)
                            new_user = (
                                await session.execute(
                                    select(User).where(User.email == "stage06_new@stockpile.com")
                                )
                            ).scalar_one()
                            assert new_user.password_hash.startswith("$argon2id$")

                            # 2. Cookie-based refresh works with empty JSON body & expired access token is rejected
                            expired_token = create_access_token(
                                new_user.id, expires_delta=timedelta(minutes=-5)
                            )
                            me_expired = await client.get(
                                "/api/v1/auth/me",
                                headers={"Authorization": f"Bearer {expired_token}"},
                            )
                            assert me_expired.status_code == 401

                            refreshed = await client.post("/api/v1/auth/refresh", json={})
                            assert refreshed.status_code == 200
                            new_access = refreshed.json()["access_token"]

                            me_ok = await client.get(
                                "/api/v1/auth/me",
                                headers={"Authorization": f"Bearer {new_access}"},
                            )
                            assert me_ok.status_code == 200
                            assert me_ok.json()["email"] == "stage06_new@stockpile.com"

                            # 3. DB-only instrument search requires auth, filters query, excludes inactive
                            unauth_search = await client.get("/api/v1/market/instruments")
                            assert unauth_search.status_code in (401, 403)

                            with patch(
                                "backend.app.api.market.get_registry",
                                side_effect=AssertionError("DB search must not touch providers"),
                            ):
                                search_resp = await client.get(
                                    "/api/v1/market/instruments?query=inf&exchange=NSE",
                                    headers={"Authorization": f"Bearer {new_access}"},
                                )
                            assert search_resp.status_code == 200
                            items = search_resp.json()
                            assert len(items) == 1
                            assert items[0]["symbol"] == "INFY"
                            assert items[0]["instrument_id"] == inst_infy.id

                            # 4. Logout clears refresh cookie and subsequent cookie-only refresh returns 401 with Set-Cookie deletion
                            out_resp = await client.post("/api/v1/auth/logout", json={})
                            assert out_resp.status_code == 200
                            after_logout_refresh = await client.post("/api/v1/auth/refresh", json={})
                            assert after_logout_refresh.status_code == 401
                            assert REFRESH_COOKIE_NAME in (
                                after_logout_refresh.headers.get("set-cookie") or ""
                            )

                            # Invalid token on refresh also clears cookie via 401 Set-Cookie header
                            bad_refresh = await client.post(
                                "/api/v1/auth/refresh",
                                json={"refresh_token": "not-a-valid-jwt"},
                            )
                            assert bad_refresh.status_code == 401
                            assert REFRESH_COOKIE_NAME in (
                                bad_refresh.headers.get("set-cookie") or ""
                            )

                            # 5. Legacy bcrypt login succeeds AND automatically upgrades hash to Argon2id
                            leg_login = await client.post(
                                "/api/v1/auth/login",
                                json={"email": "stage06_legacy@stockpile.com", "password": legacy_pw},
                            )
                            assert leg_login.status_code == 200
                            await session.refresh(legacy_user)
                            assert legacy_user.password_hash.startswith("$argon2id$")
                            assert verify_password(legacy_pw, legacy_user.password_hash) is True
                    finally:
                        app.dependency_overrides.clear()
                finally:
                    await session.close()
                    if outer_tx.is_active:
                        await outer_tx.rollback()
        finally:
            await engine.dispose()

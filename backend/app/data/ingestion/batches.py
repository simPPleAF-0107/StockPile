"""
StockPile — Deterministic Ingestion Batch Coordinator & Provenance Ledger (Stage 1.1)

Computes canonical SHA-256 dataset identities keyed by `(dataset_type, source, checksum_sha256)`,
prevents duplicate imports or misleading batch records, sanitizes metadata to avoid path/secret
leaks, and enforces the distinction between `synthetic`, `local_unverified`, and `official_feed`.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from io import StringIO
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.data.ingestion.csv_loader import (
    compute_csv_sha256,
    parse_corporate_actions_csv,
    parse_fundamentals_csv,
    parse_index_constituents_csv,
    parse_index_ohlcv_csv,
    parse_market_cap_csv,
    parse_ohlcv_csv,
    parse_universe_csv,
)
from backend.app.data.ingestion.fundamental_loader import (
    ingest_fundamentals,
    validate_inr_monetary_unit,
)
from backend.app.data.ingestion.index_loader import ingest_index_ohlcv
from backend.app.data.ingestion.instrument_loader import ingest_instruments
from backend.app.data.ingestion.market_cap import ingest_market_cap_history
from backend.app.data.ingestion.price_loader import ingest_ohlcv
from backend.app.data.ingestion.universe import (
    assert_matching_row_provenance,
    ingest_index_constituents,
    resolve_provenance_flags,
)
from backend.app.data.normalization.corporate_actions import ingest_corporate_actions
from backend.app.database.models.market_data import IngestionBatch

VALID_DATASET_TYPES = {
    "instruments",
    "market_prices",
    "market_indices",
    "index_constituents",
    "corporate_actions",
    "market_cap_history",
    "fundamentals",
}

_FORBIDDEN_META_TOKENS = ("path", "file", "url", "secret", "token", "password", "key", "dsn")
_DSN_RE = re.compile(
    r"(?i)\b(?:postgresql|postgres|mysql|sqlite|mssql|oracle|redis|amqp|mongodb)"
    r"(?:\+[a-z0-9_]+)?://[^\s\"'\]\)]+"
)
_URL_RE = re.compile(r"(?i)https?://[^\s\"'\]\)]+")
_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?:[^\s\"',;\]\)]+)?")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9_.-]+\\[^\s\"',;\]\)]+")
_UNIX_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_:/])/(?:home|Users|root|etc|var|opt|tmp|app|srv|mnt|data|secrets|workspace|private)"
    r"(?:/[^\s\"',;\]\)]*)?"
)
_SENSITIVE_FILE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])(?:\.env(?:\.[A-Za-z0-9_-]+)?|[A-Za-z0-9_.-]+\.(?:pem|key|p12|pfx|crt))\b"
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(?:\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]+)?"
    r"|(?:\"|')?\b[A-Za-z0-9_.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|auth[_-]?key|auth[_-]?token|private[_-]?key|key)\b(?:\"|')?\s*[:=]\s*(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s,;\"'\}\]]+))"
)
_NON_INR_HEADER_HINT_RE = re.compile(
    r"(?i)(?:"
    r"(?:_crores?|_crs?|_cr|_lakhs?|_lacs?|_lac|in_crores|in_crs?|in_lakhs|in_lacs?|_usd|_eur|_gbp|_jpy|_millions?|_billions?)(?=_|\b|$)"
    r"|[\(\[\s](?:in\s*)?(?:crs?|crores?|lacs?|lakhs?|lac|mn|millions?|bn|billions?|usd|eur|gbp|jpy)\b[\)\]]?"
    r")"
)
_FUNDAMENTAL_UNIT_COLUMNS = ("monetary_unit", "currency_unit", "unit", "scale", "reporting_unit")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    if hasattr(obj, "value"):
        return obj.value
    raise TypeError(f"Unsupported type for canonical checksum: {type(obj).__name__}")


def compute_canonical_checksum(payload: bytes | str | pd.DataFrame | Sequence[dict[str, Any]]) -> str:
    """Compute a deterministic lowercase hex SHA-256 checksum for any supported payload."""
    if isinstance(payload, bytes):
        return hashlib.sha256(payload).hexdigest()
    if isinstance(payload, str):
        return compute_csv_sha256(payload)
    if isinstance(payload, pd.DataFrame):
        if payload.empty:
            canonical = "[]"
        else:
            sorted_cols = sorted(str(c) for c in payload.columns)
            records = payload[sorted_cols].to_dict(orient="records")
            canonical = json.dumps(records, sort_keys=True, default=_json_default, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    canonical = json.dumps(list(payload), sort_keys=True, default=_json_default, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _scrub_sensitive_text(text: str) -> str:
    """Scrub embedded DSNs, URLs, paths, .env files, and token values in strings."""
    cleaned = _DSN_RE.sub("[REDACTED_DSN]", text)
    cleaned = _URL_RE.sub("[REDACTED_URL]", cleaned)
    cleaned = _WIN_PATH_RE.sub("[REDACTED_PATH]", cleaned)
    cleaned = _UNC_PATH_RE.sub("[REDACTED_PATH]", cleaned)
    cleaned = _UNIX_PATH_RE.sub("[REDACTED_PATH]", cleaned)
    cleaned = _SENSITIVE_FILE_RE.sub("[REDACTED_FILE]", cleaned)
    cleaned = _SECRET_VALUE_RE.sub("[REDACTED_SECRET]", cleaned)
    return cleaned


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, dict):
        return sanitize_batch_metadata(val)
    if isinstance(val, list | tuple):
        return [_sanitize_value(item) for item in val]
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, datetime | date):
        return val.isoformat()
    if isinstance(val, str):
        return _scrub_sensitive_text(val)
    return val


def sanitize_batch_metadata(meta: dict[str, Any] | None) -> dict[str, Any] | None:
    """Filter out any filesystem paths, URLs, or secret-looking keys recursively."""
    if meta is None:
        return None
    sanitized: dict[str, Any] = {}
    for k, v in meta.items():
        key_l = str(k).strip().lower()
        if any(tok in key_l for tok in _FORBIDDEN_META_TOKENS):
            continue
        sanitized[str(k)] = _sanitize_value(v)
    return sanitized


@dataclass
class BatchRunOutcome:
    batch_id: str
    duplicate_batch: bool
    dataset_type: str
    source: str
    provenance_tier: str
    is_official_feed: bool
    is_synthetic: bool
    checksum_sha256: str
    rows_total: int
    rows_inserted: int
    rows_skipped: int
    rows_rejected: int
    details: dict[str, Any]


def execute_idempotent_batch(
    session: Session,
    *,
    dataset_type: str,
    source: str,
    checksum_sha256: str,
    rows_total: int,
    worker_fn: Callable[[], tuple[int, int, int, dict[str, Any]]],
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> BatchRunOutcome:
    """Execute ingestion once per unique `(dataset_type, source, checksum_sha256)`."""
    clean_type = dataset_type.strip().lower()
    if clean_type not in VALID_DATASET_TYPES:
        raise ValueError(f"Unsupported dataset_type={dataset_type!r}")
    clean_source = source.strip()
    if not clean_source:
        raise ValueError("source must be non-empty")
    clean_hash = checksum_sha256.strip().lower()
    if len(clean_hash) != 64 or any(c not in "0123456789abcdef" for c in clean_hash):
        raise ValueError("checksum_sha256 must be a 64-char lowercase hex SHA-256 digest")

    tier, official_flag, synth_flag = resolve_provenance_flags(
        is_synthetic=is_synthetic,
        is_official_feed=is_official_feed,
        provenance_tier=provenance_tier,
    )

    existing = session.execute(
        select(IngestionBatch).where(
            IngestionBatch.dataset_type == clean_type,
            IngestionBatch.source == clean_source,
            IngestionBatch.checksum_sha256 == clean_hash,
        )
    ).scalar_one_or_none()
    if existing is not None:
        assert_matching_row_provenance(
            existing,
            dataset_label=f"ingestion_batches:{clean_type}",
            identity_desc=f"source={clean_source}, checksum={clean_hash}",
            source=clean_source,
            provenance_tier=tier,
            is_official_feed=official_flag,
            is_synthetic=synth_flag,
        )
        return BatchRunOutcome(
            batch_id=str(existing.id),
            duplicate_batch=True,
            dataset_type=existing.dataset_type,
            source=existing.source,
            provenance_tier=existing.provenance_tier,
            is_official_feed=existing.is_official_feed,
            is_synthetic=existing.is_synthetic,
            checksum_sha256=existing.checksum_sha256,
            rows_total=existing.rows_total,
            rows_inserted=0,
            rows_skipped=existing.rows_total,
            rows_rejected=0,
            details={"duplicate_of_batch": str(existing.id)},
        )

    started_at = datetime.now(UTC)
    inserted, skipped, rejected, details = worker_fn()
    completed_at = datetime.now(UTC)

    batch = IngestionBatch(
        dataset_type=clean_type,
        source=clean_source,
        provenance_tier=tier,
        is_official_feed=official_flag,
        is_synthetic=synth_flag,
        checksum_sha256=clean_hash,
        rows_total=max(0, int(rows_total)),
        rows_inserted=max(0, int(inserted)),
        rows_skipped=max(0, int(skipped)),
        rows_rejected=max(0, int(rejected)),
        status="COMPLETED",
        started_at=started_at,
        completed_at=completed_at,
        batch_metadata=sanitize_batch_metadata(metadata),
    )
    session.add(batch)
    session.flush()

    return BatchRunOutcome(
        batch_id=str(batch.id),
        duplicate_batch=False,
        dataset_type=batch.dataset_type,
        source=batch.source,
        provenance_tier=batch.provenance_tier,
        is_official_feed=batch.is_official_feed,
        is_synthetic=batch.is_synthetic,
        checksum_sha256=batch.checksum_sha256,
        rows_total=batch.rows_total,
        rows_inserted=batch.rows_inserted,
        rows_skipped=batch.rows_skipped,
        rows_rejected=batch.rows_rejected,
        details=details,
    )


def ingest_universe_csv_batch(
    session: Session,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    fail_on_row_error: bool = False,
) -> BatchRunOutcome:
    parsed = parse_universe_csv(csv_text)
    if fail_on_row_error and parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    rows = [{**row, "is_synthetic": is_synthetic} for row in parsed.valid_rows]

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_instruments(session, rows, fail_on_error=fail_on_row_error)
        inserted = res["created_listings"]
        skipped = res["skipped"]
        rejected = len(parsed.errors) + len(res["rejected"])
        return inserted, skipped, rejected, {**res, "parse_errors": parsed.errors}

    return execute_idempotent_batch(
        session,
        dataset_type="instruments",
        source=source,
        checksum_sha256=parsed.content_sha256,
        rows_total=parsed.rows_total,
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"parse_errors_count": len(parsed.errors)},
    )


def ingest_constituents_csv_batch(
    session: Session,
    index_name: str,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    fail_on_row_error: bool = True,
) -> BatchRunOutcome:
    parsed = parse_index_constituents_csv(csv_text)
    if fail_on_row_error and parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    clean_index = index_name.strip().upper()
    target_rows = [r for r in parsed.valid_rows if r["index_name"] == clean_index]
    checksum = compute_canonical_checksum(target_rows) if target_rows else parsed.content_sha256

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_index_constituents(
            session,
            clean_index,
            target_rows,
            source=source,
            retrieved_at=retrieved_at,
            is_official_feed=is_official_feed,
            is_synthetic=is_synthetic,
            provenance_tier=provenance_tier,
            fail_on_error=fail_on_row_error,
        )
        rejected = len(parsed.errors) + len(res["rejected"])
        return res["inserted"], res["skipped"], rejected, {**res, "parse_errors": parsed.errors}

    return execute_idempotent_batch(
        session,
        dataset_type="index_constituents",
        source=source,
        checksum_sha256=checksum,
        rows_total=len(target_rows) if target_rows else parsed.rows_total,
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"index_name": clean_index},
    )


def ingest_ohlcv_csv_batch(
    session: Session,
    instrument_id: int,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
) -> BatchRunOutcome:
    parsed = parse_ohlcv_csv(csv_text)
    if parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    df = pd.DataFrame(parsed.valid_rows)
    scoped_checksum = compute_canonical_checksum(
        [{"instrument_id": instrument_id, **r} for r in parsed.valid_rows]
    )

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_ohlcv(
            session,
            instrument_id,
            df,
            source=source,
            retrieved_at=retrieved_at,
            is_synthetic=is_synthetic,
            is_official_feed=is_official_feed,
            provenance_tier=provenance_tier,
        )
        return res["inserted"], res["skipped"], 0, res

    return execute_idempotent_batch(
        session,
        dataset_type="market_prices",
        source=source,
        checksum_sha256=scoped_checksum,
        rows_total=parsed.rows_total,
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"instrument_id": instrument_id, "payload_sha256": parsed.content_sha256},
    )


def ingest_index_ohlcv_csv_batch(
    session: Session,
    index_name: str,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
) -> BatchRunOutcome:
    parsed = parse_index_ohlcv_csv(csv_text)
    if parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    clean_index = index_name.strip().upper()
    rows = [r for r in parsed.valid_rows if r["index_name"] == clean_index]
    if not rows:
        raise ValueError(f"No rows matching index_name={clean_index!r} in CSV payload")
    df = pd.DataFrame(rows)
    checksum = compute_canonical_checksum(rows)

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_index_ohlcv(
            session,
            clean_index,
            df,
            source=source,
            retrieved_at=retrieved_at,
            is_synthetic=is_synthetic,
            is_official_feed=is_official_feed,
            provenance_tier=provenance_tier,
        )
        return res["inserted"], res["skipped"], 0, res

    return execute_idempotent_batch(
        session,
        dataset_type="market_indices",
        source=source,
        checksum_sha256=checksum,
        rows_total=len(rows),
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"index_name": clean_index},
    )


def ingest_corporate_actions_csv_batch(
    session: Session,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    fail_on_row_error: bool = True,
) -> BatchRunOutcome:
    parsed = parse_corporate_actions_csv(csv_text)
    if fail_on_row_error and parsed.errors:
        raise ValueError("; ".join(parsed.errors))

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_corporate_actions(
            session,
            parsed.valid_rows,
            source=source,
            retrieved_at=retrieved_at,
            is_official_feed=is_official_feed,
            is_synthetic=is_synthetic,
            provenance_tier=provenance_tier,
            fail_on_error=fail_on_row_error,
        )
        rejected = len(parsed.errors) + len(res["rejected"])
        return res["inserted"], res["skipped"], rejected, {**res, "parse_errors": parsed.errors}

    return execute_idempotent_batch(
        session,
        dataset_type="corporate_actions",
        source=source,
        checksum_sha256=parsed.content_sha256,
        rows_total=parsed.rows_total,
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"parse_errors_count": len(parsed.errors)},
    )


def ingest_market_cap_csv_batch(
    session: Session,
    instrument_id: int,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    derive_from_db_close: bool = False,
) -> BatchRunOutcome:
    parsed = parse_market_cap_csv(csv_text)
    if parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    scoped_checksum = compute_canonical_checksum(
        [{"instrument_id": instrument_id, **r} for r in parsed.valid_rows]
    )

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_market_cap_history(
            session,
            instrument_id,
            parsed.valid_rows,
            source=source,
            retrieved_at=retrieved_at,
            is_official_feed=is_official_feed,
            is_synthetic=is_synthetic,
            provenance_tier=provenance_tier,
            derive_from_db_close=derive_from_db_close,
        )
        return res["inserted"], res["skipped"], 0, res

    return execute_idempotent_batch(
        session,
        dataset_type="market_cap_history",
        source=source,
        checksum_sha256=scoped_checksum,
        rows_total=parsed.rows_total,
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"instrument_id": instrument_id, "payload_sha256": parsed.content_sha256},
    )


def _validate_fundamentals_csv_inr_units(csv_text: str) -> None:
    """Reject CSV payloads carrying non-INR or Lakhs/Crores scaled fundamental headers/units."""
    cleaned = csv_text.lstrip("\ufeff")
    if not cleaned.strip():
        return
    reader = csv.DictReader(StringIO(cleaned))
    if not reader.fieldnames:
        return
    for raw_col in reader.fieldnames:
        if raw_col is None:
            continue
        col_l = str(raw_col).strip()
        if _NON_INR_HEADER_HINT_RE.search(col_l):
            raise ValueError(
                f"Fundamentals CSV header {raw_col!r} indicates non-INR scaling; "
                "StockPile CSV ingestion accepts normalized INR values only"
            )
    normalized_map = {str(h).strip().lower(): h for h in reader.fieldnames if h is not None}
    unit_cols = [normalized_map[c] for c in _FUNDAMENTAL_UNIT_COLUMNS if c in normalized_map]
    if not unit_cols:
        return
    for idx, row in enumerate(reader, start=1):
        for orig_col in unit_cols:
            val = (row.get(orig_col) or "").strip()
            if val:
                validate_inr_monetary_unit(
                    val,
                    field_context=f"fundamentals CSV row {idx} column {orig_col!r}",
                )


def ingest_fundamentals_csv_batch(
    session: Session,
    instrument_id: int,
    csv_text: str,
    *,
    source: str = "local_csv_unverified",
    retrieved_at: datetime | None = None,
    is_official_feed: bool = False,
    is_synthetic: bool = False,
    provenance_tier: str | None = None,
    allow_missing_published_at: bool = False,
    allow_revision_gap: bool = False,
) -> BatchRunOutcome:
    _validate_fundamentals_csv_inr_units(csv_text)
    parsed = parse_fundamentals_csv(
        csv_text, allow_missing_published_at=allow_missing_published_at
    )
    if parsed.errors:
        raise ValueError("; ".join(parsed.errors))
    scoped_checksum = compute_canonical_checksum(
        [{"instrument_id": instrument_id, **r} for r in parsed.valid_rows]
    )

    def _run() -> tuple[int, int, int, dict[str, Any]]:
        res = ingest_fundamentals(
            session,
            instrument_id,
            parsed.valid_rows,
            source=source,
            retrieved_at=retrieved_at,
            is_synthetic=is_synthetic,
            allow_missing_published_at=allow_missing_published_at,
            allow_revision_gap=allow_revision_gap,
        )
        return res["inserted"], res["skipped"], 0, res

    return execute_idempotent_batch(
        session,
        dataset_type="fundamentals",
        source=source,
        checksum_sha256=scoped_checksum,
        rows_total=parsed.rows_total,
        worker_fn=_run,
        is_official_feed=is_official_feed,
        is_synthetic=is_synthetic,
        provenance_tier=provenance_tier,
        metadata={"instrument_id": instrument_id, "payload_sha256": parsed.content_sha256},
    )

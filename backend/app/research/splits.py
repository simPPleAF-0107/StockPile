"""
StockPile — Phase 1 Stage 1.4 Walk-Forward Purging, Embargo & Sealed Holdout Governance

Enforces strict research track governance per Owner Decision 2 & WS1 Sec 7.5:
- Track A (`TRACK_A_PREREGISTERED`): Fixed canonical pre-registered factors (zero parameter
  search) evaluated on purged chronological folds.
- Track B (`TRACK_B_SELECTED`): Train -> Purge (>= h + 1) + Embargo (>= 5) -> Validation ->
  Purge + Embargo -> Sealed Holdout.
- Sealed holdout lock registry preventing multiple holdout evaluations or post-peeking edits.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

SplitTrack = Literal["TRACK_A_PREREGISTERED", "TRACK_B_SELECTED"]


class HoldoutSealedViolationError(RuntimeError):
    """Raised when a sealed holdout window is re-evaluated or contaminated by training overlap."""


@dataclass(frozen=True)
class ChronologicalFold:
    """Single purged & embargoed chronological validation fold."""

    fold_index: int
    track: SplitTrack
    train_start: date
    train_end: date
    eval_start: date
    eval_end: date
    purge_sessions: int
    embargo_sessions: int
    holdout_start: date | None = None
    holdout_end: date | None = None


@dataclass(frozen=True)
class ChronologicalSplitPlan:
    """Complete chronological walk-forward split plan with purge/embargo & holdout metadata."""

    track: SplitTrack
    horizon_sessions: int
    purge_sessions: int
    embargo_sessions: int
    folds: tuple[ChronologicalFold, ...]
    holdout_dates: tuple[date, ...]


def validate_purge_and_embargo(
    *,
    horizon_sessions: int,
    purge_sessions: int | None = None,
    embargo_sessions: int | None = None,
    total_sessions: int = 0,
) -> tuple[int, int]:
    """Enforce `purge_sessions >= horizon_sessions + 1` and `embargo_sessions >= 5`."""
    if horizon_sessions < 1:
        raise ValueError(f"horizon_sessions must be >= 1, got {horizon_sessions}")
    min_purge = horizon_sessions + 1
    eff_purge = min_purge if purge_sessions is None else int(purge_sessions)
    if eff_purge < min_purge:
        raise ValueError(
            f"purge_sessions ({eff_purge}) must be >= horizon_sessions + 1 ({min_purge}) "
            "to prevent overlapping forward-return leakage"
        )
    min_emb = max(5, int(math.ceil(0.01 * max(0, total_sessions))))
    eff_emb = min_emb if embargo_sessions is None else int(embargo_sessions)
    if eff_emb < 5:
        raise ValueError(f"embargo_sessions ({eff_emb}) must be >= 5 sessions")
    return eff_purge, eff_emb


def generate_chronological_splits(
    ordered_sessions: Sequence[date],
    *,
    track: SplitTrack = "TRACK_A_PREREGISTERED",
    horizon_sessions: int = 20,
    min_train_sessions: int = 200,
    eval_window_sessions: int = 100,
    step_sessions: int = 100,
    holdout_sessions: int = 120,
    purge_sessions: int | None = None,
    embargo_sessions: int | None = None,
    anchored_expanding: bool = True,
) -> ChronologicalSplitPlan:
    """Build strictly chronological Track A or Track B splits with verified purge/embargo."""
    sessions = list(ordered_sessions)
    if any(sessions[i] >= sessions[i + 1] for i in range(len(sessions) - 1)):
        raise ValueError("ordered_sessions must be strictly increasing unique trading dates")

    n_sess = len(sessions)
    eff_purge, eff_emb = validate_purge_and_embargo(
        horizon_sessions=horizon_sessions,
        purge_sessions=purge_sessions,
        embargo_sessions=embargo_sessions,
        total_sessions=n_sess,
    )
    if min_train_sessions < 30 or eval_window_sessions < 20 or step_sessions < 1:
        raise ValueError("Invalid split window sizes")

    gap = eff_purge + (eff_emb if track == "TRACK_B_SELECTED" else 0)

    if track == "TRACK_B_SELECTED":
        if holdout_sessions < 40:
            raise ValueError(f"Track B requires holdout_sessions >= 40, got {holdout_sessions}")
        holdout_reserve = eff_purge + eff_emb + holdout_sessions
        if n_sess <= min_train_sessions + gap + eval_window_sessions + holdout_reserve:
            raise ValueError(
                f"Insufficient sessions ({n_sess}) for Track B train + val + purge/embargo + sealed holdout"
            )
        holdout_start_idx = n_sess - holdout_sessions
        dev_end_idx = holdout_start_idx - (eff_purge + eff_emb)
        holdout_dates = tuple(sessions[holdout_start_idx:])
        h_start = holdout_dates[0]
        h_end = holdout_dates[-1]
    else:
        dev_end_idx = n_sess
        holdout_dates = ()
        h_start = None
        h_end = None

    folds: list[ChronologicalFold] = []
    eval_start_idx = min_train_sessions + gap
    fold_i = 0
    while eval_start_idx + eval_window_sessions <= dev_end_idx:
        train_end_idx = eval_start_idx - gap - 1
        train_start_idx = 0 if anchored_expanding else max(0, train_end_idx - min_train_sessions + 1)
        eval_end_idx = eval_start_idx + eval_window_sessions - 1

        fold = ChronologicalFold(
            fold_index=fold_i,
            track=track,
            train_start=sessions[train_start_idx],
            train_end=sessions[train_end_idx],
            eval_start=sessions[eval_start_idx],
            eval_end=sessions[eval_end_idx],
            purge_sessions=eff_purge,
            embargo_sessions=eff_emb if track == "TRACK_B_SELECTED" else 0,
            holdout_start=h_start,
            holdout_end=h_end,
        )
        assert_fold_causality(fold, ordered_sessions=sessions, horizon_sessions=horizon_sessions)
        folds.append(fold)
        fold_i += 1
        eval_start_idx += step_sessions

    if not folds:
        raise ValueError(
            f"Zero chronological folds fit within {n_sess} sessions (gap={gap}, eval={eval_window_sessions})"
        )

    return ChronologicalSplitPlan(
        track=track,
        horizon_sessions=horizon_sessions,
        purge_sessions=eff_purge,
        embargo_sessions=eff_emb if track == "TRACK_B_SELECTED" else 0,
        folds=tuple(folds),
        holdout_dates=holdout_dates,
    )


def assert_fold_causality(
    fold: ChronologicalFold,
    *,
    ordered_sessions: Sequence[date],
    horizon_sessions: int,
) -> None:
    """Assert zero temporal overlap and `>= horizon + 1` forward-window separation."""
    idx_map = {d: i for i, d in enumerate(ordered_sessions)}
    i_tr_start = idx_map[fold.train_start]
    i_tr_end = idx_map[fold.train_end]
    i_ev_start = idx_map[fold.eval_start]
    i_ev_end = idx_map[fold.eval_end]

    if not (i_tr_start <= i_tr_end < i_ev_start <= i_ev_end):
        raise ValueError(f"Non-chronological fold ordering in {fold}")
    sep = i_ev_start - i_tr_end - 1
    if sep < horizon_sessions + 1:
        raise ValueError(
            f"Fold {fold.fold_index} separation ({sep}) < horizon + 1 ({horizon_sessions + 1})"
        )
    if fold.holdout_start is not None:
        i_ho_start = idx_map[fold.holdout_start]
        if i_ev_end >= i_ho_start or (i_ho_start - i_ev_end - 1) < horizon_sessions + 1:
            raise ValueError(
                f"Holdout overlap or insufficient purge before sealed holdout in fold {fold.fold_index}"
            )


@dataclass(frozen=True)
class HoldoutEvaluationReceipt:
    program_id: str
    holdout_start: date
    holdout_end: date
    dataset_digest: str
    selection_digest: str
    is_audit_replay: bool


@dataclass
class HoldoutLockRegistry:
    """One-shot sealed holdout guard blocking repeated peeking/re-optimization on Track B."""

    _sealed_records: list[tuple[str, date, date, str, str]] = field(default_factory=list)

    @staticmethod
    def compute_selection_digest(payload: dict[str, Any]) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def request_holdout_unlock(
        self,
        *,
        program_id: str,
        holdout_start: date,
        holdout_end: date,
        dataset_digest: str,
        selection_payload: dict[str, Any],
        allow_identical_audit_replay: bool = False,
    ) -> HoldoutEvaluationReceipt:
        if holdout_start > holdout_end:
            raise ValueError(f"holdout_start ({holdout_start}) > holdout_end ({holdout_end})")
        sel_digest = self.compute_selection_digest(selection_payload)
        for ex_prog, ex_start, ex_end, ex_ds, ex_sel in self._sealed_records:
            overlaps_dates = holdout_start <= ex_end and ex_start <= holdout_end
            if ex_ds == dataset_digest and overlaps_dates:
                if (
                    allow_identical_audit_replay
                    and ex_prog == program_id
                    and ex_start == holdout_start
                    and ex_end == holdout_end
                    and ex_sel == sel_digest
                ):
                    return HoldoutEvaluationReceipt(
                        program_id=program_id,
                        holdout_start=holdout_start,
                        holdout_end=holdout_end,
                        dataset_digest=dataset_digest,
                        selection_digest=sel_digest,
                        is_audit_replay=True,
                    )
                raise HoldoutSealedViolationError(
                    f"Sealed holdout [{holdout_start}..{holdout_end}] overlaps already-unsealed "
                    f"program={ex_prog!r} [{ex_start}..{ex_end}]; repeated holdout selection or peeking is prohibited."
                )
        self._sealed_records.append((program_id, holdout_start, holdout_end, dataset_digest, sel_digest))
        return HoldoutEvaluationReceipt(
            program_id=program_id,
            holdout_start=holdout_start,
            holdout_end=holdout_end,
            dataset_digest=dataset_digest,
            selection_digest=sel_digest,
            is_audit_replay=False,
        )

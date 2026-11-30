"""stage13_backtest_persistence

Revision ID: 33c8a72e4933
Revises: 58e28da1e0db
Create Date: 2026-11-30 19:06:25.898902
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "33c8a72e4933"
down_revision: str | None = "58e28da1e0db"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    backtest_status_enum = postgresql.ENUM(
        "PENDING",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
        name="backtest_status_enum",
    )
    backtest_status_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "backtest_equity_points",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("backtest_id", sa.UUID(), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("portfolio_value", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("cash_balance", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("settled_cash", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("unsettled_cash", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("dividend_receivable", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("invested_value", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("benchmark_value", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("drawdown", sa.Float(), nullable=False),
        sa.Column("daily_return", sa.Float(), nullable=True),
        sa.Column("gross_exposure_pct", sa.Float(), nullable=False),
        sa.Column("turnover_inr", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column("charges_inr", sa.Numeric(precision=16, scale=6), nullable=False),
        sa.Column("slippage_inr", sa.Numeric(precision=16, scale=6), nullable=False),
        sa.Column("dividends_inr", sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column(
            "positions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "benchmark_value IS NULL OR benchmark_value > 0",
            name="ck_backtest_equity_points_benchmark_pos",
        ),
        sa.CheckConstraint(
            "portfolio_value >= 0 AND cash_balance >= 0 AND settled_cash >= 0 "
            "AND unsettled_cash >= 0 AND dividend_receivable >= 0 AND invested_value >= 0",
            name="ck_backtest_equity_points_balances_nonneg",
        ),
        sa.CheckConstraint(
            "turnover_inr >= 0 AND charges_inr >= 0 AND slippage_inr >= 0 AND dividends_inr >= 0",
            name="ck_backtest_equity_points_flows_nonneg",
        ),
        sa.ForeignKeyConstraint(["backtest_id"], ["backtest_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "backtest_id", "trading_date", name="uq_backtest_equity_points_run_date"
        ),
    )
    op.create_index(
        "ix_backtest_equity_points_run_date",
        "backtest_equity_points",
        ["backtest_id", "trading_date"],
        unique=False,
    )

    op.add_column("backtest_runs", sa.Column("user_id", sa.UUID(), nullable=False))
    op.add_column(
        "backtest_runs",
        sa.Column(
            "strategy_params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "universe_spec",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs", sa.Column("benchmark_name", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "status",
            postgresql.ENUM(
                "PENDING",
                "RUNNING",
                "COMPLETED",
                "FAILED",
                "CANCELLED",
                name="backtest_status_enum",
                create_type=False,
            ),
            server_default="PENDING",
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs", sa.Column("methodology_version", sa.String(length=64), nullable=False)
    )
    op.add_column(
        "backtest_runs",
        sa.Column("ca_methodology_version", sa.String(length=64), nullable=False),
    )
    op.add_column(
        "backtest_runs", sa.Column("cost_model_version", sa.String(length=64), nullable=False)
    )
    op.add_column(
        "backtest_runs",
        sa.Column("slippage_model_version", sa.String(length=64), nullable=False),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "cost_config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "slippage_config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("settlement_lag_days", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("enforce_risk_gates", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("unconstrained_research", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("risk_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "execution_assumptions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "provenance_tier",
            sa.String(length=24),
            server_default="local_unverified",
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("is_official_feed", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("is_synthetic", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "dataset_provenance",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "data_batch_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs", sa.Column("reproducibility_hash", sa.String(length=64), nullable=False)
    )
    op.add_column(
        "backtest_runs", sa.Column("idempotency_key", sa.String(length=128), nullable=True)
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "validation_report",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs", sa.Column("error_message", sa.String(length=1024), nullable=True)
    )
    op.add_column(
        "backtest_runs",
        sa.Column("failure_details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "order_events",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "corporate_action_logs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "dividend_events",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("backtest_runs", sa.Column("total_return", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("volatility", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("current_drawdown", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("calmar_ratio", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("var_95", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("var_99", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("cvar_95", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("beta_vs_nifty", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("benchmark_cagr", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("active_cagr_spread", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("open_positions_count", sa.Integer(), nullable=True))
    op.add_column("backtest_runs", sa.Column("turnover", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("cumulative_turnover", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("exposure_pct", sa.Float(), nullable=True))
    op.add_column("backtest_runs", sa.Column("avg_cash_pct", sa.Float(), nullable=True))
    op.add_column(
        "backtest_runs", sa.Column("total_charges", sa.Numeric(precision=16, scale=6), nullable=True)
    )
    op.add_column(
        "backtest_runs",
        sa.Column("total_slippage", sa.Numeric(precision=16, scale=6), nullable=True),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("total_dividends", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "backtest_runs",
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "backtest_runs", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "backtest_runs", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "backtest_runs",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_backtest_runs_user_id",
        "backtest_runs",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_backtest_runs_repro_hash", "backtest_runs", ["reproducibility_hash"], unique=False)
    op.create_index("ix_backtest_runs_user_created", "backtest_runs", ["user_id", "created_at"], unique=False)
    op.create_index("ix_backtest_runs_user_status", "backtest_runs", ["user_id", "status"], unique=False)
    op.create_index(
        "uq_backtest_runs_user_idempotency_key",
        "backtest_runs",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_check_constraint("ck_backtest_runs_date_order", "backtest_runs", "start_date < end_date")
    op.create_check_constraint("ck_backtest_runs_initial_capital_pos", "backtest_runs", "initial_capital > 0")
    op.create_check_constraint(
        "ck_backtest_runs_final_value_nonneg",
        "backtest_runs",
        "final_value IS NULL OR final_value >= 0",
    )
    op.create_check_constraint(
        "ck_backtest_runs_settlement_nonneg", "backtest_runs", "settlement_lag_days >= 0"
    )
    op.create_check_constraint(
        "ck_backtest_runs_provenance_tier",
        "backtest_runs",
        "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
    )
    op.create_check_constraint(
        "ck_backtest_runs_no_synthetic_official",
        "backtest_runs",
        "NOT (is_synthetic AND is_official_feed)",
    )
    op.create_check_constraint(
        "ck_backtest_runs_tier_flags_consistent",
        "backtest_runs",
        "(is_synthetic = (provenance_tier = 'synthetic')) AND (is_official_feed = (provenance_tier = 'official_feed'))",
    )
    op.create_check_constraint(
        "ck_backtest_runs_failed_no_final_value",
        "backtest_runs",
        "status <> 'FAILED' OR final_value IS NULL",
    )

    op.add_column("backtest_trades", sa.Column("lot_sequence", sa.Integer(), nullable=False))
    op.add_column("backtest_trades", sa.Column("symbol", sa.String(length=32), nullable=False))
    op.add_column("backtest_trades", sa.Column("signal_date", sa.Date(), nullable=False))
    op.add_column(
        "backtest_trades",
        sa.Column("raw_entry_price", sa.Numeric(precision=16, scale=4), nullable=False),
    )
    op.add_column("backtest_trades", sa.Column("entry_quantity", sa.Integer(), nullable=False))
    op.add_column(
        "backtest_trades",
        sa.Column("split_factor", sa.Numeric(precision=16, scale=8), server_default="1", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("remaining_cost_basis", sa.Numeric(precision=20, scale=2), nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("slippage", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("brokerage", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("stt", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("exchange_charges", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("sebi_fee", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("gst", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("stamp_duty", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column(
        "backtest_trades",
        sa.Column("other_charges", sa.Numeric(precision=16, scale=6), server_default="0", nullable=False),
    )
    op.add_column("backtest_trades", sa.Column("holding_days", sa.Integer(), nullable=True))
    op.add_column("backtest_trades", sa.Column("exit_reason", sa.String(length=32), nullable=False))
    op.add_column("backtest_trades", sa.Column("signal_score", sa.Float(), nullable=True))
    op.alter_column(
        "backtest_trades",
        "charges",
        existing_type=sa.NUMERIC(precision=12, scale=4),
        type_=sa.Numeric(precision=16, scale=6),
        existing_nullable=True,
        nullable=False,
    )
    op.create_index(
        "ix_backtest_trades_instrument_entry",
        "backtest_trades",
        ["instrument_id", "entry_date"],
        unique=False,
    )
    op.create_unique_constraint("uq_backtest_trades_run_seq", "backtest_trades", ["backtest_id", "lot_sequence"])
    op.create_check_constraint("ck_backtest_trades_side", "backtest_trades", "side IN ('BUY', 'SELL')")
    op.create_check_constraint(
        "ck_backtest_trades_signal_before_entry", "backtest_trades", "signal_date <= entry_date"
    )
    op.create_check_constraint(
        "ck_backtest_trades_exit_after_entry",
        "backtest_trades",
        "exit_date IS NULL OR exit_date >= entry_date",
    )
    op.create_check_constraint(
        "ck_backtest_trades_entry_px_pos",
        "backtest_trades",
        "entry_price > 0 AND raw_entry_price > 0",
    )
    op.create_check_constraint(
        "ck_backtest_trades_exit_px_pos",
        "backtest_trades",
        "exit_price IS NULL OR exit_price > 0",
    )
    op.create_check_constraint(
        "ck_backtest_trades_qty_pos",
        "backtest_trades",
        "quantity > 0 AND entry_quantity > 0",
    )
    op.create_check_constraint(
        "ck_backtest_trades_split_factor_pos", "backtest_trades", "split_factor > 0"
    )
    op.create_check_constraint(
        "ck_backtest_trades_exit_reason",
        "backtest_trades",
        "exit_reason IN ('SIGNAL', 'STOP_LOSS', 'REBALANCE', 'FORCED_DELISTING', 'OPEN_AT_END')",
    )
    op.create_check_constraint(
        "ck_backtest_trades_open_vs_closed_nulls",
        "backtest_trades",
        "(exit_reason = 'OPEN_AT_END' AND exit_date IS NULL AND exit_price IS NULL "
        "AND pnl IS NULL AND holding_days IS NULL) OR "
        "(exit_reason <> 'OPEN_AT_END' AND exit_date IS NOT NULL AND exit_price IS NOT NULL "
        "AND pnl IS NOT NULL AND holding_days IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_backtest_trades_open_vs_closed_nulls", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_exit_reason", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_split_factor_pos", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_qty_pos", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_exit_px_pos", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_entry_px_pos", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_exit_after_entry", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_signal_before_entry", "backtest_trades", type_="check")
    op.drop_constraint("ck_backtest_trades_side", "backtest_trades", type_="check")
    op.drop_constraint("uq_backtest_trades_run_seq", "backtest_trades", type_="unique")
    op.drop_index("ix_backtest_trades_instrument_entry", table_name="backtest_trades")
    op.alter_column(
        "backtest_trades",
        "charges",
        existing_type=sa.Numeric(precision=16, scale=6),
        type_=sa.NUMERIC(precision=12, scale=4),
        existing_nullable=False,
        nullable=True,
        postgresql_using="charges::numeric(12,4)",
    )
    op.drop_column("backtest_trades", "signal_score")
    op.drop_column("backtest_trades", "exit_reason")
    op.drop_column("backtest_trades", "holding_days")
    op.drop_column("backtest_trades", "other_charges")
    op.drop_column("backtest_trades", "stamp_duty")
    op.drop_column("backtest_trades", "gst")
    op.drop_column("backtest_trades", "sebi_fee")
    op.drop_column("backtest_trades", "exchange_charges")
    op.drop_column("backtest_trades", "stt")
    op.drop_column("backtest_trades", "brokerage")
    op.drop_column("backtest_trades", "slippage")
    op.drop_column("backtest_trades", "remaining_cost_basis")
    op.drop_column("backtest_trades", "split_factor")
    op.drop_column("backtest_trades", "entry_quantity")
    op.drop_column("backtest_trades", "raw_entry_price")
    op.drop_column("backtest_trades", "signal_date")
    op.drop_column("backtest_trades", "symbol")
    op.drop_column("backtest_trades", "lot_sequence")

    op.drop_constraint("ck_backtest_runs_failed_no_final_value", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_tier_flags_consistent", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_no_synthetic_official", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_provenance_tier", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_settlement_nonneg", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_final_value_nonneg", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_initial_capital_pos", "backtest_runs", type_="check")
    op.drop_constraint("ck_backtest_runs_date_order", "backtest_runs", type_="check")
    op.drop_index(
        "uq_backtest_runs_user_idempotency_key",
        table_name="backtest_runs",
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.drop_index("ix_backtest_runs_user_status", table_name="backtest_runs")
    op.drop_index("ix_backtest_runs_user_created", table_name="backtest_runs")
    op.drop_index("ix_backtest_runs_repro_hash", table_name="backtest_runs")
    op.drop_constraint("fk_backtest_runs_user_id", "backtest_runs", type_="foreignkey")
    op.drop_column("backtest_runs", "updated_at")
    op.drop_column("backtest_runs", "completed_at")
    op.drop_column("backtest_runs", "started_at")
    op.drop_column("backtest_runs", "metrics")
    op.drop_column("backtest_runs", "total_dividends")
    op.drop_column("backtest_runs", "total_slippage")
    op.drop_column("backtest_runs", "total_charges")
    op.drop_column("backtest_runs", "avg_cash_pct")
    op.drop_column("backtest_runs", "exposure_pct")
    op.drop_column("backtest_runs", "cumulative_turnover")
    op.drop_column("backtest_runs", "turnover")
    op.drop_column("backtest_runs", "open_positions_count")
    op.drop_column("backtest_runs", "active_cagr_spread")
    op.drop_column("backtest_runs", "benchmark_cagr")
    op.drop_column("backtest_runs", "beta_vs_nifty")
    op.drop_column("backtest_runs", "cvar_95")
    op.drop_column("backtest_runs", "var_99")
    op.drop_column("backtest_runs", "var_95")
    op.drop_column("backtest_runs", "calmar_ratio")
    op.drop_column("backtest_runs", "current_drawdown")
    op.drop_column("backtest_runs", "volatility")
    op.drop_column("backtest_runs", "total_return")
    op.drop_column("backtest_runs", "dividend_events")
    op.drop_column("backtest_runs", "corporate_action_logs")
    op.drop_column("backtest_runs", "order_events")
    op.drop_column("backtest_runs", "failure_details")
    op.drop_column("backtest_runs", "error_message")
    op.drop_column("backtest_runs", "warnings")
    op.drop_column("backtest_runs", "validation_report")
    op.drop_column("backtest_runs", "idempotency_key")
    op.drop_column("backtest_runs", "reproducibility_hash")
    op.drop_column("backtest_runs", "data_batch_ids")
    op.drop_column("backtest_runs", "dataset_provenance")
    op.drop_column("backtest_runs", "is_synthetic")
    op.drop_column("backtest_runs", "is_official_feed")
    op.drop_column("backtest_runs", "provenance_tier")
    op.drop_column("backtest_runs", "execution_assumptions")
    op.drop_column("backtest_runs", "risk_config")
    op.drop_column("backtest_runs", "unconstrained_research")
    op.drop_column("backtest_runs", "enforce_risk_gates")
    op.drop_column("backtest_runs", "settlement_lag_days")
    op.drop_column("backtest_runs", "slippage_config")
    op.drop_column("backtest_runs", "cost_config")
    op.drop_column("backtest_runs", "slippage_model_version")
    op.drop_column("backtest_runs", "cost_model_version")
    op.drop_column("backtest_runs", "ca_methodology_version")
    op.drop_column("backtest_runs", "methodology_version")
    op.drop_column("backtest_runs", "status")
    op.drop_column("backtest_runs", "benchmark_name")
    op.drop_column("backtest_runs", "universe_spec")
    op.drop_column("backtest_runs", "strategy_params")
    op.drop_column("backtest_runs", "user_id")

    op.drop_index("ix_backtest_equity_points_run_date", table_name="backtest_equity_points")
    op.drop_table("backtest_equity_points")

    postgresql.ENUM(name="backtest_status_enum").drop(op.get_bind(), checkfirst=True)

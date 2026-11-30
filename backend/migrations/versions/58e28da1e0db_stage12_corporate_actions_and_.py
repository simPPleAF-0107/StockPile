"""stage12_corporate_actions_and_fundamentals

Revision ID: 58e28da1e0db
Revises: 4adebb6a26ed
Create Date: 2026-11-28 19:40:17.631292
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "58e28da1e0db"
down_revision: str | None = "4adebb6a26ed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    corporate_action_type_enum = postgresql.ENUM(
        "SPLIT",
        "BONUS",
        "DIVIDEND",
        "RIGHTS",
        "MERGER",
        "SYMBOL_CHANGE",
        name="corporate_action_type_enum",
    )
    corporate_action_type_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "corporate_actions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "action_type",
            postgresql.ENUM(
                "SPLIT",
                "BONUS",
                "DIVIDEND",
                "RIGHTS",
                "MERGER",
                "SYMBOL_CHANGE",
                name="corporate_action_type_enum",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("ex_date", sa.Date(), nullable=False),
        sa.Column("record_date", sa.Date(), nullable=True),
        sa.Column("ratio_numerator", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column("ratio_denominator", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column("cash_amount", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("notes", sa.String(length=256), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column(
            "provenance_tier", sa.String(length=24), server_default="local_unverified", nullable=False
        ),
        sa.Column("is_official_feed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "(action_type <> 'DIVIDEND') OR (cash_amount IS NOT NULL AND cash_amount > 0 AND ratio_numerator IS NULL AND ratio_denominator IS NULL)",
            name="ck_corporate_actions_dividend_shape",
        ),
        sa.CheckConstraint(
            "(action_type <> 'RIGHTS') OR (ratio_numerator IS NOT NULL AND ratio_denominator IS NOT NULL)",
            name="ck_corporate_actions_rights_shape",
        ),
        sa.CheckConstraint(
            "(action_type <> 'SYMBOL_CHANGE') OR (ratio_numerator IS NULL AND ratio_denominator IS NULL AND cash_amount IS NULL AND notes IS NOT NULL)",
            name="ck_corporate_actions_symbol_change_shape",
        ),
        sa.CheckConstraint(
            "(action_type NOT IN ('SPLIT', 'BONUS')) OR (ratio_numerator IS NOT NULL AND ratio_denominator IS NOT NULL AND cash_amount IS NULL)",
            name="ck_corporate_actions_split_bonus_shape",
        ),
        sa.CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_corporate_actions_tier_flags_consistent",
        ),
        sa.CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_corporate_actions_provenance_tier",
        ),
        sa.CheckConstraint(
            "(ratio_numerator IS NULL) = (ratio_denominator IS NULL)",
            name="ck_corporate_actions_ratio_pair",
        ),
        sa.CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_corporate_actions_no_synthetic_official",
        ),
        sa.CheckConstraint(
            "cash_amount IS NULL OR cash_amount >= 0",
            name="ck_corporate_actions_cash_nonneg",
        ),
        sa.CheckConstraint(
            "ratio_denominator IS NULL OR ratio_denominator > 0",
            name="ck_corporate_actions_ratio_den_pos",
        ),
        sa.CheckConstraint(
            "ratio_numerator IS NULL OR ratio_numerator > 0",
            name="ck_corporate_actions_ratio_num_pos",
        ),
        sa.CheckConstraint(
            "record_date IS NULL OR record_date >= ex_date",
            name="ck_corporate_actions_record_after_ex",
        ),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "instrument_id", "action_type", "ex_date", name="uq_corporate_actions_identity"
        ),
    )
    op.create_index(
        "ix_corporate_actions_ex_date", "corporate_actions", ["ex_date"], unique=False
    )
    op.create_index(
        "ix_corporate_actions_instrument_ex_date",
        "corporate_actions",
        ["instrument_id", "ex_date"],
        unique=False,
    )

    op.create_table(
        "market_cap_history",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("shares_outstanding", sa.BigInteger(), nullable=False),
        sa.Column("market_cap_inr", sa.Numeric(precision=22, scale=2), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column(
            "provenance_tier", sa.String(length=24), server_default="local_unverified", nullable=False
        ),
        sa.Column("is_official_feed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "(is_synthetic = (provenance_tier = 'synthetic')) AND (is_official_feed = (provenance_tier = 'official_feed'))",
            name="ck_market_cap_history_tier_flags_consistent",
        ),
        sa.CheckConstraint(
            "provenance_tier IN ('synthetic', 'local_unverified', 'official_feed')",
            name="ck_market_cap_history_provenance_tier",
        ),
        sa.CheckConstraint(
            "NOT (is_synthetic AND is_official_feed)",
            name="ck_market_cap_history_no_synthetic_official",
        ),
        sa.CheckConstraint("market_cap_inr > 0", name="ck_market_cap_history_mcap_pos"),
        sa.CheckConstraint("shares_outstanding > 0", name="ck_market_cap_history_shares_pos"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "instrument_id", "trading_date", name="uq_market_cap_history_instrument_date"
        ),
    )
    op.create_index(
        "ix_market_cap_history_date", "market_cap_history", ["trading_date"], unique=False
    )

    op.add_column(
        "fundamentals",
        sa.Column("filing_revision", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "fundamentals",
        sa.Column("is_consolidated", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "fundamentals",
        sa.Column("is_restated", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "fundamentals",
        sa.Column("is_synthetic", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "fundamentals",
        sa.Column("gross_profit", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("total_assets", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("current_assets", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("current_liabilities", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("long_term_debt", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("total_liabilities", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("retained_earnings", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("operating_cash_flow", sa.Numeric(precision=20, scale=2), nullable=True),
    )
    op.add_column(
        "fundamentals",
        sa.Column("shares_outstanding", sa.Numeric(precision=18, scale=2), nullable=True),
    )
    op.add_column("fundamentals", sa.Column("source", sa.String(length=64), nullable=True))
    op.add_column(
        "fundamentals", sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_index("ix_fundamentals_instrument_period", table_name="fundamentals")
    op.create_index(
        "ix_fundamentals_instrument_period_rev",
        "fundamentals",
        ["instrument_id", "fiscal_year", "fiscal_quarter", "filing_revision", "is_consolidated"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.create_index(
        "ix_fundamentals_instrument_published",
        "fundamentals",
        ["instrument_id", "published_at"],
        unique=False,
    )

    op.create_check_constraint(
        "ck_fundamentals_filing_revision_pos", "fundamentals", "filing_revision >= 1"
    )
    op.create_check_constraint(
        "ck_fundamentals_rev1_not_restated",
        "fundamentals",
        "NOT (filing_revision = 1 AND is_restated)",
    )
    op.create_check_constraint(
        "ck_fundamentals_quarter_range",
        "fundamentals",
        "fiscal_quarter IS NULL OR (fiscal_quarter >= 1 AND fiscal_quarter <= 4)",
    )
    op.create_check_constraint(
        "ck_fundamentals_published_after_period_end",
        "fundamentals",
        "published_at IS NULL OR CAST(published_at AT TIME ZONE 'Asia/Kolkata' AS DATE) >= period_end_date",
    )
    op.create_check_constraint(
        "ck_fundamentals_total_assets_nonneg",
        "fundamentals",
        "total_assets IS NULL OR total_assets >= 0",
    )
    op.create_check_constraint(
        "ck_fundamentals_current_assets_nonneg",
        "fundamentals",
        "current_assets IS NULL OR current_assets >= 0",
    )
    op.create_check_constraint(
        "ck_fundamentals_current_liab_nonneg",
        "fundamentals",
        "current_liabilities IS NULL OR current_liabilities >= 0",
    )
    op.create_check_constraint(
        "ck_fundamentals_lt_debt_nonneg",
        "fundamentals",
        "long_term_debt IS NULL OR long_term_debt >= 0",
    )
    op.create_check_constraint(
        "ck_fundamentals_total_liab_nonneg",
        "fundamentals",
        "total_liabilities IS NULL OR total_liabilities >= 0",
    )
    op.create_check_constraint(
        "ck_fundamentals_shares_pos",
        "fundamentals",
        "shares_outstanding IS NULL OR shares_outstanding > 0",
    )
    op.create_check_constraint(
        "ck_fundamentals_promoter_hold_range",
        "fundamentals",
        "promoter_holding_pct IS NULL OR (promoter_holding_pct >= 0 AND promoter_holding_pct <= 100)",
    )
    op.create_check_constraint(
        "ck_fundamentals_promoter_pledge_range",
        "fundamentals",
        "promoter_pledge_pct IS NULL OR (promoter_pledge_pct >= 0 AND promoter_pledge_pct <= 100)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_fundamentals_promoter_pledge_range", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_promoter_hold_range", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_shares_pos", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_total_liab_nonneg", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_lt_debt_nonneg", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_current_liab_nonneg", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_current_assets_nonneg", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_total_assets_nonneg", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_published_after_period_end", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_quarter_range", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_rev1_not_restated", "fundamentals", type_="check")
    op.drop_constraint("ck_fundamentals_filing_revision_pos", "fundamentals", type_="check")
    op.drop_index("ix_fundamentals_instrument_published", table_name="fundamentals")
    op.drop_index(
        "ix_fundamentals_instrument_period_rev",
        table_name="fundamentals",
        postgresql_nulls_not_distinct=True,
    )
    op.create_index(
        "ix_fundamentals_instrument_period",
        "fundamentals",
        ["instrument_id", "fiscal_year", "fiscal_quarter"],
        unique=True,
    )
    op.drop_column("fundamentals", "retrieved_at")
    op.drop_column("fundamentals", "source")
    op.drop_column("fundamentals", "shares_outstanding")
    op.drop_column("fundamentals", "operating_cash_flow")
    op.drop_column("fundamentals", "retained_earnings")
    op.drop_column("fundamentals", "total_liabilities")
    op.drop_column("fundamentals", "long_term_debt")
    op.drop_column("fundamentals", "current_liabilities")
    op.drop_column("fundamentals", "current_assets")
    op.drop_column("fundamentals", "total_assets")
    op.drop_column("fundamentals", "gross_profit")
    op.drop_column("fundamentals", "is_synthetic")
    op.drop_column("fundamentals", "is_restated")
    op.drop_column("fundamentals", "is_consolidated")
    op.drop_column("fundamentals", "filing_revision")
    op.drop_index("ix_market_cap_history_date", table_name="market_cap_history")
    op.drop_table("market_cap_history")
    op.drop_index("ix_corporate_actions_instrument_ex_date", table_name="corporate_actions")
    op.drop_index("ix_corporate_actions_ex_date", table_name="corporate_actions")
    op.drop_table("corporate_actions")
    postgresql.ENUM(name="corporate_action_type_enum").drop(op.get_bind(), checkfirst=True)

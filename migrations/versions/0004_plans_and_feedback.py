"""Procurement plans and answer feedback"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Large projects publish a separate plan for each agency, so the newest plan alone is not enough:
# this takes the newest mention of each purchase, and what was first planned for it.
PLAN_ITEM = """
    CREATE MATERIALIZED VIEW plan_item AS
    WITH mention AS (
        SELECT e.*, p.published_on, p.pdf_url
        FROM plan_entry e JOIN procurement_plan p USING (document_id)
    ),
    latest AS (
        SELECT DISTINCT ON (project_id, reference_key) * FROM mention
        ORDER BY project_id, reference_key, published_on DESC, document_id DESC
    ),
    history AS (
        SELECT project_id, reference_key,
               min(published_on) AS first_published,
               (array_agg(status ORDER BY published_on, document_id))[1] AS first_status,
               min(published_on) FILTER (WHERE status = 'Canceled') AS canceled_on,
               (array_agg(planned_signing ORDER BY published_on, document_id)
                   FILTER (WHERE planned_signing IS NOT NULL))[1] AS first_planned_signing,
               (array_agg(estimated_usd ORDER BY published_on, document_id)
                   FILTER (WHERE estimated_usd IS NOT NULL))[1] AS first_estimated_usd
        FROM mention GROUP BY project_id, reference_key
    )
    SELECT * FROM latest JOIN history USING (project_id, reference_key)
"""


def upgrade() -> None:
    op.create_table(
        "procurement_plan",
        sa.Column("document_id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("project.project_id"), nullable=False),
        sa.Column("published_on", sa.Date(), nullable=False),
        sa.Column("pdf_url", sa.String()),
        sa.Column("status", sa.String()),
    )
    op.create_index("ix_procurement_plan_project_id", "procurement_plan", ["project_id"])
    op.create_index("ix_procurement_plan_status", "procurement_plan", ["status"])
    op.create_table(
        "plan_entry",
        sa.Column(
            "document_id",
            sa.String(),
            sa.ForeignKey("procurement_plan.document_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("reference_key", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("project.project_id"), nullable=False),
        sa.Column("reference", sa.String(), nullable=False),
        sa.Column("description", sa.String()),
        sa.Column("category", sa.String()),
        sa.Column("review_type", sa.String()),
        sa.Column("method", sa.String()),
        sa.Column("market_approach", sa.String()),
        sa.Column("estimated_usd", sa.Numeric(18, 2)),
        sa.Column("actual_usd", sa.Numeric(18, 2)),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("planned_signing", sa.Date()),
        sa.Column("actual_signing", sa.Date()),
        sa.Column("planned_completion", sa.Date()),
        sa.Column("actual_completion", sa.Date()),
        sa.Column("stages", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_plan_entry_reference", "plan_entry", ["project_id", "reference_key"])
    op.execute(PLAN_ITEM)
    op.create_index("ix_plan_item", "plan_item", ["project_id", "reference_key"], unique=True)
    op.create_table(
        "feedback",
        sa.Column("feedback_id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("question", sa.String(), nullable=False),
        sa.Column("country_code", sa.String(2)),
        sa.Column("project_id", sa.String(), sa.ForeignKey("project.project_id")),
        sa.Column("helpful", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String()),
        sa.Column("comment", sa.String()),
        sa.Column("claims", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(), server_default="pending", nullable=False),
        sa.Column("reviewed_at", postgresql.TIMESTAMP(timezone=True)),
        sa.Column("approved_note", sa.String()),
        sa.Column("embedding", Vector(384)),
    )
    op.create_index("ix_feedback_status", "feedback", ["status"])


def downgrade() -> None:
    op.drop_table("feedback")
    op.execute("DROP MATERIALIZED VIEW plan_item")
    op.drop_table("plan_entry")
    op.drop_table("procurement_plan")

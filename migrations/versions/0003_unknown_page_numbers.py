"""Allow unknown page numbers

Some report texts arrive without page breaks, so all their passages were stored as page 1.
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("passage", "page_start", existing_type=sa.Integer(), nullable=True)
    op.alter_column("passage", "page_end", existing_type=sa.Integer(), nullable=True)
    # The same rule as split_report: one page cannot hold this much text.
    op.execute(
        """
        UPDATE passage SET page_start = NULL, page_end = NULL WHERE document_id IN (
            SELECT document_id FROM passage GROUP BY document_id
            HAVING max(page_end) = 1 AND sum(length(text)) > 9000
        )
        """
    )


def downgrade() -> None:
    op.execute("UPDATE passage SET page_start = 1, page_end = 1 WHERE page_start IS NULL")
    op.alter_column("passage", "page_start", existing_type=sa.Integer(), nullable=False)
    op.alter_column("passage", "page_end", existing_type=sa.Integer(), nullable=False)

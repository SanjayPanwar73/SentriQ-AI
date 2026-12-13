"""Add subscriptions and delivery records for run alert emails.

Revision ID: 0002_run_alert_emails
Revises: 0001_sentriq
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_run_alert_emails"
down_revision = "0001_sentriq"
branch_labels = None
depends_on = None


def upgrade():
    # Development startup can create these new tables before Alembic runs.
    op.create_table("run_alert_subscriptions",
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        if_not_exists=True)
    op.create_table("run_alert_deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("finding_ids", sa.JSON(), nullable=False),
        sa.Column("available_at", sa.DateTime(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.UniqueConstraint("run_id", "user_id"), if_not_exists=True)
    op.create_index("ix_run_alert_deliveries_user_id", "run_alert_deliveries", ["user_id"], if_not_exists=True)
    op.create_index("ix_run_alert_deliveries_pending", "run_alert_deliveries", ["status", "available_at"], if_not_exists=True)


def downgrade():
    op.drop_index("ix_run_alert_deliveries_pending", table_name="run_alert_deliveries")
    op.drop_index("ix_run_alert_deliveries_user_id", table_name="run_alert_deliveries")
    op.drop_table("run_alert_deliveries")
    op.drop_table("run_alert_subscriptions")

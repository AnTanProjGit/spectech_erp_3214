"""Stage 3 performance: composite indexes for shifts, cards, CRM, orders, closing docs, anomalies

Revision ID: 0003_stage3_composite_indexes
Revises: 0002_stage0_stage1_hardening
Create Date: 2026-12-07
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0003_stage3_composite_indexes"
down_revision: Union[str, None] = "0002_stage0_stage1_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_shift_reports_branch_doc_date "
        "ON forms.shift_reports (branch_id, doc_date DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_shift_reports_driver_doc_date "
        "ON forms.shift_reports (driver_id, doc_date DESC) WHERE driver_id IS NOT NULL;"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_shift_reports_equipment_doc_date "
        "ON forms.shift_reports (equipment_id, doc_date DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_shift_reports_branch_status "
        "ON forms.shift_reports (branch_id, status);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_shift_reports_status "
        "ON forms.shift_reports (status);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_card_tx_branch_doc_date "
        "ON driver.driver_card_transactions (branch_id, doc_date DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_card_tx_driver_doc_date "
        "ON driver.driver_card_transactions (driver_id, doc_date DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_crm_deals_branch_stage_archived "
        "ON crm.deals (branch_id, stage, archived_at);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_rental_orders_branch_doc_date "
        "ON erp.rental_orders (branch_id, doc_date DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_closing_docs_branch_kind_date_desc "
        "ON forms.closing_documents (branch_id, kind, doc_date DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_closing_docs_source "
        "ON forms.closing_documents (source_type, source_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_anomaly_alerts_branch_resolved_date "
        "ON audit.anomaly_alerts (branch_id, resolved, doc_date DESC);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS audit.idx_anomaly_alerts_branch_resolved_date;")
    op.execute("DROP INDEX IF EXISTS forms.idx_closing_docs_source;")
    op.execute("DROP INDEX IF EXISTS forms.idx_closing_docs_branch_kind_date_desc;")
    op.execute("DROP INDEX IF EXISTS erp.idx_rental_orders_branch_doc_date;")
    op.execute("DROP INDEX IF EXISTS crm.idx_crm_deals_branch_stage_archived;")
    op.execute("DROP INDEX IF EXISTS driver.idx_card_tx_driver_doc_date;")
    op.execute("DROP INDEX IF EXISTS driver.idx_card_tx_branch_doc_date;")
    op.execute("DROP INDEX IF EXISTS forms.idx_shift_reports_status;")
    op.execute("DROP INDEX IF EXISTS forms.idx_shift_reports_branch_status;")
    op.execute("DROP INDEX IF EXISTS forms.idx_shift_reports_equipment_doc_date;")
    op.execute("DROP INDEX IF EXISTS forms.idx_shift_reports_driver_doc_date;")
    op.execute("DROP INDEX IF EXISTS forms.idx_shift_reports_branch_doc_date;")

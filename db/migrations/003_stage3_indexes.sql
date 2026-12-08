-- Миграция 003 (Этап 3 — производительность БД):
-- Составные индексы для ускорения оперативных выборок по участкам, водителям,
-- технике, датам, статусам, закрывающим документам и алертам ГСМ.
-- Примечание: закрывающие документы хранятся в forms.closing_documents;
-- индексы idx_crm_comm_branch и idx_rental_orders_branch_status уже есть в db/schema.sql.
-- Скрипт полностью идемпотентен и не затрагивает существующие данные.

BEGIN;

-- Сменные рапорты ЭСМ-7 (forms.shift_reports)
CREATE INDEX IF NOT EXISTS idx_shift_reports_branch_doc_date
    ON forms.shift_reports (branch_id, doc_date DESC);

CREATE INDEX IF NOT EXISTS idx_shift_reports_driver_doc_date
    ON forms.shift_reports (driver_id, doc_date DESC)
    WHERE driver_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_shift_reports_equipment_doc_date
    ON forms.shift_reports (equipment_id, doc_date DESC);

CREATE INDEX IF NOT EXISTS idx_shift_reports_branch_status
    ON forms.shift_reports (branch_id, status);

CREATE INDEX IF NOT EXISTS idx_shift_reports_status
    ON forms.shift_reports (status);

-- Транзакции по корпоративным картам водителей (driver.driver_card_transactions)
CREATE INDEX IF NOT EXISTS idx_card_tx_branch_doc_date
    ON driver.driver_card_transactions (branch_id, doc_date DESC);

CREATE INDEX IF NOT EXISTS idx_card_tx_driver_doc_date
    ON driver.driver_card_transactions (driver_id, doc_date DESC);

-- Сделки CRM (crm.deals)
CREATE INDEX IF NOT EXISTS idx_crm_deals_branch_stage_archived
    ON crm.deals (branch_id, stage, archived_at);

-- Заказы-наряды (erp.rental_orders)
CREATE INDEX IF NOT EXISTS idx_rental_orders_branch_status
    ON erp.rental_orders (branch_id, status);

CREATE INDEX IF NOT EXISTS idx_rental_orders_branch_doc_date
    ON erp.rental_orders (branch_id, doc_date DESC);

-- Закрывающие документы: Акт, КС-2, КС-3, Счёт (forms.closing_documents)
CREATE INDEX IF NOT EXISTS idx_closing_docs_branch_kind_date_desc
    ON forms.closing_documents (branch_id, kind, doc_date DESC);

CREATE INDEX IF NOT EXISTS idx_closing_docs_source
    ON forms.closing_documents (source_type, source_id);

-- Алерты и аномалии ГСМ (audit.anomaly_alerts)
CREATE INDEX IF NOT EXISTS idx_anomaly_alerts_branch_resolved_date
    ON audit.anomaly_alerts (branch_id, resolved, doc_date DESC);

-- Сообщения операционного чата (crm.client_communications)
CREATE INDEX IF NOT EXISTS idx_crm_comm_branch
    ON crm.client_communications (branch_id, created_at DESC);

COMMIT;

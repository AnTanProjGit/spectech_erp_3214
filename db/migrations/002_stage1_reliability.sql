-- Миграция 002 (Этап 1 — надёжность API и БД):
-- 1. Привязка карточки водителя driver.drivers.user_id -> meta.users(id) ON DELETE SET NULL
--    для изоляции водителей (P1-10) + безопасная авто-привязка однозначных совпадений по телефону.
-- 2. Гарантированное наличие колонки rag.document_chunks.embedding_fallback DOUBLE PRECISION[]
--    даже при установленном расширении pgvector (P1-12).
-- Скрипт полностью идемпотентен и не затрагивает существующие данные.

BEGIN;

-- 1. Связь driver.drivers.user_id -> meta.users(id)
ALTER TABLE driver.drivers
    ADD COLUMN IF NOT EXISTS user_id BIGINT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'driver.drivers'::regclass
          AND contype = 'u'
          AND conname IN ('drivers_user_id_key', 'uq_drivers_user_id')
    ) THEN
        ALTER TABLE driver.drivers
            ADD CONSTRAINT uq_drivers_user_id UNIQUE (user_id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_drivers_user_id
    ON driver.drivers (user_id)
    WHERE user_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'driver.drivers'::regclass
          AND conname = 'fk_driver_user_id'
    ) THEN
        ALTER TABLE driver.drivers
            ADD CONSTRAINT fk_driver_user_id
            FOREIGN KEY (user_id)
            REFERENCES meta.users(id)
            ON DELETE SET NULL;
    END IF;
END $$;

-- Безопасная одноразовая авто-привязка существующих водителей с уникальным совпадением
-- 10 последних цифр телефона и участка (только пары 1-к-1, без риска конфликта UNIQUE).
WITH normalized_drivers AS (
    SELECT
        d.id AS driver_id,
        d.branch_id,
        right(regexp_replace(COALESCE(d.phone, ''), '\D', '', 'g'), 10) AS phone_tail
    FROM driver.drivers d
    WHERE d.user_id IS NULL
      AND length(regexp_replace(COALESCE(d.phone, ''), '\D', '', 'g')) >= 10
),
normalized_users AS (
    SELECT
        u.id AS user_id,
        u.branch_id,
        right(regexp_replace(COALESCE(u.phone, ''), '\D', '', 'g'), 10) AS phone_tail
    FROM meta.users u
    WHERE u.role::text = 'driver'
      AND length(regexp_replace(COALESCE(u.phone, ''), '\D', '', 'g')) >= 10
      AND NOT EXISTS (
          SELECT 1 FROM driver.drivers linked WHERE linked.user_id = u.id
      )
),
candidate_pairs AS (
    SELECT
        nd.driver_id,
        nu.user_id,
        count(*) OVER (PARTITION BY nd.driver_id) AS driver_matches,
        count(*) OVER (PARTITION BY nu.user_id) AS user_matches
    FROM normalized_drivers nd
    JOIN normalized_users nu
      ON nd.phone_tail = nu.phone_tail
     AND (nu.branch_id IS NULL OR nu.branch_id = nd.branch_id)
)
UPDATE driver.drivers d
SET user_id = cp.user_id
FROM candidate_pairs cp
WHERE d.id = cp.driver_id
  AND d.user_id IS NULL
  AND cp.driver_matches = 1
  AND cp.user_matches = 1;

-- 2. Совместимость ORM DocumentChunk с pgvector: embedding_fallback всегда присутствует
DO $$
BEGIN
    IF to_regclass('rag.document_chunks') IS NOT NULL THEN
        ALTER TABLE rag.document_chunks
            ADD COLUMN IF NOT EXISTS embedding_fallback DOUBLE PRECISION[];
    END IF;
END $$;

COMMIT;

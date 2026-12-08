# Миграции Alembic (SpecialTech AI ERP)

## Authority

Alembic является основной системой миграций для новых изменений. SQL-файлы
`db/migrations/*.sql` сохраняются для совместимости со существующими развёртываниями
и ручной установки. Новую схему создавайте только в виде Alembic-revision и не
добавляйте одновременно эквивалентный SQL-файл без явной миграционной инструкции.

Команды выполняются из каталога `backend/` с активированным виртуальным окружением и настроенным `backend/.env` (`DATABASE_URL`).

## 1. Если база уже развёрнута из `db/schema.sql`

- До применения миграций `001` и `002`:
  ```bash
  alembic stamp 0001_baseline_v2_3_0
  alembic upgrade head
  ```
- Если SQL-файлы `001_add_refresh_sessions.sql` и `002_stage1_reliability.sql` уже выполнены вручную в `psql`:
  ```bash
  alembic stamp 0002_stage0_stage1_hardening
  alembic upgrade head
  ```
- Если дополнительно выполнен `db/migrations/003_stage3_indexes.sql` (или база только что создана из актуального `db/schema.sql`):
  ```bash
  alembic stamp 0003_stage3_composite_indexes
  ```

## 2. Проверка состояния и откат

```bash
alembic current
alembic history --verbose
alembic downgrade -1
```

## 3. Создание новой миграции

```bash
alembic revision --autogenerate -m "describe_change"
```

Перед применением на продакшене всегда проверяйте сгенерированный файл в `alembic/versions/`.

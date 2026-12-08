# План перехода на полноценный backend (Python FastAPI + PostgreSQL 17) и реестр контрактов

> **Статус: ВЫПОЛНЕНО.** Переход завершён: хранение данных в браузере, клиентские сиды и Express-прокси полностью удалены. Фронтенд работает исключительно с **FastAPI (`/api/v1/*`, 23 роутера)** и базой **`buildingmachinedb` (PostgreSQL 17, `db/schema.sql` v2.3.1 — 12 схем, 57 таблиц, `BIGINT IDENTITY`, `DOUBLE PRECISION`)**. Актуальная дорожная карта развития и деплоя ведётся в [`plan.md`](../plan.md).

---

## 1. Итоги выполненного перехода

1. **Фронтенд (`src/App.tsx` + `src/services/apiClient.ts`)**:
   - Авторизация выполняется через `POST /api/v1/auth/login` с хранением JWT только в памяти вкладки, автоматической ротацией refresh-токенов (`meta.refresh_sessions`) и выходом через `POST /api/v1/auth/logout`.
   - Рабочее пространство загружается из `GET /api/v1/workspace/bootstrap`; при ошибке любой фоновой мутации `runBackendSync` откатывает локальные изменения к данным PostgreSQL 17.
   - Работа с Excel (`.xlsx`) полностью переведена на серверный `openpyxl` (`/api/v1/exchange/excel/*`), а загрузка и скачивание файлов — на `/api/v1/files/upload` и защищённый `GET /api/v1/files/{file_id}`.
2. **Бэкенд (`backend/`, 23 роутера `/api/v1/*`) и БД (`buildingmachinedb`)**:
   - Реализованы роутеры `auth`, `workspace`, `branches`, `fleet`, `maintenance`, `subrent`, `analytics`, `crm`, `rentals`, `closing_docs`, `notifications`, `drivers`, `customers`, `timesheets`, `chat`, `legal`, `knowledge`, `integrations_1c`, `admin`, `telemetry`, `ai_analyst`, `exchange_excel`, `driver_bot`.
   - Введена связь `driver.drivers.user_id -> meta.users(id)` для изоляции водителей, rate limiting на `/auth/*`, fail-fast проверка секретов в `production` и цепочка миграций Alembic (`0001_baseline_v2_3_0` → `0002_stage0_stage1_hardening`).
   - В `db/data_migration.sql` добавлен пользователь с ролью `driver`, а `meta.system_admin_config.llm_config.proxyEndpoint` указывает на `/api/v1/ai/query`.

---

## 2. Поэтапный план перехода (без хранения данных во фронтенде)

### Этап 1. Авторизация, сессия и полная гидратация из PostgreSQL 17
1. Добавить экран входа (`LoginModal` / `AuthGate`) в `src/App.tsx`:
   - `POST /api/v1/auth/login` -> сохранение `accessToken` + `refreshToken` только в памяти (`apiClient.ts`) или `HttpOnly` cookie, загрузка профиля `GET /api/v1/auth/me`.
   - Автообновление `POST /api/v1/auth/refresh` при `401`.
2. При старте приложения (в режиме `fastapi` и при целевом отключении `localStorage`) вызывать **`GET /api/v1/workspace/bootstrap`** для гидратации всех контуров (Контур А — с фильтрацией по `branchId`, Контур Б — единые справочники).
3. Удалить чтение/запись всех 19 ключей `localStorage` и статический импорт `seedData.ts` из рабочего контура `App.tsx` (оставить только индикатор загрузки и оптимистичное обновление из ответа сервера).

### Этап 2. Переключение всех мутаций UI и `/api/*` вызовов на FastAPI (`/api/v1/*`)
1. Заменить локальные сеттеры в `App.tsx` на API-вызовы через `src/services/apiClient.ts`:
   - Парк: `POST/PATCH /api/v1/fleet/equipment`, `PUT /api/v1/fleet/equipment/bulk-costs`
   - Смены и водители: `POST /api/v1/timesheets/shifts/submit`, `PATCH /api/v1/timesheets/shifts/{id}/moderate`, `POST /api/v1/timesheets/shifts/{id}/approve`, `PATCH /api/v1/drivers/{id}`, `PUT /api/v1/drivers/{id}/timesheet`, `PUT /api/v1/drivers/replacements/{equipmentId}`, `POST /api/v1/driver-bot/card-expenses`
   - CRM, Заказы и Закрывающие: `POST/PATCH /api/v1/crm/deals*`, `POST/PATCH /api/v1/rentals/orders*`, `POST /api/v1/closing-docs*`, `PATCH /api/v1/closing-docs/invoices/{sourceType}/{sourceId}/status`
   - Чат, Юротдел, База знаний, Участки, Админка, 1С: переключить на `/api/v1/chat/*`, `/api/v1/legal/*`, `/api/v1/knowledge/*`, `/api/v1/branches/*`, `/api/v1/admin/*`, `/api/v1/integrations/1c/*`, `/api/v1/telemetry/*`, `/api/v1/exchange/excel/*`.
2. Переключить 5 бывших Express-вызовов в компонентах:
   - `AiAnalystView.tsx` -> `POST /api/v1/ai/query`
   - `ChatView.tsx` -> `POST /api/v1/chat/agent`
   - `QuickShiftModal.tsx` -> `POST /api/v1/timesheets/ocr-meter`
   - `Integrations1CView.tsx` -> `POST /api/v1/integrations/1c/test-connection`
   - `AdminPanelView.tsx` -> `POST /api/v1/telemetry/test-connection` и `POST /api/v1/admin/llm/test-connection`

### Этап 3. Реализация недостающих контрактов (Раздел 3 ниже)
Реализовать 7 новых групп роутеров в `backend/app/api/v1/` для оставшихся 18 таблиц БД (`maintenance`, `subrent`, `customer` объекты/контакты/сальдо, `fleet` тарифы/категории, закрытие периодов и ведомости, строки актов КС-2 и споры, администрирование пользователей).

### Этап 4. Доработка `db/data_migration.sql`
1. Дозаполнить недостающую технику (`eq-3`, `eq-5`, `eq-6`, `eq-kzn-2`), клиентов (все 7 контрагентов с ИНН/КПП/ОГРН/банковскими реквизитами), `customer.construction_sites`, `fleet.equipment_tariffs`, `maintenance.service_schedules`, стартовые сообщения чата и табель Т-13.
2. Добавить пользователя-водителя (`role = 'driver'`, email `sokolov.driver@specialtech.ru`) и переключить `meta.system_admin_config.llm_config.proxyEndpoint` на `/api/v1/ai/query`.
3. Сохранять `migrations` через `alembic` для безопасных инкрементальных обновлений без `TRUNCATE` на рабочей базе.

### Этап 5. Автономный офлайн-режим (Десктоп PC + Корпоративный сервер)
- **Один процесс без Node.js в продакшене**: `npm run build` собирает `dist/`, после чего FastAPI (`backend/app/main.py`) раздаёт как UI (`dist/index.html`, `/assets/*`), так и API `/api/v1/*` и файлы `/uploads/*` на порту `8000` (скрипты `start_local.sh` / `start_local.bat`).
- **Работа без интернета**:
  - В `index.html` и `src/index.css` удалены внешние CDN шрифтов Google Fonts — все стили и шрифты работают локально.
  - AI-аналитик (`ai_service.py`) и поиск по чату автоматически используют встроенный детерминированный движок (`local_expert_engine` + `local-hybrid-search`) при отсутствии интернета или `GEMINI_API_KEY`; при желании подключается локальный сервер LLM (`Ollama` / `vLLM`) через `llmConfig.provider = "local_vllm"`.
  - Для RAG без интернета используйте PostgreSQL `pgvector` с локальной моделью эмбеддингов или полнотекстовый поиск PostgreSQL (`tsvector` + триграммы `pg_trgm`).

---

## 3. Спецификация недостающих контрактов API (`/api/v1/*`, CamelModel JSON)

### 3.1. ТО, ремонты и запчасти (`maintenance.*`) — Контур А (`branch_id`)
- `GET /api/v1/maintenance/schedules?branch_id=&equipment_id=` -> список регламентов (`id`, `equipmentId`, `intervalHours`, `lastServiceHours`, `nextServiceHours`, `remainingHours`).
- `PUT /api/v1/maintenance/schedules/{equipment_id}` -> обновить регламент ТО (доступ: `admin`, `top_manager`, `fleet_manager`).
- `GET /api/v1/maintenance/logs?branch_id=&equipment_id=&month=` -> журнал ТО/ремонтов (`kind: planned_to | emergency_repair | seasonal`, `performedAt`, `hoursAtService`, `laborCostRub`, `partsCostRub`, `totalCostRub`, `mechanicName`, `note`).
- `POST /api/v1/maintenance/logs` -> создать запись ТО/ремонта + опционально массив `spareParts[]` (`partName`, `partNumber`, `quantity`, `unitPriceRub`, `cardTxId?`). Автоматически пересчитывает `fleet.equipment.repair_cost_month` и `next_maintenance_in_hours`.

### 3.2. Субаренда / привлечённая техника (`subrent.*`) — Контур А (`branch_id`)
- `GET /api/v1/subrent/contractors?branch_id=` & `POST /api/v1/subrent/contractors` — справочник частников/субподрядчиков (`name`, `inn`, `phone`, `contactPerson`).
- `GET /api/v1/subrent/contracts?branch_id=` & `POST /api/v1/subrent/contracts` — договоры субаренды (`contractorId`, `contractNumber`, `accountingSubject`, `rateRub`).
- `GET/POST /api/v1/subrent/equipment` — единицы привлечённой техники (`contractorId`, `equipmentType`, `name`, `plateNumber`, `supplierRateHourly`, `clientRateHourly`).
- `POST /api/v1/subrent/shifts` — фиксация смены привлечённой техники (`subrentEquipmentId`, `dealId?`, `orderId?`, `docDate`, `hoursWorked`, `driverCardExpenseRub?`). Автоматически обновляет `subcontract_cost_month` в расчёте маржинальности.
- `GET /api/v1/subrent/settlements?branch_id=&month=` & `POST /api/v1/subrent/settlements/{id}/pay` — взаиморасчёты с частником (`accruedRub`, `paidRub`, `debtRub`).

### 3.3. Контакты, строительные объекты и сальдо заказчиков (`customer.*`) — Контур А (`branch_id`)
- `GET/POST/DELETE /api/v1/customers/{client_id}/contacts` -> таблица `customer.client_contacts` (`fullName`, `roleTitle`, `phone`, `maxUserId`, `isPrimary`).
- `GET/POST/PATCH /api/v1/customers/{client_id}/sites` -> таблица `customer.construction_sites` (`name`, `address`, `latitude`, `longitude`, `geofenceRadiusMeters` — используется телеметрией ГЛОНАСС для контроля геозон).
- `GET /api/v1/customers/{client_id}/balances?year=` -> таблица `customer.client_balances_monthly` (`year`, `month`, `openingDebtRub`, `accruedRub`, `paidRub`, `closingDebtRub`).

### 3.4. Категории и тарифная сетка техники (`fleet.*`)
- `GET /api/v1/fleet/categories` -> справочник `fleet.equipment_categories` (`code`, `nameRu`, `description`).
- `GET/POST /api/v1/fleet/equipment/{equipment_id}/tariffs` -> `fleet.equipment_tariffs` (`validFrom`, `hourlyRate`, `shiftRate8h`, `overtimeMultiplier`, `minOrderHours`, `mobilizationTrawlCost`, `fuelNormPerHour`).

### 3.5. Закрытие учётного периода и ведомости ЗП (`branch.*`, `driver.*`, `erp.*`)
- `GET /api/v1/analytics/periods?branch_id=&year=` -> `branch.branch_period_ledgers` (`status: open | closed`, `totalRevenueRub`, `directCostsRub`, `fixedOverheadsRub`, `operatingProfitRub`).
- `POST /api/v1/analytics/periods/close` -> фиксация месячного среза по `branch_period_ledgers` + `erp.cost_allocations_monthly` + `customer.client_balances_monthly` (блокирует заднее редактирование рапортов в закрытом месяце; доступ: `admin`, `top_manager`, `accountant`).
- `GET /api/v1/drivers/payroll/monthly?branch_id=&year=&month=` & `POST /api/v1/drivers/payroll/monthly/recalculate` -> `driver.driver_payroll_monthly` (`workedHours`, `pieceworkSalaryRub`, `cardIssuedRub`, `cardReportedRub`, `cardDiffRub`, `payoutStatus`).

### 3.6. Многострочные спецификации КС-2 / Актов и реестр споров (`forms.work_act_items`, `erp.legal_disputes`)
- `GET/PUT /api/v1/closing-docs/{doc_id}/items` -> массив позиций `forms.work_act_items` (`lineNo`, `description`, `unitLabel`, `quantity`, `unitPriceRub`, `vatRate`, `totalRub`), с автопересчётом итога `forms.closing_documents`.
- `GET/POST/PATCH /api/v1/legal/disputes` -> выделенный API для `erp.legal_disputes` (`contractId`, `orderId?`, `disputeType: delay | damage | downtime | debt`, `claimAmountRub`, `penaltyRub`, `status`, `resolutionNote`).

### 3.7. Администрирование пользователей и системных таблиц (`meta.*`)
- `GET/PATCH /api/v1/admin/users` & `POST /api/v1/admin/users/{user_id}/reset-password` -> управление списком сотрудников (`isActive`, `role`, `branchId`, смена пароля администратором без `BOOTSTRAP_SETUP_TOKEN`).
- `GET /api/v1/admin/table-registry` -> отдача каталога 56 таблиц из `meta.table_registry` с контуром и иерархией.

### 3.8. Локальный провайдер эмбеддингов/LLM для офлайна (`admin`, `rag`, `ai`)
- Расширить `ai_service.py` и `legal_rag_service.py`: если `llmConfig.provider == "local_vllm"` (OpenAI-совместимый локальный шлюз `http://127.0.0.1:11434/v1` — Ollama/vLLM без интернета), направлять запросы анализатора и чат-агента туда, а при его отсутствии использовать встроенный `local_expert_engine`.
- Добавить в `backend/app/api/v1/integrations_1c.py` и `telemetry.py` флаг конфига `ALLOW_LOCAL_NETWORK_PROBES=true` (по умолчанию `false` для защиты от SSRF в облаке, но включается на локальном сервере предприятия для опроса `192.168.x.x` / `10.x.x.x` узлов 1С и Wialon Local без выхода в интернет).

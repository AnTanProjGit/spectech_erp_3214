# Запуск SpecialTech AI ERP через Docker Compose

Готовый набор для запуска на **локальном ПК** (Windows / macOS / Linux), **облачном VPS/VDS**, **выделенном** или **офисном/корпоративном сервере**.

## Состав набора

- `docker-compose.yml` — стек из PostgreSQL 17 (`db`), FastAPI (`api`), Nginx + собранного интерфейса Vite SPA (`web`), а также опциональных профилей `tls` (Caddy с автоматическим HTTPS Let's Encrypt) и `backup` (резервное копирование БД).
- `.env.docker.example` — шаблон переменных окружения без секретов.
- `backend/Dockerfile` + `docker/entrypoint.sh` — образ FastAPI (Python 3.11, непривилегированный пользователь `appuser`), который при старте проверяет безопасность конфигурации, ждёт PostgreSQL, при пустой БД автоматически загружает `db/schema.sql` + `db/data_migration.sql` и применяет идемпотентные миграции `alembic upgrade head`.
- `docker/Dockerfile.frontend` + `docker/nginx.conf` — многоэтапная сборка фронтенда (Node 22 → непривилегированный Nginx 1.27 на порту `8080`) с проксированием `/api/` на `api:8000`, защитой от подмены `X-Forwarded-For` и кэшированием `/assets/`.
- `docker/Caddyfile` — конфигурация автоматического HTTPS для публикации по домену.

---

## 1. Быстрый старт (локальная проверка по HTTP)

1. Установите **Docker** и **Docker Compose v2** (`docker compose version`).
2. Скопируйте шаблон переменных окружения:
   ```bash
   cp .env.docker.example .env.docker
   ```
   *(Windows PowerShell: `Copy-Item .env.docker.example .env.docker`)*
3. Сгенерируйте и запишите в `.env.docker` обязательные значения (для `POSTGRES_PASSWORD` используйте только буквы и цифры, без `@ : / ? # %`):
   - `POSTGRES_PASSWORD` — пароль базы данных (`openssl rand -hex 24`)
   - `JWT_SECRET_KEY` — секрет JWT не короче 32 символов (`openssl rand -hex 32`)
   - `BOOTSTRAP_SETUP_TOKEN` — временный токен для первичной установки паролей пользователей *(можно оставить пустым и задать пароли через CLI, см. шаг 2)*
   - `CORS_ORIGINS` — при доступе не с `localhost:8080` добавьте свой адрес в JSON-массив без пробелов, например `["http://192.168.1.50:8080"]` или `["https://erp.example.ru"]`.
4. Соберите и запустите стек:
   ```bash
   docker compose --env-file .env.docker up -d --build
   ```
5. Проверьте статус контейнеров и готовность БД:
   ```bash
   docker compose --env-file .env.docker ps
   curl -fsS http://127.0.0.1:8080/api/v1/health/ready
   ```
6. Откройте интерфейс на самом компьютере: **`http://localhost:8080`**.

По умолчанию HTTP-интерфейс привязан к `127.0.0.1`. Для временной проверки из локальной
сети задайте `APP_BIND_HOST=0.0.0.0` и ограничьте доступ firewall-ом. Не используйте
публичный HTTP для production: настройте домен и HTTPS по следующему разделу.

---

## 2. Первичная установка паролей пользователей

В `db/data_migration.sql` записаны шаблонные хеши. Выберите один из двух способов:

- **Вариант А (через терминал, без токена):**
  ```bash
  # Задать пароль администратору (admin@specialtech.ru):
  docker compose --env-file .env.docker exec api python init_db.py --set-password

  # Или задать начальный пароль сразу всем 7 пользователям:
  docker compose --env-file .env.docker exec api python init_db.py --set-password --all-users
  ```
- **Вариант Б (через экран входа):**
  Задайте временный `BOOTSTRAP_SETUP_TOKEN` в `.env.docker`, откройте в окне входа «Первичная установка пароля», установите пароли, затем **очистите `BOOTSTRAP_SETUP_TOKEN`** в `.env.docker` и перезапустите `api`:
  ```bash
  docker compose --env-file .env.docker up -d api
  ```

После входа администратором назначьте пароли остальным пользователям в панели
**Администрирование → Пользователи и пароли**. Новый пароль нужно передать сотруднику
отдельно по защищённому каналу. После завершения первичной настройки очистите
`BOOTSTRAP_SETUP_TOKEN` в `.env.docker` и перезапустите API.

---

## 3. Автоматический HTTPS на VPS/VDS (профиль `tls`)

1. Направьте DNS `A`-запись вашего домена (например, `erp.example.ru`) на IP сервера и откройте порты `80` и `443` в файрволе.
2. В `.env.docker` укажите:
   ```dotenv
   APP_BIND_HOST=127.0.0.1
   APP_DOMAIN=erp.example.ru
   CORS_ORIGINS=["https://erp.example.ru"]
   ```
3. Запустите стек с профилем `tls`:
   ```bash
   docker compose --env-file .env.docker --profile tls up -d --build
   ```
   Caddy автоматически выпустит и будет продлевать TLS-сертификат Let's Encrypt, проксируя `/api/*` напрямую на `api:8000` и интерфейс на `web:8080`.

---

## 4. Подключение к уже существующей / внешней PostgreSQL 17

Если база уже развёрнута отдельно (на сервере, в облаке или на хосте):
1. Укажите в `.env.docker` параметры внешней БД: `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.
2. Если база уже инициализирована и у пользователя нет прав на БД `postgres`, установите `AUTO_INIT_DB=false` (при необходимости `AUTO_MIGRATE_DB=false`).
3. Запустите только `api` и `web` без контейнера `db`:
   ```bash
   docker compose --env-file .env.docker up -d --build --no-deps api web
   ```

---

## 5. Резервное копирование и восстановление БД

### Подключение pgAdmin4 к Docker-БД

- Host: `127.0.0.1`
- Port: значение `POSTGRES_HOST_PORT` (по умолчанию `5433`)
- Database: значение `POSTGRES_DB`
- Username: значение `POSTGRES_USER`
- Password: значение `POSTGRES_PASSWORD`

Публикация БД по умолчанию привязана к `127.0.0.1`, поэтому порт доступен только на сервере и
через SSH-туннель. Не устанавливайте `POSTGRES_BIND_HOST=0.0.0.0`: это выставит PostgreSQL
на все сетевые интерфейсы хоста. Для подключения pgAdmin с рабочего ПК к серверу:

```powershell
ssh -L 15433:127.0.0.1:5433 <пользователь>@<адрес-сервера>
```

Оставьте SSH-сеанс открытым и укажите в pgAdmin Host `127.0.0.1`, Port `15433` и учётные
данные из `.env.docker`. Если на сервере задан `POSTGRES_HOST_PORT`, отличный от `5433`,
используйте его справа в SSH-команде.

Для локальной разработки на Windows с установленной системной PostgreSQL на `5432`
подключайте pgAdmin к Docker-БД через порт `5433`; системную службу останавливать не нужно.

`db/data_migration.sql` содержит `TRUNCATE` и предназначен только для первичного заполнения
пустой базы. Автоматический `init_db.py` откажется выполнять его, если `meta.users` ещё нет,
но в базе уже присутствуют таблицы. Не запускайте этот SQL вручную на рабочей БД.

- Сервис `backup-scheduler` автоматически создаёт логический дамп, архив загрузок и
  физический base backup PostgreSQL при старте и затем по `BACKUP_INTERVAL_HOURS`.
- Скопированные файлы сохраняются в `./backups/`; старше
  `BACKUP_RETENTION_DAYS` удаляются автоматически.

- **Создать сжатый дамп** в `./backups/`:
  ```bash
  docker compose --env-file .env.docker --profile backup run --rm db-backup
  ```
- **Восстановить из дампа** (предварительно остановите `api`):
  ```bash
  docker compose --env-file .env.docker stop api
  docker compose --env-file .env.docker exec -T db pg_restore \
    -U "${POSTGRES_USER:-specialtech}" -d "${POSTGRES_DB:-buildingmachinedb}" \
    --clean --if-exists --no-owner --no-privileges < backups/<имя_файла>.dump
  docker compose --env-file .env.docker start api
  ```

- Для PITR используйте volume `pg_wal_archive` вместе с последним
  `*_basebackup` и хронологически последующими WAL-файлами. Восстановление
  произвольного момента выполняйте в отдельном PostgreSQL-контуре и проверяйте
  точку восстановления перед подключением приложения.

---

## 6. Локальный OCR (опционально)

Без установленных весов и движка OCR приложение работает штатно — в форме смены и боте предлагается загрузить фото или ввести `START` / `STOP` вручную.

- **Включить оффлайн Tesseract OCR при сборке:** установите `INSTALL_OCR_TESSERACT=true` в `.env.docker` и пересоберите `api`.
- **Проверить статус / скачать веса в постоянный том `erp_ocr_weights`:**
  ```bash
  docker compose --env-file .env.docker exec api python download_ocr_weights.py --status
  ```

---

## 7. Полезные команды эксплуатации

```bash
# Просмотр JSON-логов FastAPI (с X-Request-ID)
docker compose --env-file .env.docker logs -f --tail=100 api

# Проверить текущую ревизию Alembic
docker compose --env-file .env.docker exec api alembic current

# Обновить приложение после git pull (данные БД, файлы и веса OCR сохраняются в volumes)
docker compose --env-file .env.docker up -d --build

# Запустить юнит-тесты pytest внутри контейнера (при INSTALL_DEV=true в .env.docker)
docker compose --env-file .env.docker exec api pytest -m "not integration"

# Остановить контейнеры (БЕЗ удаления томов с данными!)
docker compose --env-file .env.docker down
```

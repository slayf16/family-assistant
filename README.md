# Семейный помощник · локальный сервер

`make dev` запускает Caddy, Rust/Axum и PostgreSQL. С хоста доступен HTTPS на `127.0.0.1:8443`. PostgreSQL и HTTP-порт Axum доступны внутри сети Compose.

## Запуск

Понадобятся Docker Engine с плагином Docker Compose, Make, Python 3 и curl. Для проверок Rust установите rustup и инструменты из [rust-toolchain.toml](backend/rust-toolchain.toml). В Compose зафиксированы Caddy 2.11.6, PostgreSQL 17.9 и Rust 1.94.0 для сборки. Первой сборке нужен доступ к реестрам образов и crates.io.

Локальные проверки в Linux выполнены с Docker Engine 29.10.2, Docker Compose 5.8.1, GNU Make 4.4.1, curl 8.18.0 и Python 3.14.4.

Из корня репозитория выполните:

```sh
test -e .env || cp .env.example .env
make dev
mkdir -p .local
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .local/caddy-root.crt
curl --cacert .local/caddy-root.crt --resolve localhost:8443:127.0.0.1 \
  -i https://localhost:8443/health
```

Демонстрационные реквизиты из `.env.example` предназначены для локальной тестовой базы. Переменные процесса имеют приоритет над `.env`. Если порт 8443 занят, задайте другой свободный `HTTPS_PORT` и замените номер порта в обеих частях команды curl. При запуске отдельного окружения передайте одинаковый `COMPOSE_PROJECT_NAME` всем его командам Make и Compose.

Caddy выпускает сертификат для имени `localhost`. Команда `docker compose cp` извлекает публичный сертификат CA, а `--cacert` задаёт доверие для конкретного запроса. Закрытые ключи хранятся в томе Caddy. Если при первом запуске публичный сертификат ещё создаётся, повторите копирование после готовности Caddy.

## Проверка состояния

[OpenAPI](contracts/openapi.yaml) описывает `GET /health`. При доступной PostgreSQL ответ имеет код `200` и тело `{"status":"ok"}`. При ошибке подключения, запроса или тайм-ауте ответ имеет код `503` и тело `{"status":"unavailable"}`. В обоих случаях сервер возвращает `Content-Type: application/json` и `Cache-Control: no-store`. При недоступном Axum Caddy возвращает ошибку прокси.

Чтобы проверить переход `200 → 503 → 200`, выполните `docker compose stop postgres`, повторите HTTPS-запрос, запустите `docker compose start postgres` и подождите готовности базы. Самостоятельный запуск сетевой части при выключенной БД доступен через `docker compose up -d --no-deps caddy backend`.

Если `make dev` завершился ошибкой, проверьте состояние Docker, имя переменной в сообщении Compose или занятость HTTPS-порта. Для проверки контейнеров используйте `docker compose ps -a`. При ответе `503` проверьте состояние PostgreSQL и одинаковые реквизиты у сервера и инициализированной БД. Настройки PostgreSQL из `.env` применяются при первой инициализации тома. Для другой тестовой базы можно выбрать отдельное имя проекта Compose и свободный порт.

`make dev-down` останавливает и удаляет контейнеры локального проекта. Тома PostgreSQL и Caddy сохраняют данные и локальный CA для следующего запуска.

## Проверки

- `make check-backend` проверяет форматирование, Clippy, сборку, Rust-тесты и согласованность ответов с OpenAPI. Для этой команды достаточно Rust.
- `make check-backend-db` создаёт временный проект Compose и получает свободный loopback-порт от Docker. Проверка сверяет сертификат, ответы и восстановление PostgreSQL на том же процессе Axum. При завершении удаляются контейнеры, сеть, тома и образ сервера временного проекта.
- `make check` выполняет обе серверные проверки. Клиентские типы и проверки Mini App относятся к связанной задаче frontend.

GitHub Actions запускает обе серверные проверки для PR в `develop`. Подробности модуля и критерии приёмки описаны в [инструкциях сервера](backend/AGENTS.md), [плане BE-001](specs/BE-001/plan.html) и [ручных сценариях](specs/BE-001/manual-cases.md).

# Семейный помощник · локальная разработка

`make dev` запускает Mini App на Vite, Caddy, Rust/Axum и PostgreSQL. Открывайте приложение по адресу `https://localhost:8443/`. На Mac опубликован только HTTPS-порт Caddy на `127.0.0.1`. Vite, Axum и PostgreSQL работают внутри сети Compose.

## Запуск на macOS Apple Silicon

Установите и запустите [Docker Desktop для Apple Silicon](https://docs.docker.com/desktop/setup/install/mac-install/). Установите инструменты командной строки Apple через `xcode-select --install`, если они ещё не установлены. Проверьте доступность Docker, Compose, Make, Python 3, curl и OpenSSL. Для клиентских проверок нужны Node.js 22.24.0 LTS и npm 10.9.9. Для проверок Rust установите rustup и инструменты из [rust-toolchain.toml](backend/rust-toolchain.toml). При первом запуске нужен доступ к реестрам образов, npm и crates.io.

Из корня чистой копии проверьте окружение и запустите приложение.

```sh
uname -m
docker version
docker compose version
make --version
python3 --version
curl --version

test -e .env || cp .env.example .env
make dev
docker compose ps
```

Демонстрационные реквизиты в `.env.example` предназначены для локальной тестовой базы. Токены и предварительная установка зависимостей проекта для `make dev` не требуются. Переменные процесса имеют приоритет над `.env`. Если порт 8443 занят, задайте другой свободный `HTTPS_PORT` и подставьте его в адрес браузера и обе части команды curl. Для отдельного стека задайте уникальный `COMPOSE_PROJECT_NAME`. Используйте те же значения во всех командах Make и Compose для этого стека.

## Проверка TLS

Caddy выпускает сертификат для имени `localhost`. Из работающего контейнера текущего проекта скопируйте публичный сертификат CA, запишите его отпечаток и проверьте соединение и имя хоста.

```sh
mkdir -p .local
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .local/caddy-root.crt
openssl x509 -in .local/caddy-root.crt -noout -fingerprint -sha256
curl --disable --noproxy '*' --cacert .local/caddy-root.crt \
  --resolve localhost:8443:127.0.0.1 -i https://localhost:8443/health
```

Если CA ещё создаётся, повторите копирование после готовности Caddy. Закрытые ключи остаются в томе Caddy.

Чтобы открыть приложение в Safari, импортируйте этот публичный CA в связку «Вход» текущего пользователя в приложении «Связка ключей». Найдите добавленный сертификат и сравните его отпечаток с отпечатком скопированного файла. Откройте настройки доверия этого сертификата и установите «Всегда доверять» для SSL. В Safari откройте `https://localhost:8443/` и подтвердите защищённое соединение с `localhost`. После проверки закройте тестовые вкладки и удалите из связки «Вход» только импортированный сертификат, сверив отпечаток. [Импорт сертификатов в macOS](https://support.apple.com/guide/keychain-access/kyca2431/mac). [Настройки доверия macOS](https://support.apple.com/guide/keychain-access/kyca11871/mac).

## Проверка восстановления PostgreSQL

1. Откройте `https://localhost:8443/`. В сетевой панели браузера первый `GET /health` возвращает 200 и `{"status":"ok"}`, на экране виден текст «Сервер и база данных готовы».
2. Выполните `docker compose stop postgres`. В открытой вкладке нажмите «Проверить снова». Тот же адрес возвращает 503 и `{"status":"unavailable"}`, экран сообщает о временной недоступности базы.
3. Выполните `docker compose start postgres` и проверяйте `docker compose ps postgres` до состояния `healthy`. Если база не готова за 60 секунд, проверьте диагностику ниже. Нажмите «Проверить снова» в той же вкладке. Возвращаются 200 и сообщение о готовности, Axum продолжает работать на том же процессе.

[OpenAPI](contracts/openapi.yaml) описывает оба ответа. У каждого есть `Content-Type: application/json` и `Cache-Control: no-store`. При недоступном Axum Caddy возвращает ошибку прокси, а экран сообщает о проблеме соединения.

## Остановка и диагностика

- `make dev-down` удаляет контейнеры локального проекта. Тома PostgreSQL и Caddy сохраняют данные и локальный CA для следующего запуска.
- Если `make dev` завершился ошибкой, проверьте запуск Docker Desktop, имя переменной в сообщении Compose или занятость HTTPS-порта. Состояние контейнеров показывает `docker compose ps -a`.
- При 503 проверьте готовность PostgreSQL и одинаковые реквизиты у сервера и базы. Настройки PostgreSQL из `.env` применяются при первой инициализации тома. Для другой тестовой базы выберите отдельный Compose-проект и свободный порт.

## Генерация типов и проверки

```sh
node --version
npm --version
npm ci --prefix frontend
make generate-client
make check
```

`make generate-client` обновляет [типизацию Mini App](frontend/src/api/generated.ts) из OpenAPI зафиксированной версией `openapi-typescript`.

- `make check-client-types` сравнивает сохранённые типы с временной генерацией. При расхождении выполните `make generate-client` и проверьте разницу.
- `make check-frontend` выполняет проверку актуальности типов, ESLint, типизацию TypeScript, тесты и сборку Vite. Для этой команды достаточно клиентских зависимостей.
- `make check-backend` проверяет форматирование, Clippy, сборку, Rust-тесты и согласованность ответов с OpenAPI. Для этой команды достаточно Rust.
- `make check-backend-db` создаёт временный проект Compose и получает свободный loopback-порт от Docker. Проверка сверяет сертификат, ответы и восстановление PostgreSQL на том же процессе Axum. В конце временные контейнеры, сеть, тома и образ сервера удаляются.
- `make check` сначала выполняет клиентские, затем обе серверные проверки. Команда останавливается на первой ошибке. Проверка **Backend** в GitHub Actions выполняет `make check` для PR в `develop`.

Обязанности модулей описаны в [инструкциях клиента](frontend/AGENTS.md) и [инструкциях сервера](backend/AGENTS.md). Ручной прогон Mini App начните с [проверки восстановления PostgreSQL](#проверка-восстановления-postgresql). Сценарии приёмки сервера доступны для [BE-001](specs/BE-001/manual-cases.md).

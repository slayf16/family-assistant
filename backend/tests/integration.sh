#!/bin/sh
set -eu

docker info --format '{{.ServerVersion}}' >/dev/null
scratch=$(mktemp -d "${TMPDIR:-/tmp}/be001-check.XXXXXXXX")
suffix=$(printf '%s' "${scratch##*.}" | tr '[:upper:]' '[:lower:]')
project="be001-check-$suffix"

# Supply all fixture values explicitly. Docker chooses a free loopback port.
export HTTPS_PORT=0
export POSTGRES_DB=family_assistant_check
export POSTGRES_USER=family_check
export POSTGRES_PASSWORD=integration-fixture-only

compose() {
    docker compose --file compose.yaml --env-file .env.example --project-name "$project" "$@"
}

cleanup() {
    result=$?
    trap - 0
    compose down --volumes --rmi local || result=1
    rm -rf "$scratch" || result=1
    exit "$result"
}

trap cleanup 0
trap 'exit 130' INT
trap 'exit 143' TERM
printf 'HTTPS integration project %s\n' "$project"
compose up --build --wait --wait-timeout 90

address=$(compose port caddy 443)
case "$address" in
    127.0.0.1:*) port=${address##*:} ;;
    *) echo "Caddy did not publish its HTTPS port on IPv4 loopback" >&2; exit 1 ;;
esac
url="https://localhost:$port/health"

request() {
    curl --disable --silent --show-error --noproxy '*' --connect-timeout 3 --max-time 5 \
        --resolve "localhost:$port:127.0.0.1" "$@"
}

backend_identity() {
    docker inspect --format '{{.Id}} {{.State.StartedAt}} {{.RestartCount}}' "$(compose ps -q backend)"
}

attempt=0
until compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$scratch/root.crt" >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 15 ]; then
        echo "Caddy did not produce its local root certificate" >&2
        exit 1
    fi
    sleep 1
done

fetch_health() {
    request --cacert "$scratch/root.crt" --output "$scratch/body" \
        --dump-header "$scratch/headers" --write-out '%{http_code}' "$url" 2>/dev/null
}

wait_for_ready() {
    attempt=0
    until result=$(fetch_health) && [ "$result" = 200 ]; do
        attempt=$((attempt + 1))
        if [ "$attempt" -ge 12 ]; then
            printf 'Expected HTTPS 200, received %s\n' "${result:-connection failure}" >&2
            exit 1
        fi
        sleep 1
    done
    verify_health 200 ok
}

verify_health() {
    expected=$1
    status=$2
    python3 - "$scratch" "$status" <<'PY'
import json
from pathlib import Path
import sys

directory = Path(sys.argv[1])
expected_status = sys.argv[2]
body = json.loads((directory / "body").read_bytes())
headers = (directory / "headers").read_bytes().lower().splitlines()
if (body != {"status": expected_status}
        or b"content-type: application/json" not in headers
        or b"cache-control: no-store" not in headers):
    sys.exit("Unexpected health response body or headers")
PY
    printf 'Verified HTTPS %s (%s)\n' "$expected" "$status"
}

wait_for_ready

for service in backend postgres; do
    bindings=$(docker inspect --format '{{len .HostConfig.PortBindings}}' "$(compose ps -q "$service")")
    if [ "$bindings" != 0 ]; then
        echo "$service published a host port" >&2
        exit 1
    fi
done

status=0
request --output /dev/null "$url" 2>/dev/null || status=$?
if [ "$status" -ne 60 ]; then
    echo "Expected TLS certificate rejection without the fixture CA" >&2
    exit 1
fi

if status=$(request --output /dev/null --write-out '%{http_code}' "http://localhost:$port/health" 2>/dev/null) &&
    [ "$status" = 200 ]; then
    echo "Health endpoint was available over plaintext HTTP" >&2
    exit 1
fi

original_backend=$(backend_identity)
compose stop postgres
if ! result=$(fetch_health) || [ "$result" != 503 ]; then
    printf 'Expected HTTPS 503 on the first request after PostgreSQL stopped, received %s\n' "${result:-connection failure}" >&2
    exit 1
fi
verify_health 503 unavailable
compose start postgres
wait_for_ready
if [ "$original_backend" != "$(backend_identity)" ]; then
    echo "Backend changed during the PostgreSQL outage" >&2
    exit 1
fi
printf 'Verified PostgreSQL recovery on the same backend process\n'

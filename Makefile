.PHONY: dev dev-down generate-client check-client-types check check-frontend check-backend check-backend-db

dev:
	python3 backend/check_dev_config.py
	docker compose up --build --wait

dev-down:
	python3 backend/check_dev_config.py --down

generate-client:
	npm --prefix frontend run generate-client -- --output src/api/generated.ts

check-client-types:
	@temp=$$(mktemp -d) || exit 1; \
	trap 'rm -rf "$$temp"' 0; \
	trap 'exit 1' HUP INT TERM; \
	if ! npm --prefix frontend run generate-client -- --output "$$temp/generated.ts"; then \
		echo "Client type generation failed. Resolve the error and run make generate-client." >&2; \
		exit 1; \
	fi; \
	if ! cmp -s frontend/src/api/generated.ts "$$temp/generated.ts"; then \
		echo "Client types are missing or out of date. Run make generate-client." >&2; \
		exit 1; \
	fi

check:
	$(MAKE) check-frontend
	$(MAKE) check-backend
	$(MAKE) check-backend-db

check-frontend: check-client-types
	npm --prefix frontend run lint
	npm --prefix frontend run typecheck
	npm --prefix frontend test
	npm --prefix frontend run build

check-backend:
	cd backend && cargo fmt --all -- --check
	cd backend && cargo clippy --locked --all-targets -- -D warnings
	cd backend && cargo build --locked
	cd backend && cargo test --locked

check-backend-db:
	sh backend/tests/integration.sh

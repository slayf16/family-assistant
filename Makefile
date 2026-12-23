.PHONY: dev dev-down check check-backend check-backend-db

dev:
	python3 backend/check_dev_config.py
	docker compose up --build --wait

dev-down:
	python3 backend/check_dev_config.py --down

check:
	@echo "Server checks (Rust, OpenAPI, and HTTPS with PostgreSQL)"
	$(MAKE) check-backend
	$(MAKE) check-backend-db

check-backend:
	cd backend && cargo fmt --all -- --check
	cd backend && cargo clippy --locked --all-targets -- -D warnings
	cd backend && cargo build --locked
	cd backend && cargo test --locked

check-backend-db:
	sh backend/tests/integration.sh

PYTHON ?= python
DB_URL ?= postgresql+asyncpg://forge:forge@127.0.0.1:5433/forge

.PHONY: test db-up db-down db-logs migrate

test:
	FORGE_DATABASE_URL="$(DB_URL)" $(PYTHON) -m pytest

db-up:
	docker compose up -d

db-down:
	docker compose down

db-logs:
	docker compose logs -f postgres

migrate:
	FORGE_DATABASE_URL="$(DB_URL)" alembic upgrade head

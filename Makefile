.PHONY: up down logs migrate test psql

up:
	docker compose up -d --build

down:
	docker compose down -v

logs:
	docker compose logs -f --tail=200

migrate:
	docker compose run --rm api alembic upgrade head

codegen:
	python3 contracts/codegen/generate.py

check-determinism:
	python3 backend/scripts/check_determinism.py

test:
	docker compose run --rm api pytest -q

psql:
	docker compose exec mysql mysql -uagent -pagent agent_platform

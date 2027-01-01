.PHONY: api web test-api build-web up down

api:
	uv run uvicorn main:app --app-dir apps/api/src --reload --host 0.0.0.0 --port 8000

web:
	npm --prefix apps/web run dev

test-api:
	uv run pytest apps/api/tests -v

build-web:
	npm --prefix apps/web run build

up:
	docker compose up --build -d

down:
	docker compose down

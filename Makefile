.PHONY: up down logs test lint format seed eval

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f app

test:
	pytest

lint:
	ruff check app scripts tests

format:
	ruff format app scripts tests

seed:
	python -m scripts.seed_db

eval:
	python -m scripts.evaluate

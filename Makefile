# Runns developer commands. Requires Docker, uv and pnpm (corepack).
.DEFAULT_GOAL := help
SHELL := /bin/bash
COMPOSE := docker compose
API := $(COMPOSE) exec api

.PHONY: help setup up down logs migrate seed import-geo import-markets import-places map-tiles map-upload import-prices import-golden wa-simulate test test-api test-web lint lint-api lint-web types backup promote

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

setup: ## Install backend (uv) and web (pnpm) dependencies and the pre-commit hooks
	cd backend && uv sync
	cd web && corepack enable && pnpm install && pnpm exec playwright install chromium
	cd backend && uv run pre-commit install --config ../.pre-commit-config.yaml

up: ## Start the dev stack: postgres+postgis, seaweedfs (S3), api (+worker), web
	$(COMPOSE) up -d --build
	@echo "API  http://localhost:8000/docs    Web  http://localhost:3000/admin/sign-in"

down: ## Stop the dev stack
	$(COMPOSE) down

logs: ## Follow api and web logs
	$(COMPOSE) logs -f api web

migrate: ## Apply database migrations (alembic upgrade head)
	$(API) alembic upgrade head

seed: ## Load settings, fee rules, markets, zones and the owner admin (OWNER_* in backend/.env)
	$(API) python -m app.cli seed

# Imports read a file on this machine, so they run with uv here, against the database in
# backend/.env (or RUNNS_ENV_FILE=.env.production for production). Each one is idempotent.
CLI := cd backend && uv run python -m app.cli

import-geo: ## Upsert zones and market geofences from GeoJSON: make import-geo FILE=path.geojson
	@test -n "$(FILE)" || (echo "usage: make import-geo FILE=path.geojson" && exit 2)
	$(CLI) import-geo "$(abspath $(FILE))"

import-prices: ## Upsert the price index from CSV: make import-prices FILE=prices.csv
	@test -n "$(FILE)" || (echo "usage: make import-prices FILE=prices.csv" && exit 2)
	$(CLI) import-prices "$(abspath $(FILE))"

import-markets: ## Add OpenStreetMap marketplaces in the delivery zones as pending markets (FILE=overpass.json to read offline)
	$(CLI) import-markets $(if $(FILE),--file "$(abspath $(FILE))",)

import-places: ## Add OpenStreetMap roads, areas and landmarks for the customer search (FILE=overpass.json to read offline)
	$(CLI) import-places $(if $(FILE),--file "$(abspath $(FILE))",)

map-tiles: ## Build the self-hosted fallback map (default all Nigeria, map/ng): MAP_PUBLIC_BASE=https://.../ng make map-tiles
	./scripts/map_tiles.sh

map-upload: ## Upload map/$(MAP_NAME) (default ng) to the public R2 map bucket (S3_BUCKET_MAP; never the backups bucket)
	$(CLI) map-upload "$(abspath map/$(or $(MAP_NAME),ng))"

import-golden: ## Append anonymised customer lists to the parser golden set: make import-golden FILE=lists.txt
	@test -n "$(FILE)" || (echo "usage: make import-golden FILE=lists.txt" && exit 2)
	cd backend && uv run python -m app.parsing.golden "$(abspath $(FILE))"

wa-simulate: ## Chat with the local API as a WhatsApp customer: make wa-simulate ARGS="--scenario voice"
	cd backend && uv run python scripts/wa_simulate.py $(ARGS)

test: test-api test-web ## Run backend and web tests

test-api: ## Backend tests against the compose database (start it with `make up`)
	cd backend && uv run pytest

test-web: ## Web copy check and Playwright smoke tests
	cd web && pnpm check:copy && pnpm test:e2e

lint: lint-api lint-web ## ruff + mypy + eslint + tsc

lint-api:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy

lint-web:
	cd web && pnpm lint && pnpm typecheck

types: ## Regenerate backend/openapi.json and the web API types
	cd backend && uv run python scripts/dump_openapi.py
	cd web && pnpm types

backup: ## Stream a database backup to object storage now (same code as the nightly task)
	$(API) python -m app.cli backup

promote: ## Open the release PR dev -> main (base main, compare dev)
	gh pr create --base main --head dev --title "Release: dev -> main" --body "Promote dev to production."

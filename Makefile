# Common developer tasks. Everything runs in Docker: no local Python or Node toolchain needed.
TEST_COMPOSE := docker compose -f docker-compose.test.yml
SUITES := user-tests issue-tests agent-tests analytics-tests funds-tests

.PHONY: up down logs test lint migrate revision boundaries boundaries-status directory web-check

up:            ## build and start the whole stack on http://localhost:3000
	docker compose up -d --build

down:          ## stop the stack (data volumes are kept)
	docker compose down

logs:          ## follow service logs
	docker compose logs -f --tail=100

test: lint     ## lint + every backend test suite (throw-away Postgres)
	$(TEST_COMPOSE) build $(SUITES)
	@set -e; for s in $(SUITES); do echo "== $$s"; $(TEST_COMPOSE) run --rm $$s; done; \
	$(TEST_COMPOSE) down -v

lint:          ## ruff on all backend code
	$(TEST_COMPOSE) build agent-tests
	$(TEST_COMPOSE) run --rm --no-deps -v "$(CURDIR)/services:/src:ro" -w /src agent-tests ruff check --no-cache .

migrate:       ## apply database migrations (runs automatically on `make up`)
	docker compose run --rm user-migrate python -m app.cli migrate
	docker compose run --rm issue-migrate python -m app.cli migrate
	docker compose run --rm funds-migrate python -m app.cli migrate

revision:      ## new migration from model changes: make revision SERVICE=issue MSG="add officer replies"
	docker compose run --rm $(SERVICE)-migrate python -m app.cli revision "$(MSG)"

boundaries:    ## load ward boundaries: make boundaries [DATASETS="gba_wards_2025 sbm_wards"] [STATES=29|all]
	docker compose run --rm issue-migrate python -m app.cli boundaries load $(DATASETS) $(if $(STATES),--states $(STATES))

boundaries-status: ## which boundary dataset versions are loaded
	docker compose run --rm issue-migrate python -m app.cli boundaries status

directory:     ## rebuild offices from wards + apply reference/directory/*.csv (validated; all-or-nothing)
	docker compose run --rm issue-migrate python -m app.cli directory sync

web-check:     ## type-check and build the frontend
	cd frontend && npm ci && npm run build

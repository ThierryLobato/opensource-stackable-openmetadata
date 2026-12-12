.PHONY: env build up down clean health ps logs validate validate-contracts test

env: ## Create .env with generated secrets if it does not exist
	@./scripts/init_env.sh

build: env ## Build the Airflow image
	docker compose build

up: env ## Start the core stack and wait until it is healthy
	docker compose up -d --build --wait
	@echo "Airflow: http://localhost:$$(grep '^AIRFLOW_PORT=' .env | cut -d= -f2)  (credentials in .env)"
	@echo "Trino:   http://localhost:$$(grep '^TRINO_PORT=' .env | cut -d= -f2)"

down: ## Stop the stack, keep data
	docker compose down

clean: ## Stop the stack and delete all data
	docker compose down -v

health: ## Check every service and all three dbt targets
	@./scripts/health.sh

ps: ## Show service status
	docker compose ps

logs: ## Follow logs
	docker compose logs -f --tail=100

validate: ## Check every product definition
	cd vending && uv run vend validate --root .. --no-lint

validate-contracts: ## As validate, and also lint every contract with datacontract-cli
	cd vending && uv run --with datacontract-cli==1.2.12 vend validate --root ..

test: ## Run the unit tests of the vend CLI
	cd vending && uv run pytest -q

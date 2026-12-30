# Lenh tat cho phat trien local. Chay `make help` de xem danh sach.
PY ?= python3.12
VENV ?= .venv
PYTEST = $(VENV)/bin/pytest
TEST_DB_URL ?= postgresql://aiops:aiops_dev_only@localhost:5432/aiops_test

.PHONY: check help up down logs venv test test-db opa-test sandbox-image sandbox-proxy sandbox-selftest

help: ## Hien thi danh sach lenh
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-17s %s\n", $$1, $$2}'

up: ## Build va chay toan bo he thong (web :3000, API :8000, Keycloak :8080)
	@test -f .env || cp .env.example .env
	docker compose up --build

down: ## Dung he thong (giu du lieu). Them -v de xoa ca volume: docker compose down -v
	docker compose down

logs: ## Xem log cua api va keycloak
	docker compose logs -f api keycloak

venv: ## Tao moi truong Python de chay test (.venv)
	@if [ ! -x "$(VENV)/bin/python" ]; then $(PY) -m venv "$(VENV)"; fi
	@$(VENV)/bin/python -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ required; recreate the venv"'
	@$(VENV)/bin/python -m ensurepip --upgrade >/dev/null
	$(VENV)/bin/python -m pip install -q -r apps/api/requirements-dev.txt

test: venv ## Chay test nhanh (kho luu tru trong RAM, khong can Postgres)
	PATH="$(abspath $(VENV))/bin:$(PATH)" $(PYTEST) -q

test-db: venv ## Chay test day du tren Postgres that (dung container postgres cua compose)
	docker compose up -d postgres
	@until docker compose exec -T postgres pg_isready -U aiops >/dev/null 2>&1; do sleep 1; done
	-docker compose exec -T postgres psql -U aiops -d postgres -c "CREATE DATABASE aiops_test"
	PATH="$(abspath $(VENV))/bin:$(PATH)" TEST_DATABASE_URL=$(TEST_DB_URL) $(PYTEST) -q

opa-test: ## Chay test chinh sach OPA (rego) bang container opa
	docker run --rm -v "$(CURDIR)/packages/policies:/policies:ro" openpolicyagent/opa:1.23.3-static test /policies -v

check: ## Kiem tra cu phap script va chart truoc khi day len Git
	bash -n install.sh scripts/demo-incident.sh
	docker run --rm -v "$(CURDIR):/w:ro" koalaman/shellcheck:stable -S warning /w/install.sh /w/scripts/demo-incident.sh /w/scripts/check_generated_iac.sh /w/scripts/dev/check.sh /w/scripts/dev/preview.sh /w/scripts/dev/deploy_vps.sh
	helm lint deploy/helm/aiops

sandbox-image: ## Build image Sandbox Runner (lan dau co the vai phut, ~vai GB)
	docker build -t aiops-sandbox-runner:latest workers/sandbox-runner

sandbox-proxy: ## Bat proxy chan egress cho Sandbox (profile sandbox)
	docker compose --profile sandbox up -d egress-proxy

sandbox-selftest: ## Tu kiem tra Sandbox Runner tren Docker that (can sandbox-image truoc)
	bash workers/sandbox-runner/selftest.sh

.PHONY: personal-up personal-status personal-execution-up
personal-up: ## Bat nen doc/phan tich ca nhan (khong Vault, Temporal UI hoac worker thuc thi)
	docker compose up -d --build postgres redis opa keycloak api web

personal-status: ## Xem trang thai cac dich vu local
	docker compose ps

personal-execution-up: ## Bat them Temporal; worker va credential thuc thi phai cau hinh rieng
	docker compose up -d temporal

COMMUNITY_DEMO_PROJECT ?= aiops-community-demo
export COMMUNITY_DEMO_PROJECT COMMUNITY_IMAGE_TAG
COMMUNITY_DEMO_COMPOSE = docker compose --env-file deploy/community-demo.env -p "$$COMMUNITY_DEMO_PROJECT" -f docker-compose.yml -f deploy/compose.community-demo.yml
COMMUNITY_IMAGE_COMPOSE = $(COMMUNITY_DEMO_COMPOSE) -f deploy/compose.community-images.yml

.PHONY: community-demo-up community-demo-images-up community-demo-status community-demo-logs community-demo-down
community-demo-up: ## Bat demo Community tren localhost
	$(COMMUNITY_DEMO_COMPOSE) up -d --build postgres redis opa keycloak api web

community-demo-images-up: ## Bat demo Community bang image OCI da nap
	$(COMMUNITY_IMAGE_COMPOSE) pull --policy missing postgres redis opa keycloak
	$(COMMUNITY_IMAGE_COMPOSE) up -d --no-build --pull never postgres redis opa keycloak api web

community-demo-status: ## Xem trang thai demo Community
	$(COMMUNITY_DEMO_COMPOSE) ps

community-demo-logs: ## Xem log gan nhat cua demo Community
	$(COMMUNITY_DEMO_COMPOSE) logs --tail 100 api web keycloak

community-demo-down: ## Dung demo Community, giu du lieu Postgres
	$(COMMUNITY_DEMO_COMPOSE) down

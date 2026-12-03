# =============================================================================
# Findly — Atalhos de desenvolvimento (monorepo)
# =============================================================================
# Roda backend (Django/Celery/Postgres/Redis) e frontend (Next.js) juntos ou
# separados, via Docker ou localmente.
#
# Ver todos os alvos:      make help
# Requer `make` (Linux/macOS/WSL/Git Bash). No Windows:
#   - via Git Bash (recomendado): "C:\Program Files\Git\bin\bash.exe"
#   - ou instale:  choco install make   /   scoop install make
# Os alvos "docker-*" exigem o daemon do Docker em execução.
# =============================================================================

COMPOSE       ?= docker compose
COMPOSE_FILE  ?= docker-compose.yml
DC            := $(COMPOSE) -f $(COMPOSE_FILE)
PROD_COMPOSE_FILE ?= backend/docker-compose.prod.yml
PROD_ENV_FILE     ?= backend/.env.production

BACKEND_DIR   := backend
FRONTEND_DIR  := frontend
VENV          ?= .venv

# Detecta o interpretador do venv conforme o sistema operacional.
ifeq ($(OS),Windows_NT)
    VENV_PY      := $(VENV)/Scripts/python.exe
    VENV_PIP     := $(VENV)/Scripts/python.exe -m pip
    BACKEND_RUN  := cd $(BACKEND_DIR) &&
    FRONTEND_RUN := cd $(FRONTEND_DIR) &&
    NOOP         := @rem
    PYTHON       ?= python
else
    VENV_PY      := $(VENV)/bin/python
    VENV_PIP     := $(VENV)/bin/python -m pip
    BACKEND_RUN  := cd $(BACKEND_DIR) &&
    FRONTEND_RUN := cd $(FRONTEND_DIR) &&
    NOOP         := @:
    PYTHON       ?= python3
endif

MANAGE := ../$(VENV_PY) manage.py

.DEFAULT_GOAL := help

define HELP_TEXT
Findly - atalhos disponiveis:

  Docker (stack completa)
    up                      Sobe back + front (build incluido)
    down                    Derruba a stack completa
    build                   Reconstroi as imagens (back + front)
    restart                 Reinicia a stack completa
    ps                      Status dos containers
    logs                    Logs de todos os servicos (-f)

  Docker (por servico)
    up-back                 Sobe apenas o backend (db, redis, migrate, web, worker, beat)
    up-front                Sobe apenas o frontend
    down-back               Derruba apenas o backend
    down-front              Derruba apenas o frontend
    build-back              Reconstroi imagens do backend
    build-front             Reconstroi imagem do frontend
    logs-back               Logs do backend (-f)
    logs-front              Logs do frontend (-f)
    logs-web                Logs do servico web (Django)
    logs-worker             Logs do worker Celery
    logs-beat               Logs do beat Celery
    sh                      Shell no container web (backend)
    dbshell                 psql no container do banco

  Backend local (usa .venv da raiz, roda a partir de backend/)
    venv                    Cria o ambiente virtual (.venv) na raiz
    install-back            Instala dependencias Python (dev) no .venv
    run-back                Roda o Django local (manage.py runserver)
    migrate                 Aplica migracoes (local)
    makemigrations          Cria migracoes (local)
    superuser               Cria superusuario (local)
    shell-plus              Abre shell_plus do Django (local)
    check                   Django system check (local)
    test                    Testes backend com pytest (local)
    cov                     Testes backend com cobertura (local)
    lint                    Lint Python com ruff (local)
    format                  Formata Python com black + ruff (local)
    worker                  Worker Celery local
    beat                    Beat Celery local

  Frontend local
    install-front           Instala dependencias do frontend (npm ci)
    run-front               Roda o Next.js em desenvolvimento
    build-front-local       Build de producao do Next.js
    start-front             Serve o build de producao do Next.js
    lint-front              Lint do frontend (eslint)

  Utilitarios
    gen-secret              Gera DJANGO_SECRET_KEY e DJANGO_ADMIN_URL
    check-prod-env          Valida backend/.env.production (nao sobe nada)
    prod-config             Renderiza o compose de producao
    prod-up                 Sobe a stack de producao (Quick Tunnel incluso)
    tunnel-url              Grava a URL do Quick Tunnel no env e recria web/worker/beat
    clean                   Remove caches Python/pytest/ruff
    reset                   ATENCAO: remove containers E volumes (apaga banco)
endef

.PHONY: help
help: ## Lista os alvos disponiveis
	$(info $(HELP_TEXT))
	$(NOOP)

# -----------------------------------------------------------------------------
# Docker - stack completa
# -----------------------------------------------------------------------------
.PHONY: up
up: ## Sobe backend + frontend (build incluido)
	$(DC) up -d --build

.PHONY: down
down: ## Derruba a stack completa
	$(DC) down

.PHONY: build
build: ## Reconstroi as imagens (back + front)
	$(DC) build

.PHONY: restart
restart: ## Reinicia a stack completa
	$(DC) restart

.PHONY: ps
ps: ## Status dos containers
	$(DC) ps

.PHONY: logs
logs: ## Logs de todos os servicos
	$(DC) logs -f

# -----------------------------------------------------------------------------
# Docker - por servico
# -----------------------------------------------------------------------------
.PHONY: up-back
up-back: ## Sobe apenas o backend
	$(DC) up -d --build db redis migrate web worker beat

.PHONY: up-front
up-front: ## Sobe apenas o frontend
	$(DC) up -d --build frontend

.PHONY: down-back
down-back: ## Derruba servicos do backend
	$(DC) stop db redis migrate web worker beat
	$(DC) rm -f db redis migrate web worker beat

.PHONY: down-front
down-front: ## Derruba frontend
	$(DC) stop frontend
	$(DC) rm -f frontend

.PHONY: build-back
build-back: ## Reconstroi imagens do backend
	$(DC) build migrate web worker beat

.PHONY: build-front
build-front: ## Reconstroi imagem do frontend
	$(DC) build frontend

.PHONY: logs-back
logs-back: ## Logs do backend
	$(DC) logs -f db redis migrate web worker beat

.PHONY: logs-front
logs-front: ## Logs do frontend
	$(DC) logs -f frontend

.PHONY: logs-web
logs-web: ## Logs do servico web Django
	$(DC) logs -f web

.PHONY: logs-worker
logs-worker: ## Logs do worker Celery
	$(DC) logs -f worker

.PHONY: logs-beat
logs-beat: ## Logs do beat Celery
	$(DC) logs -f beat

.PHONY: sh
sh: ## Shell no container web
	$(DC) exec web bash

.PHONY: dbshell
dbshell: ## psql no container do banco
	$(DC) exec db sh -lc 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

.PHONY: docker-migrate
docker-migrate: ## Aplica migracoes no container web
	$(DC) exec web python manage.py migrate

.PHONY: docker-test
docker-test: ## Roda testes no container web
	$(DC) exec web python -m pytest

# -----------------------------------------------------------------------------
# Backend local (.venv na raiz)
# -----------------------------------------------------------------------------
.PHONY: venv
venv: ## Cria o ambiente virtual na raiz
	python -m venv $(VENV)

.PHONY: install-back
install-back: ## Instala dependencias Python (dev)
	$(VENV_PIP) install --upgrade pip
	$(VENV_PIP) install -r $(BACKEND_DIR)/requirements-dev.txt

.PHONY: run-back
run-back: ## Roda Django local
	$(BACKEND_RUN) $(MANAGE) runserver 0.0.0.0:8000

.PHONY: migrate
migrate: ## Aplica migracoes (local)
	$(BACKEND_RUN) $(MANAGE) migrate

.PHONY: makemigrations
makemigrations: ## Cria migracoes (local)
	$(BACKEND_RUN) $(MANAGE) makemigrations

.PHONY: superuser
superuser: ## Cria superusuario (local)
	$(BACKEND_RUN) $(MANAGE) createsuperuser

.PHONY: shell-plus
shell-plus: ## Abre shell_plus (local)
	$(BACKEND_RUN) $(MANAGE) shell_plus

.PHONY: check
check: ## Django system check (local)
	$(BACKEND_RUN) $(MANAGE) check

.PHONY: test
test: ## Testes backend com pytest (local)
	$(BACKEND_RUN) ../$(VENV_PY) -m pytest

.PHONY: cov
cov: ## Testes backend com cobertura (local)
	$(BACKEND_RUN) ../$(VENV_PY) -m pytest --cov=src --cov-report=term-missing

.PHONY: lint
lint: ## Lint Python com ruff (local)
	$(BACKEND_RUN) ../$(VENV_PY) -m ruff check src

.PHONY: format
format: ## Formata Python com black + ruff (local)
	$(BACKEND_RUN) ../$(VENV_PY) -m black src
	$(BACKEND_RUN) ../$(VENV_PY) -m ruff check --fix src

.PHONY: worker
worker: ## Worker Celery local
	$(BACKEND_RUN) ../$(VENV_PY) -m celery -A config worker -l info

.PHONY: beat
beat: ## Beat Celery local
	$(BACKEND_RUN) ../$(VENV_PY) -m celery -A config beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler

# -----------------------------------------------------------------------------
# Frontend local
# -----------------------------------------------------------------------------
.PHONY: install-front
install-front: ## Instala dependencias do frontend
	$(FRONTEND_RUN) npm ci

.PHONY: run-front
run-front: ## Roda Next.js em desenvolvimento
	$(FRONTEND_RUN) npm run dev

.PHONY: build-front-local
build-front-local: ## Build de producao do Next.js
	$(FRONTEND_RUN) npm run build

.PHONY: start-front
start-front: ## Serve o build de producao do Next.js
	$(FRONTEND_RUN) npm run start

.PHONY: lint-front
lint-front: ## Lint do frontend
	$(FRONTEND_RUN) npm run lint

# -----------------------------------------------------------------------------
# Utilitarios
# -----------------------------------------------------------------------------
.PHONY: gen-secret
gen-secret: ## Gera DJANGO_SECRET_KEY e DJANGO_ADMIN_URL
	$(BACKEND_RUN) ../$(VENV_PY) -c "import secrets; print('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(50)); print('DJANGO_ADMIN_URL=' + secrets.token_urlsafe(18).replace('_','').replace('-','') + '/')"

.PHONY: check-prod-env
check-prod-env: ## Valida backend/.env.production antes do deploy
	$(PYTHON) backend/scripts/check_prod_env.py $(PROD_ENV_FILE)

.PHONY: prod-config
prod-config: ## Renderiza o compose de producao (sem subir)
	$(COMPOSE) --env-file $(PROD_ENV_FILE) -f $(PROD_COMPOSE_FILE) config --quiet

.PHONY: prod-up
prod-up: ## Sobe a stack de producao (Quick Tunnel incluso)
	$(COMPOSE) --env-file $(PROD_ENV_FILE) -f $(PROD_COMPOSE_FILE) up -d --build

.PHONY: tunnel-url
tunnel-url: ## Grava a URL do Quick Tunnel no env e recria web/worker/beat
	$(PYTHON) backend/scripts/set_tunnel_url.py $(PROD_ENV_FILE)

.PHONY: reset
reset: ## ATENCAO: remove containers E volumes (apaga o banco)
	$(DC) down -v

.PHONY: clean
clean: ## Remove caches Python/pytest/ruff
	$(VENV_PY) -c "import pathlib,shutil; [shutil.rmtree(d,ignore_errors=True) for d in pathlib.Path('.').rglob('__pycache__') if '.venv' not in d.parts and 'node_modules' not in d.parts and '.next' not in d.parts]; shutil.rmtree('.pytest_cache',ignore_errors=True); shutil.rmtree('.ruff_cache',ignore_errors=True); shutil.rmtree('htmlcov',ignore_errors=True); pathlib.Path('.coverage').unlink(missing_ok=True); print('Caches removidos.')"

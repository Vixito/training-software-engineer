UV_IMAGE = ghcr.io/astral-sh/uv:0.13.14-python3.14-trixie-slim

DOCKER_ARGS = --rm \
	--network host \
	-v "$(CURDIR):/workspace" \
	-v ai-gateway-uv-cache:/root/.cache/uv \
	-v ai-gateway-uv-venv:/opt/venv \
	-w /workspace \
	-e UV_PROJECT_ENVIRONMENT=/opt/venv

.PHONY: lock install test test-sqlite test-postgres run

# Actualizar uv.lock
lock:
	docker run $(DOCKER_ARGS) $(UV_IMAGE) uv lock

# Instalar dependencias de producción y desarrollo
install:
	docker run $(DOCKER_ARGS) $(UV_IMAGE) uv sync --group dev --locked

# Ejecutar todas las pruebas
test: test-sqlite test-postgres

# Pruebas con SQLite
test-sqlite:
	docker run $(DOCKER_ARGS) $(UV_IMAGE) sh -c 'uv sync --group dev --locked && DATABASE_BACKEND=sqlite uv run --locked pytest'

# Pruebas con PostgreSQL
test-postgres:
	doppler run --project training-software-engineer --config dev -- docker run $(DOCKER_ARGS) -e DATABASE_URL_TEST $(UV_IMAGE) sh -c 'uv sync --group dev --locked && DATABASE_BACKEND=postgres uv run --locked pytest'

# Iniciar FastAPI
run:
	doppler run --project training-software-engineer --config dev -- docker run $(DOCKER_ARGS) \
		-e DATABASE_BACKEND \
		-e DATABASE_URL \
		-e DB_PATH \
		-e GEMINI_API_KEY \
		-e OPENROUTER_API_KEY \
		-e OPENROUTER_MODEL \
		$(UV_IMAGE) \
		sh -c 'uv run --locked uvicorn main:app --host 0.0.0.0 --port 8000 --reload'
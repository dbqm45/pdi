# DI Decision (pdi) w kontenerze: odbiornik zdarzeń (`pdi-receiver`, domyślnie) i zdalny serwer MCP
# (`pdi-mcp --http`) z jednego obrazu (compose.yaml). Układ źródeł zostaje jak w repo, bo pdi czyta schematy z
# <repo>/contract (src/pdi/contract.py); rejestr decyzji to wolumin /data/registry (PDI_REGISTRY_PATH).
# Konsola zostaje lokalna (127.0.0.1, jedna osoba) do usługi pdi (DA4). tests/test_container.py pilnuje tego pliku.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv

# git: rejestr może być repozytorium, a pdi commituje każdy zapis (Registry.commit).
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH=/app/.venv/bin:$PATH
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
# PDI_EXTRAS=semantic: podpowiedzi także po znaczeniu (P2b, DP9; fastembed + ONNX, model pobierany przy pierwszym
# użyciu do PDI_SEMANTIC_CACHE=/data/models). Obraz z CI ma go zawsze; działa dopiero z PDI_SEMANTIC=1.
ARG PDI_EXTRAS=""
RUN uv sync --locked --no-dev --no-install-project ${PDI_EXTRAS:+--extra $PDI_EXTRAS}
COPY contract ./contract
COPY src ./src
RUN uv sync --locked --no-dev ${PDI_EXTRAS:+--extra $PDI_EXTRAS}

RUN useradd --system --uid 10001 --home-dir /data pdi && mkdir -p /data/registry /data/registries /data/models && chown -R pdi /data
USER pdi
ENV PDI_REGISTRY_PATH=/data/registry PDI_SEMANTIC_CACHE=/data/models PDI_RECEIVER_HOST=0.0.0.0 PDI_RECEIVER_PORT=8787
EXPOSE 8787 8788 8790
CMD ["pdi-receiver"]

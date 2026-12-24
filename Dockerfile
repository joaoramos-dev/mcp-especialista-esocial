# Uma imagem para os dois processos: servidor MCP (padrão) e ingestão agendada.
FROM python:3.13-slim

RUN pip install --no-cache-dir "uv>=0.9,<1"

# libarchive: leitura dos leiautes antigos publicados em RAR
RUN apt-get update \
    && apt-get install -y --no-install-recommends libarchive13t64 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH" \
    ORIGINAIS_DIR=/data/originais

WORKDIR /app

# dependências primeiro (camada reaproveitada enquanto o lock não muda)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ ./src/
COPY db/ ./db/
RUN uv sync --frozen --no-dev

RUN useradd --system --uid 10001 --home /app esocial \
    && mkdir -p /data/originais && chown esocial /data/originais
USER esocial

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status != 200)"

# HTTP exige MCP_TOKEN. Ingestão: `python -m especialista_esocial.ingestao --agendar 03:17`
CMD ["python", "-m", "especialista_esocial", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]

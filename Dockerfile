FROM python:3.11-slim

WORKDIR /app

# Instalar dependências do sistema
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Instalar uv para gerenciar deps
RUN pip install uv

# Copiar arquivos de dependências
COPY pyproject.toml uv.lock ./

# Instalar dependências (sem dev)
RUN uv sync --no-dev --frozen

# Copiar código fonte
COPY src/ ./src/

# Porta do servidor HTTP
EXPOSE 8000

# Rodar MCP em modo HTTP/SSE
CMD ["uv", "run", "python", "-m", "especialista_esocial", "--transport", "sse", "--port", "8000", "--host", "0.0.0.0"]

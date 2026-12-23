"""Servidor MCP: `python -m especialista_esocial [--transport stdio|http]`.

- stdio (padrão): para clientes locais (Claude Desktop, Cursor...).
- http: Streamable HTTP em /mcp, para deploy. Exige `MCP_TOKEN` (Bearer) salvo com
  `--sem-token`, que só deve ser usado numa rede fechada. `/health` responde sem autenticação.
"""

import argparse
import asyncio
import os
import sys

from dotenv import load_dotenv


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Servidor MCP do especialista em eSocial")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP: endereço (padrão 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP: porta (padrão 8000)")
    parser.add_argument(
        "--sem-token", action="store_true", help="HTTP sem autenticação (só em rede fechada)"
    )
    args = parser.parse_args()

    # importado depois do load_dotenv: o servidor lê o ambiente ao subir
    from especialista_esocial.server import exigir_token, server

    if args.transport == "stdio":
        asyncio.run(server.run_stdio_async())
        return

    token = os.environ.get("MCP_TOKEN")
    if not token and not args.sem_token:
        print("Defina MCP_TOKEN (ou use --sem-token numa rede fechada).", file=sys.stderr)
        sys.exit(2)
    exigir_token(token)
    server.run(transport="http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()

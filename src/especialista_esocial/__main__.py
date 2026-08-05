"""Entry point para python -m especialista_esocial."""

import argparse
import asyncio

from dotenv import load_dotenv

from especialista_esocial.server import server


def main() -> None:
    """Entry point com suporte a STDIO e SSE."""
    load_dotenv()

    parser = argparse.ArgumentParser(description="eSocial Knowledge MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default="stdio",
        help="Transporte: stdio (local) ou sse (HTTP)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Porta para transporte SSE (default: 8000)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host para transporte SSE (default: 127.0.0.1)",
    )
    args = parser.parse_args()

    if args.transport == "sse":
        # Modo HTTP/SSE para deploy
        server.run(transport="sse", host=args.host, port=args.port)
    else:
        # Modo STDIO para uso local
        asyncio.run(server.run_stdio_async())


if __name__ == "__main__":
    main()

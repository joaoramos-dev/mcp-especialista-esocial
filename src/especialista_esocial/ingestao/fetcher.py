"""Busca de conteúdo. Seam com dois adapters: HTTP (produção) e em memória (testes)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Protocol
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "esocial-docs-crawler/1.0"
MAX_REDIRECIONAMENTOS = 5


@dataclass(frozen=True)
class Resposta:
    url_final: str  # após redirecionamentos; base para resolver links relativos
    status: int
    content_type: str
    conteudo: bytes


class ErroBusca(Exception):
    """Falha de rede ou resposta de servidor (5xx, 429): a URL deve ser tentada de novo depois."""


class BloqueadoPorRobots(Exception):
    """O robots.txt proíbe a URL."""


class Fetcher(Protocol):
    async def get(self, url: str) -> Resposta:
        """Busca a URL. Levanta ErroBusca ou BloqueadoPorRobots; 404/410 voltam como Resposta."""
        ...


class HttpFetcher:
    """Fetcher real: limite de requisições, User-Agent do projeto e respeito ao robots.txt (Q10)."""

    def __init__(
        self,
        intervalo: float = 1.0,
        user_agent: str = USER_AGENT,
        robots_url: str = "https://www.gov.br/robots.txt",
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._intervalo = intervalo
        self._user_agent = user_agent
        self._robots_url = robots_url
        self._robots: RobotFileParser | None = None
        self._ultimo = 0.0
        # redirecionamentos seguidos à mão: só dentro do mesmo host (o gov.br às vezes
        # redireciona para sistemas fora do escopo, como frontend.esocial.gov.br)
        self._client = httpx.AsyncClient(
            headers={"User-Agent": user_agent},
            follow_redirects=False,
            timeout=timeout,
            transport=transport,
        )

    async def _esperar_vez(self) -> None:
        espera = self._intervalo - (time.monotonic() - self._ultimo)
        if espera > 0:
            await asyncio.sleep(espera)
        self._ultimo = time.monotonic()

    async def _carregar_robots(self) -> RobotFileParser:
        if self._robots is None:
            rp = RobotFileParser()
            try:
                await self._esperar_vez()
                r = await self._client.get(self._robots_url)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except httpx.HTTPError:
                rp.parse([])
            self._robots = rp
        return self._robots

    async def get(self, url: str) -> Resposta:
        robots = await self._carregar_robots()
        if not robots.can_fetch(self._user_agent, url):
            raise BloqueadoPorRobots(url)
        atual = url
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            await self._esperar_vez()
            try:
                r = await self._client.get(atual)
            except httpx.HTTPError as e:
                raise ErroBusca(f"{type(e).__name__}: {e}") from e
            if r.status_code >= 500 or r.status_code == 429:
                raise ErroBusca(f"HTTP {r.status_code}")
            if r.is_redirect and "location" in r.headers:
                destino = str(r.url.join(r.headers["location"]))
                if httpx.URL(destino).host != httpx.URL(url).host:
                    # fora do host: devolve o redirecionamento sem segui-lo; o chamador decide
                    return Resposta(
                        url_final=destino, status=r.status_code, content_type="", conteudo=b""
                    )
                if not robots.can_fetch(self._user_agent, destino):
                    raise BloqueadoPorRobots(destino)
                atual = destino
                continue
            return Resposta(
                url_final=str(r.url),
                status=r.status_code,
                content_type=r.headers.get("content-type", ""),
                conteudo=r.content,
            )
        raise ErroBusca(f"mais de {MAX_REDIRECIONAMENTOS} redirecionamentos")

    async def close(self) -> None:
        await self._client.aclose()


class FakeFetcher:
    """Fetcher em memória: `paginas` mapeia URL → (content_type, bytes). Ausente → 404.

    `falhas` lista URLs que levantam ErroBusca, para simular instabilidade.
    """

    def __init__(
        self,
        paginas: dict[str, tuple[str, bytes]],
        falhas: set[str] | None = None,
    ) -> None:
        self.paginas = dict(paginas)
        self.falhas = set(falhas or ())
        self.chamadas: list[str] = []

    async def get(self, url: str) -> Resposta:
        self.chamadas.append(url)
        if url in self.falhas:
            raise ErroBusca("falha simulada")
        if url not in self.paginas:
            return Resposta(url, 404, "text/html", b"")
        content_type, conteudo = self.paginas[url]
        return Resposta(url, 200, content_type, conteudo)

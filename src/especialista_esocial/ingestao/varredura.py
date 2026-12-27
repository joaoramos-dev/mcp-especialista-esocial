"""Varredura: percorre o site, grava o que é novo ou mudou e retira o que sumiu.

Interface única: `varrer(...)` devolve um `Relatorio`. Rede (Fetcher), disco
(PastaOriginais) e banco (pool asyncpg) entram como dependências, então o mesmo
código roda contra o gov.br ou contra fixtures em memória.

Identidade do conteúdo (Q5):
- arquivo: SHA-256 dos bytes baixados;
- página HTML: SHA-256 do texto extraído, porque o HTML do Plone muda a cada
  acesso (menus, datas, tokens) sem que o conteúdo mude.
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
from collections import deque
from dataclasses import dataclass, field

import asyncpg

from especialista_esocial.ingestao import escopo
from especialista_esocial.ingestao.extracao import Extraido, extrair, suportado
from especialista_esocial.ingestao.fetcher import BloqueadoPorRobots, ErroBusca, Fetcher
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.registro import NovaVersao, Registro
from especialista_esocial.ingestao.trechos import dividir

logger = logging.getLogger(__name__)

MAX_URLS = 20_000
MAX_PROFUNDIDADE_ZIP = 3
# Acima desta proporção de falhas, nada é retirado: o site pode estar instável
LIMITE_FALHAS_PARA_RETIRAR = 0.10


@dataclass
class Relatorio:
    varredura_id: int = 0
    status: str = "rodando"
    novos: list[str] = field(default_factory=list)
    alterados: list[str] = field(default_factory=list)
    inalterados: int = 0
    retirados: list[str] = field(default_factory=list)
    falhas: dict[str, str] = field(default_factory=dict)
    retirada_suspensa: str | None = None
    reprocessados: list[str] = field(default_factory=list)  # extração que tinha dado erro
    reclassificados: int = 0  # fontes que mudaram de tipo por regra nova

    def contagens(self) -> dict[str, int]:
        return {
            "novos": len(self.novos),
            "alterados": len(self.alterados),
            "inalterados": self.inalterados,
            "retirados": len(self.retirados),
            "falhas": len(self.falhas),
        }

    def detalhes(self) -> dict:
        return {
            "novos": self.novos,
            "alterados": self.alterados,
            "retirados": self.retirados,
            "falhas": self.falhas,
            "retirada_suspensa": self.retirada_suspensa,
            "reprocessados": self.reprocessados,
            "reclassificados": self.reclassificados,
        }


def _reprocessar(status_extracao: str, url: str, content_type: str, conteudo: bytes) -> bool:
    """Mesmo conteúdo, mas a extração anterior falhou ou não tinha extrator que hoje existe."""
    if status_extracao == "erro":
        return True
    return status_extracao == "nao_suportado" and suportado(url, content_type, conteudo)


def _eh_html(url: str, content_type: str) -> bool:
    if escopo.eh_arquivo(url):
        return False
    return "html" in content_type.lower() or not content_type


def _hash_texto(extraido: Extraido) -> str:
    partes = [extraido.titulo] + [f"{s.titulo}\n{s.texto}" for s in extraido.secoes]
    return hashlib.sha256("\n\n".join(partes).encode("utf-8")).hexdigest()


class _Varredura:
    def __init__(
        self, registro: Registro, fetcher: Fetcher, originais: PastaOriginais, max_urls: int
    ) -> None:
        self.registro = registro
        self.fetcher = fetcher
        self.originais = originais
        self.max_urls = max_urls
        self.relatorio = Relatorio()
        self.vistos: set[int] = set()  # ids de fontes presentes nesta varredura
        self.titulos_links: dict[str, str] = {}  # url → texto do link que apontou para ela

    async def executar(self, sementes: tuple[str, ...]) -> Relatorio:
        r = self.relatorio
        r.varredura_id = await self.registro.iniciar_varredura()
        try:
            sementes_ok = await self._percorrer(sementes)
            await self._retirar(sementes_ok)
            r.reclassificados = await self.registro.reclassificar(escopo.classificar)
            r.status = "concluida"
        except Exception as e:
            logger.exception("Varredura abortada")
            r.status = "falhou"
            r.falhas["(varredura)"] = f"{type(e).__name__}: {e}"
        await self.registro.finalizar_varredura(
            r.varredura_id, r.status, r.contagens(), r.detalhes()
        )
        return r

    async def _percorrer(self, sementes: tuple[str, ...]) -> bool:
        fila: deque[str] = deque()
        enfileirados: set[str] = set()
        for s in sementes:
            url = escopo.normalizar(s)
            if url and url not in enfileirados:
                fila.append(url)
                enfileirados.add(url)
        sementes_norm = set(enfileirados)
        sementes_ok = True
        processados: set[str] = set()

        while fila:
            if len(enfileirados) > self.max_urls:
                self.relatorio.retirada_suspensa = f"limite de {self.max_urls} URLs atingido"
                break
            url = fila.popleft()
            try:
                resposta = await self.fetcher.get(url)
            except BloqueadoPorRobots:
                await self._preservar(url)
                continue
            except ErroBusca as e:
                self.relatorio.falhas[url] = str(e)
                await self._preservar(url)
                sementes_ok &= url not in sementes_norm
                continue

            if resposta.status in (404, 410):
                sementes_ok &= url not in sementes_norm
                continue  # some do site: será retirada se existia
            if 300 <= resposta.status < 400:
                continue  # redirecionamento para fora do host, não seguido pelo fetcher
            if resposta.status >= 400:
                self.relatorio.falhas[url] = f"HTTP {resposta.status}"
                await self._preservar(url)
                sementes_ok &= url not in sementes_norm
                continue

            # redirecionamento para fora do escopo: ignora
            final = escopo.normalizar(resposta.url_final) or None
            if final is None:
                continue
            if final in processados:
                continue  # redirecionou para algo já gravado
            processados.update((url, final))
            enfileirados.add(final)

            try:
                links = await self._processar(final, resposta.content_type, resposta.conteudo)
            except Exception as e:  # erro inesperado num documento não para a varredura
                logger.exception("Falha ao processar %s", final)
                self.relatorio.falhas[final] = f"{type(e).__name__}: {e}"[:500]
                await self._preservar(final)
                continue

            for href, texto in links:
                destino = escopo.normalizar(href, base=resposta.url_final)
                if not destino:
                    continue
                if destino not in enfileirados:
                    enfileirados.add(destino)
                    fila.append(destino)
                # link com âncora (`regras.html#REGRA_X`) é referência, não o nome da página
                # o primeiro link que nomeia o destino vale; "aqui" e "Baixar PDF" não nomeiam
                if (
                    "#" not in href
                    and destino not in self.titulos_links
                    and (titulo := escopo.limpar_titulo(texto))
                ):
                    self.titulos_links[destino] = titulo
        return sementes_ok

    async def _preservar(self, url: str) -> None:
        """URL que falhou continua valendo: não pode ser retirada por uma falha temporária."""
        existente = await self.registro.fonte(url)
        if existente:
            self.vistos.add(existente["id"])
            self.vistos.update(await self.registro.marcar_filhos_vistos(existente["id"]))

    def _titulo_inalterado(self, url: str, existente: dict, extraido) -> str | None:
        """Título para uma fonte que não mudou (None mantém o gravado).

        Sem isso, um título ruim gravado por uma regra antiga ficaria para sempre: o conteúdo
        não muda, e a fonte não é extraída de novo.
        """
        if titulo := self.titulos_links.get(url):
            return titulo
        if extraido and (titulo := escopo.limpar_titulo(extraido.titulo)):
            return titulo  # página HTML: o <title> é extraído a cada varredura
        gravado = existente.get("titulo")
        if gravado and escopo.limpar_titulo(gravado) != gravado:
            return escopo.limpar_titulo(gravado) or escopo.nome_arquivo(url)
        return None

    async def _processar(
        self,
        url: str,
        content_type: str,
        conteudo: bytes,
        origem_id: int | None = None,
        profundidade: int = 0,
    ) -> list[tuple[str, str]]:
        """Grava uma URL (ou item de ZIP). Devolve os links a seguir (só páginas HTML)."""
        html = origem_id is None and _eh_html(url, content_type)
        # página: o hash é do texto, então extrai antes; arquivo: hash dos bytes, e a
        # extração (cara em PDFs e ZIPs) só acontece se o conteúdo for novo
        extraido = extrair(url, content_type, conteudo) if html else None
        sha = _hash_texto(extraido) if extraido else hashlib.sha256(conteudo).hexdigest()
        links = extraido.links if extraido else []

        existente = await self.registro.fonte(url)
        mesmo_conteudo = existente is not None and existente["sha256"] == sha
        if mesmo_conteudo and not _reprocessar(
            existente["status_extracao"], url, content_type, conteudo
        ):
            self.vistos.add(existente["id"])
            await self.registro.marcar_vista(existente["id"], self._titulo_inalterado(url, existente, extraido))
            if existente["status"] == "retirado":
                self.relatorio.novos.append(url)  # reapareceu
            else:
                self.relatorio.inalterados += 1
            self.vistos.update(await self.registro.marcar_filhos_vistos(existente["id"]))
            return links

        if extraido is None:
            extraido = extrair(url, content_type, conteudo)
        titulo = (
            self.titulos_links.get(url) or escopo.limpar_titulo(extraido.titulo) or escopo.nome_arquivo(url)
        )
        ext = escopo.extensao(url.split("!/", 1)[-1]) or ("html" if html else "")
        publicado_em = extraido.publicado_em
        if origem_id is None and not html:
            publicado_em = await self._data_publicacao(url)

        versao = NovaVersao(
            sha256=sha,
            tamanho=len(conteudo),
            content_type=content_type,
            caminho_original=self.originais.salvar(sha, ext, conteudo),
            status_extracao=extraido.status,
            erro=extraido.erro,
            publicado_em=publicado_em,
            trechos=dividir(extraido.secoes),
        )
        fonte_id = await self.registro.gravar_versao(
            url, escopo.classificar(url, titulo), titulo, origem_id, versao
        )
        self.vistos.add(fonte_id)
        if mesmo_conteudo:
            # mesmo arquivo cuja extração tinha falhado ou não tinha extrator: reprocessado
            self.relatorio.reprocessados.append(url)
        else:
            (self.relatorio.alterados if existente else self.relatorio.novos).append(url)

        if extraido.filhos and profundidade < MAX_PROFUNDIDADE_ZIP:
            for caminho, dados in extraido.filhos:
                filho_url = f"{url}!/{caminho}"
                tipo = mimetypes.guess_type(caminho)[0] or ""
                try:
                    await self._processar(filho_url, tipo, dados, fonte_id, profundidade + 1)
                except Exception as e:
                    logger.exception("Falha ao processar %s", filho_url)
                    self.relatorio.falhas[filho_url] = f"{type(e).__name__}: {e}"[:500]
        return links

    async def _data_publicacao(self, url: str) -> str | None:
        """'Publicado em'/'Atualizado em' da página /view do Plone. Só metadado: falha é ignorada."""
        try:
            r = await self.fetcher.get(f"{url}/view")
        except (ErroBusca, BloqueadoPorRobots):
            return None
        if r.status != 200:
            return None
        return extrair(f"{url}/view", "text/html", r.conteudo).publicado_em

    async def _retirar(self, sementes_ok: bool) -> None:
        r = self.relatorio
        if r.retirada_suspensa:
            return
        if not sementes_ok:
            r.retirada_suspensa = "uma das sementes falhou"
            return
        total = len(self.vistos) + len(r.falhas)
        if total and len(r.falhas) / total > LIMITE_FALHAS_PARA_RETIRAR:
            r.retirada_suspensa = f"{len(r.falhas)} falhas em {total} URLs"
            return
        r.retirados = await self.registro.retirar_ausentes(self.vistos)


async def varrer(
    pool: asyncpg.Pool,
    fetcher: Fetcher,
    originais: PastaOriginais,
    sementes: tuple[str, ...] = escopo.SEMENTES,
    max_urls: int = MAX_URLS,
    retirar: bool = True,
) -> Relatorio:
    """Executa uma varredura e grava o relatório em `varreduras`.

    `retirar=False` (use em varredura parcial, com sementes próprias): o que não foi visto
    pode só estar fora do pedaço varrido, então nada é marcado como retirado.
    """
    v = _Varredura(Registro(pool), fetcher, originais, max_urls)
    if not retirar:
        v.relatorio.retirada_suspensa = "varredura parcial"
    return await v.executar(sementes)

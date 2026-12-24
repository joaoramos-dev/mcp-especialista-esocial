"""Camada estruturada dos XSDs (docs/arquitetura.md, F3).

Roda depois da varredura. Um pacote é uma pasta de XSDs dentro de um ZIP capturado que tem
XSDs de evento (evt*.xsd). Só trata ZIPs novos ou com versão nova; é retomável e idempotente.

Pacotes com o mesmo XSD de evento e o mesmo tipos.xsd geram a mesma árvore de campos:
cada árvore distinta (`estruturas.md5`) é gravada uma vez.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import posixpath
import re
import zipfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date

import asyncpg

from especialista_esocial.ingestao.extracao import nome_zip
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.xsd import (
    ErroXsd,
    EsquemaEvento,
    extrair_evento,
    extrair_tipos,
    meta_pacote,
)

logger = logging.getLogger(__name__)


@dataclass
class ResumoEsquemas:
    pacotes: int = 0
    eventos: int = 0
    estruturas_novas: int = 0
    erros: dict[str, str] = field(default_factory=dict)  # url → motivo


_PENDENTES_SQL = r"""
    SELECT o.id AS zip_id, o.url AS zip_url, COALESCE(o.titulo, '') AS titulo,
           vz.id AS zip_versao, vz.publicado_em, vz.caminho_original AS zip_original, o.primeira_captura,
           f.url AS item_url, vi.sha256, vi.caminho_original
    FROM fontes o
    JOIN documentos_versao vz ON vz.fonte_id = o.id AND vz.vigente
    JOIN fontes f ON f.origem_id = o.id
    JOIN documentos_versao vi ON vi.fonte_id = f.id AND vi.vigente
    WHERE f.url ~* '\.xsd$'
      AND EXISTS (SELECT 1 FROM fontes e WHERE e.origem_id = o.id AND e.url ~ '/evt[^/]*\.xsd$')
      AND NOT EXISTS (SELECT 1 FROM pacotes_xsd p WHERE p.fonte_id = o.id AND p.versao_id = vz.id)
    ORDER BY o.id, f.url
"""


def _md5_arvore(e: EsquemaEvento) -> str:
    dados = [e.evento, e.descricao, e.namespace, e.versao, [asdict(c) for c in e.campos]]
    return hashlib.md5(json.dumps(dados, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def data_dos_xsds(conteudo_zip: bytes, pasta: str) -> date | None:
    """Data do XSD mais recente da pasta, pelo carimbo de cada item dentro do ZIP."""
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo_zip)) as z:
            datas = [
                date(*info.date_time[:3])
                for info in z.infolist()
                if nome_zip(info).lower().endswith(".xsd")
                and posixpath.dirname(nome_zip(info)) == pasta
            ]
    except (zipfile.BadZipFile, ValueError):
        return None
    return max(datas, default=None)


def _producao(
    meta_data: date | None,
    publicado_em: str | None,
    primeira_captura,
    data_xsds: date | None = None,
) -> date | None:
    """Data de produção do pacote, da evidência mais forte para a mais fraca.

    1. Título do link ou nome do arquivo (`meta_pacote`).
    2. "Atualizado em" da página do arquivo. Republicar atualiza essa data: em 03/04/2017 o
       gov.br republicou juntos os pacotes 2.0, 2.1, 2.2 e 2.2.01, de 2015 a 2017. Por isso,
       se o XSD mais recente do ZIP é anterior, vale a data dele: o pacote não pode ser mais
       novo que o próprio conteúdo, mas pode ter sido publicado de novo depois.
    3. Data dos XSDs; por último, a primeira captura.
    """
    if meta_data:
        return meta_data
    pagina = None
    if publicado_em and (m := re.search(r"(\d{2})/(\d{2})/(\d{4})", publicado_em)):
        d, mes, a = (int(x) for x in m.groups())
        pagina = date(a, mes, d)
    if pagina and data_xsds and data_xsds < pagina:
        return data_xsds
    if pagina or data_xsds:
        return pagina or data_xsds
    return primeira_captura.date() if primeira_captura else None


async def _estrutura(conn: asyncpg.Connection, e: EsquemaEvento, resumo: ResumoEsquemas) -> int:
    md5 = _md5_arvore(e)
    existente = await conn.fetchval("SELECT id FROM estruturas WHERE md5 = $1", md5)
    if existente:
        return existente
    estrutura_id = await conn.fetchval(
        """INSERT INTO estruturas (md5, evento, descricao, namespace, versao_leiaute)
           VALUES ($1, $2, $3, $4, $5) RETURNING id""",
        md5,
        e.evento,
        e.descricao,
        e.namespace,
        e.versao,
    )
    await conn.executemany(
        """INSERT INTO campos (estrutura_id, ordem, caminho, nome, nivel, natureza, min_ocorr, max_ocorr,
               descricao, validacao, condicao, chave, regras, tipo_xsd, base, restricoes, valores, escolha)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16::text::jsonb,
                   $17::text::jsonb, $18)""",
        [
            (
                estrutura_id,
                i,
                c.caminho,
                c.nome,
                c.nivel,
                c.natureza,
                c.min_ocorr,
                c.max_ocorr,
                c.descricao,
                c.validacao,
                c.condicao,
                c.chave,
                c.regras,
                c.tipo_xsd,
                c.base,
                json.dumps(c.restricoes, ensure_ascii=False),
                json.dumps(c.valores, ensure_ascii=False),
                c.escolha,
            )
            for i, c in enumerate(e.campos)
        ],
    )
    resumo.estruturas_novas += 1
    return estrutura_id


async def _gravar_tipos(conn: asyncpg.Connection, sha: str, conteudo: bytes) -> None:
    if await conn.fetchval("SELECT EXISTS (SELECT 1 FROM tipos_simples WHERE tipos_sha = $1)", sha):
        return
    await conn.executemany(
        """INSERT INTO tipos_simples (tipos_sha, nome, descricao, validacao, base, restricoes, valores)
           VALUES ($1, $2, $3, $4, $5, $6::text::jsonb, $7::text::jsonb) ON CONFLICT DO NOTHING""",
        [
            (
                sha,
                t.nome,
                t.descricao,
                t.validacao,
                t.base,
                json.dumps(t.restricoes, ensure_ascii=False),
                json.dumps(t.valores, ensure_ascii=False),
            )
            for t in extrair_tipos(conteudo)
        ],
    )


async def atualizar_esquemas(pool: asyncpg.Pool, originais: PastaOriginais) -> ResumoEsquemas:
    resumo = ResumoEsquemas()
    linhas = await pool.fetch(_PENDENTES_SQL)
    por_zip: dict[int, list] = defaultdict(list)
    for linha in linhas:
        por_zip[linha["zip_id"]].append(linha)

    for zip_id, itens in por_zip.items():
        z = itens[0]
        pastas: dict[str, list] = defaultdict(list)
        for item in itens:
            interno = item["item_url"].split("!/", 1)[1]
            pastas[posixpath.dirname(interno)].append(item)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM pacotes_xsd WHERE fonte_id = $1", zip_id)
            for pasta, arquivos in pastas.items():
                await _gravar_pacote(conn, originais, z, pasta, arquivos, resumo)
    return resumo


def _data_do_zip(originais: PastaOriginais, z, pasta: str) -> date | None:
    try:
        return data_dos_xsds(originais.ler(z["zip_original"]), pasta)
    except (OSError, TypeError):  # original indisponível: fica a data da página
        return None


async def _gravar_pacote(
    conn, originais, z, pasta: str, arquivos: list, resumo: ResumoEsquemas
) -> None:
    conteudos: dict[str, tuple[str, bytes]] = {}  # nome → (sha, bytes)
    for a in arquivos:
        nome = posixpath.basename(a["item_url"].split("!/", 1)[1])
        try:
            conteudos[nome] = (a["sha256"], originais.ler(a["caminho_original"]))
        except (OSError, TypeError) as e:
            resumo.erros[a["item_url"]] = f"original indisponível: {e}"
    tipos = next(((s, b) for n, (s, b) in conteudos.items() if n.lower() == "tipos.xsd"), None)

    esquemas: list[tuple[str, EsquemaEvento]] = []
    for nome, (_, conteudo) in sorted(conteudos.items()):
        if not nome.startswith("evt"):
            continue
        try:
            esquemas.append((nome, extrair_evento(conteudo, tipos[1] if tipos else None, nome)))
        except ErroXsd as e:
            resumo.erros[f"{z['zip_url']}!/{posixpath.join(pasta, nome)}"] = str(e)
    if not esquemas:
        return

    meta = meta_pacote(z["titulo"], z["zip_url"])
    versoes = Counter(e.versao for _, e in esquemas if e.versao)
    versao = versoes.most_common(1)[0][0] if versoes else (meta.versao or "desconhecida")
    for _, e in esquemas:
        e.versao = e.versao or versao

    for sha, conteudo in conteudos.values():
        await conn.execute(
            "INSERT INTO xsd_arquivos (sha256, conteudo) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            sha,
            conteudo,
        )
    if tipos:
        await _gravar_tipos(conn, *tipos)

    pacote_id = await conn.fetchval(
        """INSERT INTO pacotes_xsd (fonte_id, pasta, versao_id, versao_leiaute, producao_em, nt_ano, nt_numero)
           VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id""",
        z["zip_id"],
        pasta,
        z["zip_versao"],
        versao,
        _producao(
            meta.producao_em,
            z["publicado_em"],
            z["primeira_captura"],
            _data_do_zip(originais, z, pasta),
        ),
        meta.nt[0] if meta.nt else None,
        meta.nt[1] if meta.nt else None,
    )
    await conn.executemany(
        "INSERT INTO pacote_arquivos (pacote_id, nome, sha256) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
        [(pacote_id, nome, sha) for nome, (sha, _) in conteudos.items()],
    )
    for nome, e in esquemas:
        estrutura_id = await _estrutura(conn, e, resumo)
        await conn.execute(
            """INSERT INTO pacote_eventos (pacote_id, evento, arquivo, estrutura_id)
               VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING""",
            pacote_id,
            e.evento,
            nome,
            estrutura_id,
        )
        resumo.eventos += 1
    resumo.pacotes += 1

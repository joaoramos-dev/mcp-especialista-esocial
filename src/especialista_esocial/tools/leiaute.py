"""Tools dos anexos do leiaute: regra e tabela (docs/arquitetura.md, F4)."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated

from fastmcp.exceptions import ToolError
from pydantic import Field

from especialista_esocial.core.esquemas import NaoEncontrado
from especialista_esocial.tools.esquemas import _Data, _parse_data, _Versao

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.leiaute import Anexo, BaseLeiaute, RegraInfo, TabelaInfo

LINHAS_POR_PARTE = 60
TEXTO_POR_PARTE = 6000
REGRAS_COMPLETAS = 5  # até quantas regras a listagem mostra com texto integral


def _anexo(a: Anexo) -> str:
    partes = [f"versão {a.versao_leiaute}"]
    if a.nt:
        partes.append(f"NT {a.nt_texto}")
    if a.rev:
        partes.append(f"rev. {a.rev_data:%d/%m/%Y}" if a.rev_data else "rev.")
    if a.beta:
        partes.append("beta")
    return f"Anexo de {a.tipo} · {' · '.join(partes)} · {a.formato.upper()} [{a.fonte_id}] {a.url}"


def _qtd(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto.casefold()) if not unicodedata.combining(c)
    )


def _regra(r: RegraInfo) -> list[str]:
    linhas = [r.nome]
    if r.eventos:
        linhas.append(f"Eventos: {', '.join(r.eventos)}")
    linhas.append(r.descricao)
    return linhas


def _resumo(texto: str, limite: int = 160) -> str:
    primeira = " ".join(texto.split())
    return primeira if len(primeira) <= limite else primeira[: limite - 1].rstrip() + "…"


def _paginar(itens: list, parte: int, por_parte: int) -> tuple[list, int, int]:
    total = max(1, -(-len(itens) // por_parte))
    parte = max(1, min(parte, total))
    return itens[(parte - 1) * por_parte : parte * por_parte], parte, total


def _tabela(
    anexo: Anexo, t: TabelaInfo, codigo: str | None, busca: str | None, parte: int, chamada: str
) -> str:
    linhas = [f"Tabela {t.numero} — {t.nome}", _anexo(anexo)]
    if t.colunas:
        linhas.append("Colunas: " + " | ".join(t.colunas))
    registros = t.linhas
    if codigo:
        alvo = codigo.strip()
        registros = [r for r in registros if any(str(c).strip() == alvo for c in r[:3])]
    if busca:
        termos = _sem_acento(busca).split()
        registros = [
            r for r in registros if all(x in _sem_acento(" ".join(map(str, r))) for x in termos)
        ]
    if not t.linhas and t.texto:
        # PDF cujas linhas não puderam ser separadas: texto integral em partes
        pedacos = [
            t.texto[i : i + TEXTO_POR_PARTE] for i in range(0, len(t.texto), TEXTO_POR_PARTE)
        ]
        pedaco, parte, total = _paginar(pedacos, parte, 1)
        linhas.append("")
        linhas.extend(pedaco)
    else:
        filtro = " e ".join(
            x for x in (f"código {codigo}" if codigo else "", f"'{busca}'" if busca else "") if x
        )
        if filtro and not registros:
            linhas.append("")
            linhas.append(
                f"Nenhuma linha com {filtro}. A tabela tem {_qtd(len(t.linhas), 'linha', 'linhas')}."
            )
            return "\n".join(linhas)
        pedaco, parte, total = _paginar(registros, parte, LINHAS_POR_PARTE)
        linhas.append("")
        rotulo = _qtd(len(registros), "linha", "linhas") + (f" com {filtro}" if filtro else "")
        linhas.append(rotulo + (f" — parte {parte} de {total}" if total > 1 else "") + ":")
        linhas.extend(" | ".join(str(c) for c in r) for r in pedaco)
        if anexo.formato == "pdf":
            linhas.append("")
            linhas.append("(Extraído do PDF: colunas de cada linha unidas no texto após o código.)")
    if parte < total:
        linhas.append("")
        linhas.append(f"→ {chamada}, parte={parte + 1}) para continuar")
    return "\n".join(linhas)


def register_leiaute(server: FastMCP, get_leiaute: Callable[[], BaseLeiaute]) -> None:
    @server.tool(annotations={"readOnlyHint": True})
    async def regra(
        nome: Annotated[
            str | None,
            Field(
                description="Nome da regra, ex.: 'REGRA_VALIDA_EMPREGADOR' ou 'VALIDA_EMPREGADOR'"
            ),
        ] = None,
        evento: Annotated[
            str | None, Field(description="Lista as regras aplicadas a um evento, ex.: 'S-1200'")
        ] = None,
        busca: Annotated[
            str | None,
            Field(description="Palavras que devem aparecer no nome ou no texto da regra"),
        ] = None,
        versao: _Versao = None,
        data: _Data = None,
    ) -> str:
        """Regras de validação do eSocial (Anexo II do leiaute): texto integral e eventos a que se aplicam.

        Com `nome`, mostra a regra. Com `evento` e/ou `busca`, lista as regras que casam.
        Sem nada, lista os nomes de todas as regras da versão. O anexo acompanha a versão e a data
        pedidas, como em evento().
        """
        base = get_leiaute()
        dt = _parse_data(data)
        try:
            if nome:
                anexo, r = await base.regra(nome, versao, dt)
                return "\n".join([_anexo(anexo), "", *_regra(r)])
            anexo, regras = await base.regras(evento, busca, versao, dt)
        except NaoEncontrado as e:
            raise ToolError(str(e)) from e
        filtro = " e ".join(x for x in (evento and f"do {evento}", busca and f"com '{busca}'") if x)
        if not regras:
            return f"{_anexo(anexo)}\n\nNenhuma regra {filtro or 'no anexo'}."
        linhas = [
            _anexo(anexo),
            "",
            f"{_qtd(len(regras), 'regra', 'regras')}{' ' + filtro if filtro else ''}:",
        ]
        if not filtro:
            linhas.extend(r.nome for r in regras)
        elif len(regras) <= REGRAS_COMPLETAS:
            for r in regras:
                linhas.append("")
                linhas.extend(_regra(r))
            return "\n".join(linhas)
        else:
            linhas.extend(f"{r.nome} — {_resumo(r.descricao)}" for r in regras)
        linhas.append("")
        linhas.append("→ regra('<nome>') para o texto integral")
        return "\n".join(linhas)

    @server.tool(annotations={"readOnlyHint": True})
    async def tabela(
        tabela: Annotated[
            str | None,
            Field(
                description="Número (ex.: '01', '21', 'Tabela 3') ou parte do nome (ex.: 'categorias', 'países'). "
                "Vazio lista as tabelas."
            ),
        ] = None,
        codigo: Annotated[
            str | None, Field(description="Mostra só a linha deste código, ex.: '101'")
        ] = None,
        busca: Annotated[
            str | None, Field(description="Mostra só as linhas que contêm estas palavras")
        ] = None,
        parte: Annotated[
            int, Field(description="Parte da listagem, quando a tabela é grande", ge=1)
        ] = 1,
        versao: _Versao = None,
        data: _Data = None,
    ) -> str:
        """Tabelas de domínio do eSocial (Anexo I do leiaute): categorias de trabalhador, naturezas de
        rubrica, motivos de afastamento, países, CBO etc., com código, descrição e vigência.

        O anexo acompanha a versão e a data pedidas, como em evento(). Para enumerações curtas do XSD
        (tpInsc, indRetif...), use dominio().
        """
        base = get_leiaute()
        dt = _parse_data(data)
        try:
            if not tabela:
                anexo, lista = await base.tabelas(versao, dt)
                linhas = [_anexo(anexo), "", f"{len(lista)} tabelas:"]
                linhas.extend(f"Tabela {n} — {nome}" for n, nome in lista)
                linhas.append("")
                linhas.append("→ tabela('<nº>') para o conteúdo; codigo= ou busca= para filtrar")
                return "\n".join(linhas)
            anexo, achadas = await base.tabela(tabela, versao, dt)
        except NaoEncontrado as e:
            raise ToolError(str(e)) from e
        if not achadas:
            raise ToolError(
                f"Nenhuma tabela '{tabela}' no anexo da versão {anexo.versao_leiaute}. "
                "Use tabela() sem argumentos para listar."
            )
        if len(achadas) > 1:
            linhas = [_anexo(anexo), "", f"{len(achadas)} tabelas com '{tabela}':"]
            linhas.extend(f"Tabela {t.numero} — {t.nome}" for t in achadas)
            return "\n".join(linhas)
        t = achadas[0]
        args = [f"'{t.numero}'"]
        args += [f"codigo='{codigo}'"] if codigo else []
        args += [f"busca='{busca}'"] if busca else []
        args += [f"versao='{versao}'"] if versao else []
        args += [f"data='{data}'"] if data else []
        return _tabela(anexo, t, codigo, busca, parte, f"tabela({', '.join(args)}")

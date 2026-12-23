"""Linha do tempo de campos e eventos ao longo de todos os pacotes XSD.

A cadeia é `BaseEsquemas.cadeia()`: um pacote por leiaute e data de produção (a publicação mais
recente, quando o gov.br republica), em ordem de leiaute e data. Cada pacote traz todos os eventos
da sua versão; um evento ausente num pacote é um evento que não existe naquele leiaute. Pacotes seguidos com a mesma estrutura de um
evento (republicações) não geram marco.

Calculada na leitura: as estruturas são deduplicadas por hash, então percorrer a cadeia toda custa
uma consulta por estrutura distinta, sem tabela derivada para manter em dia.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import asyncpg

from especialista_esocial.core.esquemas import (
    BaseEsquemas,
    CampoInfo,
    NaoEncontrado,
    Pacote,
    _json,
    normalizar_evento,
)
from especialista_esocial.core.mudancas import ComparacaoCampos, comparar_campos

_CAMPOS_SQL = """
    SELECT estrutura_id, caminho, nome, nivel, natureza, min_ocorr, max_ocorr, descricao, validacao,
           condicao, chave, regras, tipo_xsd, base, restricoes, valores, escolha
    FROM campos WHERE lower(nome) = lower($1) ORDER BY estrutura_id, ordem
"""


@dataclass
class Marco:
    pacote: Pacote
    o_que: str  # entrou | mudou | movido | saiu | evento retirado
    caminho: str  # caminho depois do marco (ou o que saiu)
    de: str = ""  # caminho anterior, quando movido
    mudancas: list[tuple[str, str, str]] = field(default_factory=list)


@dataclass
class LinhaCampo:
    """Um mesmo campo ao longo da cadeia, seguindo-o quando muda de grupo."""

    evento: str
    marcos: list[Marco]
    existe: bool  # existe no último pacote da cadeia
    ultimo: Pacote  # último pacote em que existe

    @property
    def caminho(self) -> str:
        return self.marcos[-1].caminho

    def assinatura(self) -> tuple:
        """Linhas com a mesma história em eventos diferentes são agrupadas na resposta."""
        return tuple(
            (m.pacote.id, m.o_que, m.de and m.caminho, tuple(m.mudancas)) for m in self.marcos
        ) + (self.existe, self.ultimo.id)


@dataclass
class MarcoEvento:
    pacote: Pacote
    o_que: str  # entrou | mudou | saiu | voltou
    comparacao: ComparacaoCampos | None = None
    descricao: tuple[str, str] | None = None  # (antes, depois) se a descrição do evento mudou


@dataclass
class LinhaEvento:
    evento: str
    descricao: str
    marcos: list[MarcoEvento]
    pacotes: int  # pacotes em que o evento existe


def _campo(r: asyncpg.Record, evento: str) -> CampoInfo:
    d = dict(r)
    d.pop("estrutura_id")
    return CampoInfo(
        **{**d, "regras": list(d["regras"]), "restricoes": _json(d["restricoes"]), "valores": _json(d["valores"])},
        evento=evento,
    )


class BaseLinhaDoTempo:
    def __init__(self, pool: asyncpg.Pool, esquemas: BaseEsquemas) -> None:
        self.pool = pool
        self.esquemas = esquemas

    async def _cadeia(self) -> tuple[list[Pacote], dict[int, dict[str, int]]]:
        pacotes = await self.esquemas.cadeia()
        estruturas: dict[int, dict[str, int]] = {p.id: {} for p in pacotes}
        for r in await self.pool.fetch("SELECT pacote_id, evento, estrutura_id FROM pacote_eventos"):
            estruturas.setdefault(r["pacote_id"], {})[r["evento"]] = r["estrutura_id"]
        return pacotes, estruturas

    # --- campo ---------------------------------------------------------------

    async def campo(self, nome: str, evento: str | None = None) -> list[LinhaCampo]:
        """Linha do tempo de cada ocorrência do campo (por evento e caminho), em toda a cadeia."""
        nome = nome.strip().lstrip("@").split("/")[-1]
        codigo = normalizar_evento(evento) if evento else None
        por_estrutura: dict[int, list[asyncpg.Record]] = {}
        for r in await self.pool.fetch(_CAMPOS_SQL, nome):
            por_estrutura.setdefault(r["estrutura_id"], []).append(r)
        if not por_estrutura:
            return []
        pacotes, estruturas = await self._cadeia()
        eventos = sorted(
            {
                e
                for mapa in estruturas.values()
                for e, est in mapa.items()
                if est in por_estrutura and (codigo is None or e == codigo)
            }
        )
        linhas: list[LinhaCampo] = []
        for e in eventos:
            linhas.extend(self._linhas_do_evento(e, pacotes, estruturas, por_estrutura))
        return linhas

    @staticmethod
    def _linhas_do_evento(
        evento: str,
        pacotes: list[Pacote],
        estruturas: dict[int, dict[str, int]],
        por_estrutura: dict[int, list[asyncpg.Record]],
    ) -> list[LinhaCampo]:
        abertas: dict[str, LinhaCampo] = {}  # caminho atual → linha
        fechadas: list[LinhaCampo] = []
        anterior: dict[str, CampoInfo] = {}
        est_anterior: int | None = None
        ultimo_com_evento: Pacote | None = None
        for p in pacotes:
            est = estruturas.get(p.id, {}).get(evento)
            if est is None:
                if ultimo_com_evento is not None and abertas:
                    # o evento deixou de existir neste leiaute: as linhas abertas terminam aqui
                    for linha in abertas.values():
                        linha.marcos.append(Marco(p, "evento retirado", linha.caminho))
                        linha.existe = False
                        fechadas.append(linha)
                    abertas, anterior, est_anterior = {}, {}, None
                continue
            ultimo_com_evento = p
            if est == est_anterior:
                for linha in abertas.values():
                    linha.ultimo = p
                continue
            atual = {r["caminho"]: _campo(r, evento) for r in por_estrutura.get(est, [])}
            comp = comparar_campos(list(anterior.values()), list(atual.values()))
            for c in comp.removidos:
                linha = abertas.pop(c.caminho)
                linha.marcos.append(Marco(p, "saiu", c.caminho))
                linha.existe = False
                fechadas.append(linha)
            for mv in comp.movidos:
                linha = abertas.pop(mv.de)
                linha.marcos.append(Marco(p, "movido", mv.para, mv.de, mv.mudancas))
                abertas[mv.para] = linha
            for c in comp.adicionados:
                abertas[c.caminho] = LinhaCampo(evento, [Marco(p, "entrou", c.caminho)], True, p)
            for mc in comp.alterados:
                abertas[mc.caminho].marcos.append(Marco(p, "mudou", mc.caminho, mudancas=mc.mudancas))
            for linha in abertas.values():
                linha.ultimo = p
            anterior, est_anterior = atual, est
        return sorted(
            fechadas + list(abertas.values()),
            key=lambda linha: (linha.marcos[0].caminho, linha.marcos[0].pacote.id),
        )

    # --- evento --------------------------------------------------------------

    async def evento(self, codigo: str) -> LinhaEvento:
        evento = normalizar_evento(codigo)
        pacotes, estruturas = await self._cadeia()
        presentes = [p for p in pacotes if evento in estruturas.get(p.id, {})]
        if not presentes:
            raise NaoEncontrado(
                f"Evento '{codigo}' não existe em nenhum pacote da base. Use evento() sem código para listar."
            )
        descricoes = {
            r["id"]: r["descricao"]
            for r in await self.pool.fetch(
                "SELECT id, descricao FROM estruturas WHERE id = ANY($1)",
                list({estruturas[p.id][evento] for p in presentes}),
            )
        }
        campos: dict[int, list[CampoInfo]] = {}
        marcos: list[MarcoEvento] = []
        est_anterior: int | None = None
        existia = False
        for p in pacotes:
            est = estruturas.get(p.id, {}).get(evento)
            if est is None:
                if existia:
                    marcos.append(MarcoEvento(p, "saiu"))
                    existia = False
                continue
            if not existia:
                marcos.append(MarcoEvento(p, "voltou" if marcos else "entrou"))
                existia = True
                if est_anterior is None:
                    est_anterior = est
                    continue
            if est == est_anterior:
                continue
            for e in (est_anterior, est):
                if e not in campos:
                    campos[e] = await self.esquemas._campos(e, evento)
            comp = comparar_campos(campos[est_anterior], campos[est])
            mudou_desc = descricoes[est_anterior] != descricoes[est]
            if not comp.vazia or mudou_desc:
                marcos.append(
                    MarcoEvento(
                        p,
                        "mudou",
                        comp,
                        (descricoes[est_anterior], descricoes[est]) if mudou_desc else None,
                    )
                )
            est_anterior = est
        return LinhaEvento(evento, descricoes[estruturas[presentes[-1].id][evento]], marcos, len(presentes))


__all__ = ["BaseLinhaDoTempo", "LinhaCampo", "LinhaEvento", "Marco", "MarcoEvento"]

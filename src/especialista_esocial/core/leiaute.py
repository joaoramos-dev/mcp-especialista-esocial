"""Leitura dos anexos do leiaute (F4): regras de validação, tabelas de domínio e relações entre eventos.

O anexo usado acompanha o pacote XSD escolhido por `BaseEsquemas.pacote` (versão e data): mesma
versão do leiaute, a NT mais recente que não passe da NT do pacote, revisões depois do original e
HTML antes de PDF. Assim regra, tabela e estrutura do XML vêm sempre da mesma "foto" da norma.

Relações entre eventos e tabelas usadas por campo não vêm de um anexo: são derivadas dos campos
do XSD, que citam campos de outros eventos ("(1000_infoEmpregador_..._classTrib)") e tabelas
("conforme Tabela 05").
"""

from __future__ import annotations

import re
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import date

import asyncpg

from especialista_esocial.core.esquemas import (
    BaseEsquemas,
    FichaEvento,
    NaoEncontrado,
    Pacote,
    _json,
    normalizar_evento,
)
from especialista_esocial.ingestao.xsd import ordem_versao


@dataclass(frozen=True)
class Anexo:
    id: int
    tipo: str  # regras | tabelas
    formato: str  # html | pdf
    versao_leiaute: str
    nt: tuple[int, int] | None
    rev: int
    rev_data: date | None
    beta: bool
    titulo: str
    url: str
    fonte_id: int

    @property
    def nt_texto(self) -> str | None:
        return f"{self.nt[1]:02d}/{self.nt[0]}" if self.nt else None

    def chave(self) -> tuple:
        return (
            self.nt or (0, 0),
            self.rev,
            self.rev_data or date.min,
            not self.beta,
            self.formato == "html",
        )


@dataclass
class RegraInfo:
    nome: str
    descricao: str
    eventos: list[str]


@dataclass
class TabelaInfo:
    numero: str
    nome: str
    colunas: list[str]
    linhas: list[list[str]]
    texto: str
    formato: str


@dataclass
class ContextoEvento:
    """O que o leiaute acrescenta à ficha estruturada de um evento."""

    usa: dict[str, list[str]] = field(default_factory=dict)  # evento citado → campos que o citam
    usado_por: dict[str, list[str]] = field(default_factory=dict)  # evento que cita este → campos
    tabelas: list[tuple[str, str | None, list[str]]] = field(
        default_factory=list
    )  # (nº, nome, campos)
    regras_sem_descricao: list[str] = field(default_factory=list)
    anexo_regras: Anexo | None = None
    anexo_tabelas: Anexo | None = None


_REFERENCIAS_SQL = r"""
    SELECT pe.evento AS origem, 'S-' || m[1] AS destino, c.nome
    FROM pacote_eventos pe
    JOIN campos c ON c.estrutura_id = pe.estrutura_id
    CROSS JOIN LATERAL regexp_matches(
        concat_ws(' ', c.validacao, c.condicao, c.descricao), '\((\d{4})_[A-Za-z]', 'g') m
    WHERE pe.pacote_id = $1
"""

_TABELAS_SQL = r"""
    SELECT pe.evento, lpad(m[1], 2, '0') AS numero, c.nome
    FROM pacote_eventos pe
    JOIN campos c ON c.estrutura_id = pe.estrutura_id
    CROSS JOIN LATERAL regexp_matches(concat_ws(' ', c.descricao, c.validacao), 'Tabela (\d{1,2})\M', 'g') m
    WHERE pe.pacote_id = $1
"""


def _unicos(itens) -> list[str]:
    return list(dict.fromkeys(itens))


def _palavras(texto: str) -> list[str]:
    return [p for p in re.split(r"\s+", texto.strip()) if p]


class BaseLeiaute:
    def __init__(self, pool: asyncpg.Pool, esquemas: BaseEsquemas) -> None:
        self.pool = pool
        self.esquemas = esquemas
        self._derivados: OrderedDict[int, tuple[list, list]] = (
            OrderedDict()
        )  # pacote → (refs, tabelas)

    # --- escolha do anexo --------------------------------------------------

    async def _pacote(self, versao: str | None, data: date | None) -> Pacote | None:
        try:
            return await self.esquemas.pacote(versao, data)
        except NaoEncontrado:
            return None  # versão sem XSD na base: usa o anexo mais recente da versão

    async def _anexos(self, tipo: str, versao: str | None) -> list[Anexo]:
        rows = await self.pool.fetch(
            """SELECT d.id, d.tipo, d.formato, d.versao_leiaute, d.nt_ano, d.nt_numero, d.rev, d.rev_data,
                      d.beta, COALESCE(f.titulo, f.url) AS titulo, f.url, f.id AS fonte_id
               FROM leiaute_docs d JOIN fontes f ON f.id = d.fonte_id
               WHERE d.tipo = $1 AND d.erro IS NULL AND d.versao_leiaute IS NOT NULL AND f.status = 'ativo'
                 AND ($2::text IS NULL OR upper(d.versao_leiaute) = upper($2))""",
            tipo,
            versao,
        )
        return [
            Anexo(
                r["id"],
                r["tipo"],
                r["formato"],
                r["versao_leiaute"],
                (r["nt_ano"], r["nt_numero"]) if r["nt_ano"] else None,
                r["rev"],
                r["rev_data"],
                r["beta"],
                r["titulo"],
                r["url"],
                r["fonte_id"],
            )
            for r in rows
        ]

    async def versoes(self, tipo: str) -> list[str]:
        return sorted({a.versao_leiaute for a in await self._anexos(tipo, None)}, key=ordem_versao)

    async def anexo(
        self, tipo: str, versao: str | None = None, data: date | None = None
    ) -> tuple[Anexo, Pacote | None]:
        pacote = await self._pacote(versao, data)
        return await self.anexo_do_pacote(tipo, pacote, versao), pacote

    async def anexo_do_pacote(
        self, tipo: str, pacote: Pacote | None, versao: str | None = None, formato: str | None = None
    ) -> Anexo:
        """Anexo da mesma versão do pacote, até a NT dele (sem pacote: o mais recente da versão).

        `formato` ('html' ou 'pdf') restringe a esse formato quando há algum nele.
        """
        alvo = pacote.versao_leiaute if pacote else versao
        anexos = await self._anexos(tipo, alvo)
        if not anexos and alvo is None:
            raise NaoEncontrado(f"Não há anexos de {tipo} na base (rode a ingestão).")
        if not anexos:
            existentes = ", ".join(await self.versoes(tipo)) or "nenhuma (rode a ingestão)"
            raise NaoEncontrado(
                f"Não há anexo de {tipo} da versão {alvo}. Versões com anexo: {existentes}."
            )
        if alvo is None:
            maior = max((a.versao_leiaute for a in anexos), key=ordem_versao)
            anexos = [a for a in anexos if a.versao_leiaute == maior]
        limite = None
        if pacote and pacote.nt:
            numero, ano = (int(x) for x in pacote.nt.split("/"))
            limite = (ano, numero)
        candidatos = [a for a in anexos if limite is None or (a.nt or (0, 0)) <= limite] or anexos
        if formato:
            candidatos = [a for a in candidatos if a.formato == formato] or candidatos
        return max(candidatos, key=Anexo.chave)

    # --- regras ------------------------------------------------------------

    async def _eventos_da_regra_no_xsd(
        self, pacote: Pacote | None, anexo: Anexo, nome: str
    ) -> list[str]:
        if pacote is None or pacote.versao_leiaute != anexo.versao_leiaute:
            return []
        rows = await self.pool.fetch(
            """SELECT DISTINCT pe.evento FROM pacote_eventos pe JOIN campos c ON c.estrutura_id = pe.estrutura_id
               WHERE pe.pacote_id = $1 AND $2 = ANY(c.regras)""",
            pacote.id,
            nome,
        )
        return [r["evento"] for r in rows]

    async def regra(
        self, nome: str, versao: str | None = None, data: date | None = None
    ) -> tuple[Anexo, RegraInfo]:
        anexo, pacote = await self.anexo("regras", versao, data)
        alvo = nome.strip().upper()
        if not alvo.startswith("REGRA_"):
            alvo = "REGRA_" + alvo
        row = await self.pool.fetchrow(
            "SELECT nome, descricao, eventos FROM regras WHERE leiaute_id = $1 AND nome = $2",
            anexo.id,
            alvo,
        )
        if row is None:
            parecidas = await self.pool.fetch(
                """SELECT nome FROM regras WHERE leiaute_id = $1
                   AND (nome ILIKE '%' || $2 || '%' OR similarity(nome, $3) > 0.4)
                   ORDER BY similarity(nome, $3) DESC LIMIT 8""",
                anexo.id,
                nome.strip().upper().removeprefix("REGRA_"),
                alvo,
            )
            dica = f" Parecidas: {', '.join(r['nome'] for r in parecidas)}." if parecidas else ""
            raise NaoEncontrado(
                f"{alvo} não está no anexo de regras da versão {anexo.versao_leiaute}"
                f"{f' (NT {anexo.nt_texto})' if anexo.nt else ''}.{dica}"
            )
        eventos = sorted(
            set(row["eventos"]) | set(await self._eventos_da_regra_no_xsd(pacote, anexo, alvo))
        )
        return anexo, RegraInfo(row["nome"], row["descricao"], eventos)

    async def regras(
        self,
        evento: str | None = None,
        busca: str | None = None,
        versao: str | None = None,
        data: date | None = None,
    ) -> tuple[Anexo, list[RegraInfo]]:
        """Regras do anexo; com `evento`, as citadas no XSD do evento ou ligadas a ele no anexo."""
        anexo, pacote = await self.anexo("regras", versao, data)
        condicoes, params = ["leiaute_id = $1"], [anexo.id]
        if evento:
            codigo = normalizar_evento(evento)
            nomes: list[str] = []
            if pacote and pacote.versao_leiaute == anexo.versao_leiaute:
                rows = await self.pool.fetch(
                    """SELECT DISTINCT unnest(c.regras) AS nome FROM pacote_eventos pe
                       JOIN campos c ON c.estrutura_id = pe.estrutura_id
                       WHERE pe.pacote_id = $1 AND pe.evento = $2""",
                    pacote.id,
                    codigo,
                )
                nomes = [r["nome"] for r in rows]
            params += [nomes, codigo]
            condicoes.append(f"(nome = ANY(${len(params) - 1}) OR ${len(params)} = ANY(eventos))")
        for palavra in _palavras(busca or ""):
            params.append(palavra)
            condicoes.append(
                f"(nome ILIKE '%' || ${len(params)} || '%' OR descricao ILIKE '%' || ${len(params)} || '%')"
            )
        rows = await self.pool.fetch(
            f"SELECT nome, descricao, eventos FROM regras WHERE {' AND '.join(condicoes)} ORDER BY nome",
            *params,
        )
        return anexo, [RegraInfo(r["nome"], r["descricao"], list(r["eventos"])) for r in rows]

    # --- tabelas -----------------------------------------------------------

    async def tabelas(
        self, versao: str | None = None, data: date | None = None
    ) -> tuple[Anexo, list[tuple[str, str]]]:
        anexo, _ = await self.anexo("tabelas", versao, data)
        rows = await self.pool.fetch(
            "SELECT numero, nome FROM tabelas WHERE leiaute_id = $1 ORDER BY numero", anexo.id
        )
        return anexo, [(r["numero"], r["nome"]) for r in rows]

    async def tabela(
        self, ref: str, versao: str | None = None, data: date | None = None
    ) -> tuple[Anexo, list[TabelaInfo]]:
        """Por número ("01", "Tabela 1") ou por parte do nome ("categorias", "países")."""
        anexo, _ = await self.anexo("tabelas", versao, data)
        sql = "SELECT numero, nome, colunas, linhas, texto FROM tabelas WHERE leiaute_id = $1"
        if m := re.fullmatch(r"(?:tabela\s*)?(\d{1,2})", ref.strip(), re.I):
            rows = await self.pool.fetch(
                sql + " AND numero = $2", anexo.id, f"{int(m.group(1)):02d}"
            )
        else:
            palavras = _palavras(ref) or [ref]
            filtros = " AND ".join(
                f"nome ILIKE '%' || ${i + 2} || '%'" for i in range(len(palavras))
            )
            rows = await self.pool.fetch(
                f"{sql} AND {filtros} ORDER BY numero", anexo.id, *palavras
            )
        return anexo, [
            TabelaInfo(
                r["numero"],
                r["nome"],
                list(r["colunas"]),
                _json(r["linhas"]),
                r["texto"],
                anexo.formato,
            )
            for r in rows
        ]

    # --- contexto de um evento ---------------------------------------------

    async def _derivados_do_pacote(self, pacote: Pacote) -> tuple[list, list]:
        if pacote.id in self._derivados:
            self._derivados.move_to_end(pacote.id)
            return self._derivados[pacote.id]
        refs = [tuple(r) for r in await self.pool.fetch(_REFERENCIAS_SQL, pacote.id)]
        tabs = [tuple(r) for r in await self.pool.fetch(_TABELAS_SQL, pacote.id)]
        self._derivados[pacote.id] = (refs, tabs)
        if len(self._derivados) > 16:
            self._derivados.popitem(last=False)
        return refs, tabs

    async def contexto(self, ficha: FichaEvento, data: date | None = None) -> ContextoEvento:
        ctx = ContextoEvento()
        refs, tabs = await self._derivados_do_pacote(ficha.pacote)
        usa, usado_por = defaultdict(list), defaultdict(list)
        for origem, destino, campo in refs:
            if origem == destino:
                continue
            if origem == ficha.evento:
                usa[destino].append(campo)
            elif destino == ficha.evento:
                usado_por[origem].append(campo)
        ctx.usa = {e: _unicos(c) for e, c in sorted(usa.items())}
        ctx.usado_por = {e: _unicos(c) for e, c in sorted(usado_por.items())}

        por_tabela = defaultdict(list)
        for evento, numero, campo in tabs:
            if evento == ficha.evento:
                por_tabela[numero].append(campo)
        nomes: dict[str, str] = {}
        try:
            ctx.anexo_tabelas, _ = await self.anexo("tabelas", ficha.pacote.versao_leiaute, data)
            rows = await self.pool.fetch(
                "SELECT numero, nome FROM tabelas WHERE leiaute_id = $1", ctx.anexo_tabelas.id
            )
            nomes = {r["numero"]: r["nome"] for r in rows}
        except NaoEncontrado:
            pass
        ctx.tabelas = [(n, nomes.get(n), _unicos(c)) for n, c in sorted(por_tabela.items())]

        citadas = _unicos(r for c in ficha.campos for r in c.regras)
        if citadas:
            try:
                ctx.anexo_regras, _ = await self.anexo("regras", ficha.pacote.versao_leiaute, data)
                rows = await self.pool.fetch(
                    "SELECT nome FROM regras WHERE leiaute_id = $1 AND nome = ANY($2)",
                    ctx.anexo_regras.id,
                    citadas,
                )
                descritas = {r["nome"] for r in rows}
                ctx.regras_sem_descricao = [r for r in citadas if r not in descritas]
            except NaoEncontrado:
                pass
        return ctx

    async def resumo(self) -> dict[str, dict[str, int]]:
        """Anexos estruturados por tipo e versão (para status_base)."""
        rows = await self.pool.fetch(
            """SELECT d.tipo, d.versao_leiaute, count(*) AS n FROM leiaute_docs d
               JOIN fontes f ON f.id = d.fonte_id
               WHERE d.erro IS NULL AND d.versao_leiaute IS NOT NULL AND f.status = 'ativo'
               GROUP BY 1, 2"""
        )
        saida: dict[str, dict[str, int]] = defaultdict(dict)
        for r in rows:
            saida[r["tipo"]][r["versao_leiaute"]] = r["n"]
        return {
            t: dict(sorted(v.items(), key=lambda kv: ordem_versao(kv[0]))) for t, v in saida.items()
        }

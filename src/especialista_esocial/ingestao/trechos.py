"""Seções → trechos pesquisáveis (docs/arquitetura.md, Q11).

Respeita a estrutura: cada seção é dividida em subseções por títulos numerados
(`3.2.1 Título`) e depois em blocos de até `max_chars`, quebrando em parágrafo,
linha ou espaço, nessa ordem. O título da (sub)seção acompanha cada trecho.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from especialista_esocial.ingestao.extracao import Secao

MAX_CHARS = 1500
SOBREPOSICAO = 200

# "3.2.1 Título", "4. Objetivo", "12.3 - Regras" (até 4 níveis, título começando em maiúscula)
_TITULO_NUMERADO = re.compile(
    r"^(\d{1,2}(?:\.\d{1,3}){0,3})\.?\s*[-–]?\s+([A-ZÁÂÃÉÊÍÓÔÕÚÇ].{2,120})$"
)


@dataclass(frozen=True)
class Trecho:
    secao: str
    texto: str


def _subsecoes(secao: Secao) -> list[tuple[str, str]]:
    partes: list[tuple[str, list[str]]] = [(secao.titulo, [])]
    for linha in secao.texto.split("\n"):
        m = _TITULO_NUMERADO.match(linha.strip())
        if m and len(linha) <= 130:
            titulo = f"{secao.titulo} › {linha.strip()}" if secao.titulo else linha.strip()
            partes.append((titulo, [linha]))
        else:
            partes[-1][1].append(linha)
    return [(t, "\n".join(ls).strip()) for t, ls in partes if "\n".join(ls).strip()]


def _juntar(pedacos: list[str], sep: str, max_chars: int, sobreposicao: int) -> list[str]:
    """Junta pedaços (cada um ≤ max_chars) em blocos ≤ max_chars, repetindo o fim do anterior."""
    blocos: list[str] = []
    atual = ""
    for p in pedacos:
        candidato = f"{atual}{sep}{p}" if atual else p
        if len(candidato) <= max_chars:
            atual = candidato
            continue
        blocos.append(atual)
        cauda = atual[-sobreposicao:] if sobreposicao else ""
        corte = cauda.find(sep)
        cauda = cauda[corte + len(sep) :] if corte >= 0 else ""
        atual = f"{cauda}{sep}{p}" if cauda and len(cauda) + len(sep) + len(p) <= max_chars else p
    if atual:
        blocos.append(atual)
    return blocos


def _cortar(
    texto: str, max_chars: int, sobreposicao: int, seps: tuple[str, ...] = ("\n\n", "\n", " ")
) -> list[str]:
    """Divide em blocos ≤ max_chars, preferindo parágrafo > linha > espaço > corte fixo."""
    if len(texto) <= max_chars:
        return [texto]
    for i, sep in enumerate(seps):
        if sep in texto:
            pedacos: list[str] = []
            for p in texto.split(sep):
                pedacos.extend(
                    _cortar(p, max_chars, sobreposicao, seps[i + 1 :])
                    if len(p) > max_chars
                    else [p]
                )
            return _juntar(pedacos, sep, max_chars, sobreposicao)
    passo = max(max_chars - sobreposicao, 1)
    return [texto[i : i + max_chars] for i in range(0, len(texto), passo)]


def dividir(
    secoes: list[Secao], max_chars: int = MAX_CHARS, sobreposicao: int = SOBREPOSICAO
) -> list[Trecho]:
    trechos = []
    for secao in secoes:
        for titulo, texto in _subsecoes(secao):
            for bloco in _cortar(texto, max_chars, sobreposicao):
                bloco = bloco.strip()
                if bloco:
                    trechos.append(Trecho(titulo, bloco))
    return trechos

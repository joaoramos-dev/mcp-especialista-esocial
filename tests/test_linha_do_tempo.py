"""Linha do tempo: peças puras (campo movido, republicação de pacote, cadeia), sem banco.

A linha do tempo contra um banco de verdade, pela interface MCP, está em test_mudancas.py.
"""

from __future__ import annotations

from datetime import date

from especialista_esocial.core.esquemas import BaseEsquemas, CampoInfo, Pacote, sufixo_publicacao
from especialista_esocial.core.mudancas import comparar_campos


def _c(caminho: str, **kw) -> CampoInfo:
    base = dict(
        nome=caminho.rsplit("/", 1)[-1], nivel=caminho.count("/"), natureza="elemento", min_ocorr=1,
        max_ocorr="1", descricao="", validacao="", condicao="", chave="", regras=[], tipo_xsd=None,
        base="string", restricoes={}, valores=[], escolha=False,
    )
    return CampoInfo(caminho=caminho, **{**base, **kw})


def test_campo_que_muda_de_grupo_e_movido_nao_saida_e_entrada():
    antes = [_c("evt/aso"), _c("evt/aso/dtAso"), _c("evt/aso/medico")]
    depois = [_c("evt/exame"), _c("evt/exame/aso"), _c("evt/exame/aso/dtAso", min_ocorr=0), _c("evt/aso/medico")]
    r = comparar_campos(antes, depois)
    assert [c.caminho for c in r.adicionados] == ["evt/exame"]
    assert r.removidos == []
    assert [(m.de, m.para) for m in r.movidos] == [
        ("evt/aso", "evt/exame/aso"),
        ("evt/aso/dtAso", "evt/exame/aso/dtAso"),
    ]
    assert r.movidos[1].mudancas == [("ocorrência", "1", "0-1")]


def test_nome_repetido_nao_vira_movido_porque_nao_ha_como_parear():
    antes = [_c("evt/a/nrInsc"), _c("evt/b/nrInsc")]
    depois = [_c("evt/c/nrInsc"), _c("evt/d/nrInsc")]
    r = comparar_campos(antes, depois)
    assert r.movidos == []
    assert len(r.removidos) == 2 and len(r.adicionados) == 2


def test_campo_renomeado_e_saida_mais_entrada():
    r = comparar_campos([_c("evt/trabTemp")], [_c("evt/trabTemporario")])
    assert r.movidos == [] and [c.nome for c in r.removidos] == ["trabTemp"]


def test_sufixo_de_republicacao():
    base = "https://www.gov.br/esocial/pt-br/documentacao-tecnica/manuais/2026-12-14_esquemas_xsd_v_s_01_03_00"
    assert sufixo_publicacao(f"{base}.zip") == ()
    assert sufixo_publicacao(f"{base}-1.zip") == (1,)
    assert sufixo_publicacao(f"{base}-1-1.zip") == (1, 1)
    assert sufixo_publicacao(f"{base}-2.zip") == (2,)
    assert sorted([(2,), (), (1, 1), (1,)]) == [(), (1,), (1, 1), (2,)]
    # datas e versões no nome não são sufixo
    assert sufixo_publicacao("https://x/esquemas-xsd-v2-5-20-12-2018.zip") == ()
    assert sufixo_publicacao("https://x/novos-esquemas-xsd-v2-4-02.zip") == ()


class _Esquemas(BaseEsquemas):
    def __init__(self, pacotes: list[Pacote]) -> None:
        self._lista = pacotes

    async def _pacotes(self, versao):
        return self._lista


def _p(id_: int, versao: str, producao: date, nt: str | None, arquivo: str) -> Pacote:
    return Pacote(id_, versao, producao, nt, arquivo, f"https://x/{arquivo}")


async def test_cadeia_fica_com_a_publicacao_mais_recente_e_ordena_por_data():
    pacotes = [
        _p(1, "S-1.3", date(2026, 12, 14), "07/2026", "2026-12-14_xsd_00.zip"),  # publicada antes
        _p(2, "S-1.3", date(2026, 12, 14), "08/2026", "2026-12-14_xsd_00-2.zip"),  # republicada
        _p(3, "S-1.3", date(2026, 12, 1), "08/2026", "2026-12-01_xsd_00.zip"),
        _p(4, "S-1.3", date(2026, 7, 1), None, "2026-07-01_xsd_00.zip"),  # sem NT no título
        _p(5, "S-1.3", date(2024, 12, 2), "01/2024", "2024-12-02_xsd_00.zip"),
        _p(6, "2.5", date(2021, 8, 31), "22/2021", "xsd_v02_05_00_nt22.zip"),  # leiaute anterior
        _p(7, "S-1.0", date(2020, 11, 11), None, "xsd_v_s_01_00_00.zip"),
    ]
    cadeia = await _Esquemas(pacotes).cadeia()
    assert [p.id for p in cadeia] == [6, 7, 5, 4, 3, 2]

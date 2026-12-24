"""Extrator estruturado de XSD (F3), contra o pacote real S-1.3 da fixture."""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import Path

import pytest

from especialista_esocial.ingestao.xsd import (
    ErroXsd,
    extrair_evento,
    extrair_tipos,
    meta_pacote,
    ordem_versao,
    versao_do_namespace,
)

PACOTE = Path(__file__).parent / "fixtures" / "govbr" / "2025-11-24_esquemas_xsd_v_s_01_03_00.zip"


@pytest.fixture(scope="module")
def pacote():
    return zipfile.ZipFile(PACOTE)


def _evento(pacote, nome):
    return extrair_evento(pacote.read(nome), pacote.read("tipos.xsd"), nome)


def _campo(esquema, caminho):
    return next(c for c in esquema.campos if c.caminho == caminho)


def test_todos_os_eventos_do_pacote(pacote):
    eventos = [n for n in pacote.namelist() if n.startswith("evt")]
    esquemas = [_evento(pacote, n) for n in eventos]
    assert len(esquemas) == 50
    assert {e.versao for e in esquemas} == {"S-1.3"}
    assert len({e.evento for e in esquemas}) == 50


def test_s1200_identificacao(pacote):
    e = _evento(pacote, "evtRemun.xsd")
    assert e.evento == "S-1200"
    assert e.descricao.startswith("Remuneração de Trabalhador vinculado ao Regime Geral")
    assert e.namespace.endswith("/evtRemun/v_S_01_03_00")


def test_grupo_de_tipo_nomeado_no_tipos_xsd_e_expandido(pacote):
    e = _evento(pacote, "evtRemun.xsd")
    ide = _campo(e, "evtRemun/ideEvento")
    assert (ide.natureza, ide.tipo_xsd) == ("grupo", "T_ideEvento_folha")
    indretif = _campo(e, "evtRemun/ideEvento/indRetif")
    assert indretif.valores == [("1", "Original"), ("2", "Retificação")]
    assert indretif.base == "byte"
    assert _campo(e, "evtRemun/ideEvento/nrRecibo").min_ocorr == 0


def test_cadeia_de_restricoes_e_validacao(pacote):
    e = _evento(pacote, "evtRemun.xsd")
    vr = _campo(e, "evtRemun/dmDev/infoPerApur/ideEstabLot/remunPerApur/itensRemun/vrRubr")
    assert vr.base == "decimal"
    assert vr.restricoes["decimais"] == "2" and vr.restricoes["digitos"] == "14"
    assert vr.validacao == "Deve ser maior que 0 (zero)."


def test_grupos_anonimos_regras_condicao_e_ocorrencias(pacote):
    e = _evento(pacote, "evtRemun.xsd")
    raiz = _campo(e, "evtRemun")
    assert "REGRA_REMUN_IND_RETIFICACAO" in raiz.regras
    dmdev = _campo(e, "evtRemun/dmDev")
    assert (dmdev.max_ocorr, dmdev.chave) == ("999", "{ideDmDev}")
    assert _campo(e, "evtRemun/dmDev/infoPerApur").condicao.startswith("O (se não existir")
    assert _campo(e, "evtRemun/@Id").natureza == "atributo"
    assert _campo(e, "Signature").tipo_xsd == "ds:Signature"
    assert len(e.campos) > 100


def test_escolha(pacote):
    e = _evento(pacote, "evtInfoEmpregador.xsd")
    escolhas = {c.nome for c in e.campos if c.escolha and c.nivel == 2}
    assert escolhas == {"inclusao", "alteracao", "exclusao"}


def test_tipos_simples(pacote):
    tipos = {t.nome: t for t in extrair_tipos(pacote.read("tipos.xsd"))}
    assert len(tipos) > 200
    assert tipos["TS_indRetif"].valores == [("1", "Original"), ("2", "Retificação")]
    assert tipos["TS_vrRubr"].restricoes["decimais"] == "2"


XSD_2X = b"""<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
  targetNamespace="http://www.esocial.gov.br/schema/evt/evtTabCargo/v02_04_02">
  <xs:element name="eSocial"><xs:complexType><xs:sequence>
    <xs:element name="evtTabCargo">
      <xs:annotation><xs:documentation>Evento Tabela de Cargos</xs:documentation></xs:annotation>
      <xs:complexType><xs:sequence>
        <xs:element name="codCargo" maxOccurs="unbounded">
          <xs:simpleType><xs:restriction base="xs:string"><xs:maxLength value="30"/></xs:restriction></xs:simpleType>
        </xs:element>
      </xs:sequence></xs:complexType>
    </xs:element>
  </xs:sequence></xs:complexType></xs:element>
</xs:schema>"""


def test_leiaute_2x_sem_codigo_usa_nome_do_arquivo():
    e = extrair_evento(XSD_2X, None, "Esquemas/evtTabCargo.xsd")
    assert (e.evento, e.versao, e.descricao) == ("S-1030", "2.4.2", "Tabela de Cargos")
    cod = _campo(e, "evtTabCargo/codCargo")
    assert (cod.max_ocorr, cod.restricoes, cod.base) == ("N", {"tamanho_max": "30"}, "string")


def test_evento_desconhecido_e_xsd_invalido():
    with pytest.raises(ErroXsd, match="não identificado"):
        extrair_evento(XSD_2X, None, "evtNovo.xsd")
    with pytest.raises(ErroXsd):
        extrair_evento(b"<nao-xml", None)
    with pytest.raises(ErroXsd, match="eSocial"):
        extrair_evento(b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"/>', None)


@pytest.mark.parametrize(
    ("namespace", "versao"),
    [
        ("http://www.esocial.gov.br/schema/evt/evtRemun/v_S_01_03_00", "S-1.3"),
        ("http://www.esocial.gov.br/schema/evt/evtRemun/v02_05_00", "2.5"),
        ("http://www.esocial.gov.br/schema/evt/evtRemun/v02_04_02", "2.4.2"),
        ("", None),
    ],
)
def test_versao_do_namespace(namespace, versao):
    assert versao_do_namespace(namespace) == versao


def test_ordem_versao():
    assert sorted(["S-1.3", "2.5", "S-1.0", "2.4.2", "S-1.2"], key=ordem_versao) == [
        "2.4.2",
        "2.5",
        "S-1.0",
        "S-1.2",
        "S-1.3",
    ]


@pytest.mark.parametrize(
    ("titulo", "url", "producao", "nt", "versao"),
    [
        (
            "Esquemas XSD eSocial - Leiautes v. S-1.3 (até NT 08/2026) - produção em 14/12/2026",
            "x/2026-12-14_esquemas_xsd_v_s_01_03_00-2.zip",
            date(2026, 12, 14),
            (2026, 8),
            "S-1.3",
        ),
        (
            "- Esquemas XSD eSocial - Leiautes v. S-1.3 (até NT 06/2026 rev. 09/04/2026)",
            "x/2026-04-27_esquemas_xsd_v_s_01_03_00.zip",
            date(2026, 4, 27),  # data de revisão não é data de produção
            (2026, 6),
            "S-1.3",
        ),
        (
            "Esquemas XSD v. 2.5 (NT 16/2019) - 27/11/2019",
            "x/a.zip",
            date(2019, 11, 27),
            (2019, 16),
            "2.5",
        ),
        (
            "Esquemas XSD versão 2.4.02",
            "x/esquemas-xsd-v2-4-02-26-09-2018.zip",
            date(2018, 9, 26),
            None,
            "2.4.2",
        ),
        ("", "x/esquemas_xsd_v02-05-00_nt17.zip", None, (0, 17), None),
    ],
)
def test_meta_pacote(titulo, url, producao, nt, versao):
    m = meta_pacote(titulo, url)
    assert (m.producao_em, m.nt, m.versao) == (producao, nt, versao)


# --- data de produção dos pacotes antigos ---

FIX = Path(__file__).parent / "fixtures" / "govbr"


def test_data_dos_xsds_pelo_carimbo_dos_itens_do_zip():
    from especialista_esocial.ingestao.esquemas import data_dos_xsds

    pacote = (FIX / "pacote-de-eventos-esocial-v2_1.recorte.zip").read_bytes()
    assert data_dos_xsds(pacote, "Esquemas 2.1") == date(2015, 6, 26)
    assert data_dos_xsds(pacote, "outra pasta") is None
    assert data_dos_xsds(b"Rar!\x1a\x07", "") is None


@pytest.mark.parametrize(
    ("meta", "publicado_em", "data_xsds", "esperado"),
    [
        # o gov.br republicou o 2.1 (XSDs de 26/06/2015) em 03/04/2017
        (None, "Atualizado em 03/04/2017 14h58", date(2015, 6, 26), date(2015, 6, 26)),
        # pacote publicado depois de montado: vale a página
        (None, "Atualizado em 14/09/2017 15h05", date(2017, 9, 20), date(2017, 9, 14)),
        # título ou nome do arquivo têm a data: XSDs antigos copiados de outro pacote não mudam nada
        (date(2026, 12, 14), "Atualizado em 14/12/2026 10h00", date(2024, 11, 7), date(2026, 12, 14)),
        (None, None, date(2015, 4, 29), date(2015, 4, 29)),
        (None, None, None, None),
    ],
)
def test_data_de_producao(meta, publicado_em, data_xsds, esperado):
    from especialista_esocial.ingestao.esquemas import _producao

    assert _producao(meta, publicado_em, None, data_xsds) == esperado

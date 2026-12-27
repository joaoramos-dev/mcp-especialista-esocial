"""Testes das partes puras da ingestão: escopo, extração, trechos e pasta de originais."""

from __future__ import annotations

from pathlib import Path

import pytest

from especialista_esocial.ingestao import escopo
from especialista_esocial.ingestao.extracao import Secao, extrair
from especialista_esocial.ingestao.originais import PastaOriginais
from especialista_esocial.ingestao.trechos import dividir

FIX = Path(__file__).parent / "fixtures" / "govbr"
B = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"


class TestNormalizar:
    @pytest.mark.parametrize(
        ("entrada", "esperado"),
        [
            (f"{B}/", B),
            ("http://www.gov.br/esocial/pt-br/documentacao-tecnica", B),
            ("https://gov.br/esocial/pt-br/documentacao-tecnica#topo", B),
            (f"{B}/leiaute/index.html", f"{B}/leiaute"),
            (f"{B}/x.zip/", f"{B}/x.zip"),
            (f"{B}//manuais", f"{B}/manuais"),
            (f"{B}/manuais?b_start:int=20&utm=x", f"{B}/manuais?b_start%3Aint=20"),
            (f"{B}/manuais?b_start:int=0", f"{B}/manuais"),
        ],
    )
    def test_formas_equivalentes(self, entrada, esperado):
        assert escopo.normalizar(entrada) == esperado

    @pytest.mark.parametrize(
        "url",
        [
            "https://www.gov.br/receitafederal/pt-br",
            "https://www.receita.fazenda.gov.br/x.pdf",
            "https://www.gov.br/esocial/pt-br/noticias/2026/x",
            f"{B}/@@search?SearchableText=x",
            f"{B}/arquivo.pdf/view",
            f"{B}/logo.png",
            f"{B}/sendto_form",
            "mailto:fale@x.gov.br",
            "javascript:void(0)",
        ],
    )
    def test_fora_do_escopo(self, url):
        assert escopo.normalizar(url) is None

    def test_relativa(self):
        assert escopo.normalizar("../manuais/a.pdf", base=f"{B}/leiautes/") == f"{B}/manuais/a.pdf"


class TestClassificar:
    @pytest.mark.parametrize(
        ("url", "titulo", "tipo"),
        [
            (f"{B}/manuais/nota-tecnica-s-1-3-08-2026.pdf", "", "nota_tecnica"),
            (f"{B}/manuais/nota-orientativa-s-1-3-03-2025.pdf", "", "nota_orientativa"),
            (f"{B}/manuais/mos-s-1-3.pdf", "", "mos"),
            (f"{B}/manuais/x.pdf", "Manual de Orientação do eSocial", "mos"),
            (
                f"{B}/manuais/manualorientacaodesenvolvedoresocialv1-16.pdf",
                "Manual de Orientação do Desenvolvedor do eSocial v.1.16",
                "manual_desenvolvedor",
            ),
            (
                f"{B}/manuais/manual-orientacao-desenvolvedore-social-v1_1.zip!/Manual v1.1.pdf",
                "",
                "manual_desenvolvedor",
            ),
            (f"{B}/manuais/manual-do-usuario-esocial-web-mei.pdf", "", "manual"),
            (f"{B}/manuais/2025-11-24_esquemas_xsd_v_s_01_03_00.zip", "", "xsd"),
            (f"{B}/leiautes-esocial-versao-s-1-3-nt-08-2026", "", "leiaute"),
            (f"{B}/manuais/pacote.zip!/a/Servico.wsdl", "", "wsdl"),
            (f"{B}/manuais/qualquer.pdf", "", "arquivo"),
            (f"{B}/outra-pagina", "", "pagina"),
        ],
    )
    def test_tipos(self, url, titulo, tipo):
        assert escopo.classificar(url, titulo) == tipo


@pytest.mark.parametrize(
    ("texto", "titulo"),
    [
        ("- Esquemas XSD v. S-1.2 - 17/08/2023", "Esquemas XSD v. S-1.2 - 17/08/2023"),
        ("- Esquemas XSD v. S-1.3 (até NT 07/2026 rev.).", "Esquemas XSD v. S-1.3 (até NT 07/2026 rev.)"),
        ("Microsoft Word - NovaVersao- ManualOrientacaoDesenvolvedoreSocial.doc", "NovaVersao- ManualOrientacaoDesenvolvedoreSocial"),
        ("Empresas", "Empresas"),
        ("Leiautes  NT\n08/2026", "Leiautes NT 08/2026"),
        # textos de link que não nomeiam o destino (todos vistos na base real)
        ("aqui", None),
        ("Clique aqui", None),
        ("clicar aqui", None),
        ("Baixar \ufeffno formato PDF", None),
        ("Baixar MANUAL no formato PDF", None),
        ("VERSÃO COMPLETA", None),
        ("« Anterior", None),
        ("Mais…", None),
        ("7", None),
        ("-", None),
        ("", None),
        (None, None),
    ],
)
def test_limpar_titulo(texto, titulo):
    assert escopo.limpar_titulo(texto) == titulo


class TestExtrair:
    def test_pagina_plone_usa_so_o_conteudo_e_devolve_links(self):
        r = extrair(B, "text/html", (FIX / "documentacao-tecnica.html").read_bytes())
        assert r.status == "ok"
        assert r.titulo == "Documentação Técnica"
        assert r.secoes[0].titulo == "Documentação Técnica"
        texto = "\n".join(s.texto for s in r.secoes)
        assert "Nota Técnica v. S-1.3 08/2026" in texto
        assert "Acessibilidade" not in texto  # rodapé/menus ficam de fora
        assert len(r.links) > 100

    def test_links_relativos_de_html_estatico_sao_da_pasta(self):
        # leiaute S-1.x: servido em ".../leiautes-...-nt-08-2026" (sem /index.html), links para "regras.html"
        pagina = b"<html><body><a href='regras.html#R1'>R</a><a href='/esocial/pt-br/x'>X</a></body></html>"
        r = extrair(f"{B}/leiautes-nt-08-2026", "text/html", pagina)
        assert [h for h, _ in r.links] == [f"{B}/leiautes-nt-08-2026/regras.html#R1", "https://www.gov.br/esocial/pt-br/x"]
        r = extrair(f"{B}/pasta/pagina.html", "text/html", pagina)
        assert r.links[0][0] == f"{B}/pasta/regras.html#R1"

    def test_links_relativos_respeitam_base_href(self):
        pagina = b"<html><head><base href='https://www.gov.br/esocial/pt-br/a/b/'></head><body><a href='c'>C</a></body></html>"
        r = extrair(f"{B}/qualquer", "text/html", pagina)
        assert r.links == [("https://www.gov.br/esocial/pt-br/a/b/c", "C")]

    def test_data_de_publicacao_do_plone(self):
        r = extrair(f"{B}/x.pdf/view", "text/html", (FIX / "nota-orientativa-s-1-3-03-2025.view.html").read_bytes())
        assert r.publicado_em == "Atualizado em 30/01/2025 16h14"

    def test_leiaute_html_vira_secoes_por_evento_com_tabelas_em_linhas(self):
        r = extrair(f"{B}/leiaute", "text/html", (FIX / "leiaute-s-1-3-nt-08-2026.trecho.html").read_bytes())
        titulos = [s.titulo for s in r.secoes]
        assert any(t.startswith("S-1000") for t in titulos)
        texto = "\n".join(s.texto for s in r.secoes)
        assert "Grupo | Grupo Pai | Nível | Descrição" in texto

    def test_pdf_com_texto(self):
        r = extrair(f"{B}/a.pdf", "application/pdf", (FIX / "nota-orientativa-s-1-3-03-2025.pdf").read_bytes())
        assert r.status == "ok"
        assert [s.titulo for s in r.secoes] == ["Página 1", "Página 2"]
        assert "NOTA ORIENTATIVA S-1.3" in r.secoes[0].texto

    def test_zip_devolve_filhos_com_nomes_decodificados(self):
        r = extrair(f"{B}/p.zip", "", (FIX / "pacote-de-comunicacao-esocial-v1-6.zip").read_bytes())
        nomes = [n for n, _ in r.filhos]
        assert len(nomes) == 21
        assert all(n.startswith("Pacote de Comunicação eSocial v1.6/") for n in nomes)

    def test_pdf_com_url_sem_extensao_conhecida(self):
        """No gov.br, "mos-...-v2.2" e "...-versao1.0" são PDFs: o ".2" não é extensão."""
        pdf = (FIX / "mos-manual-de-orientacao-esocial-v2.2.recorte.pdf").read_bytes()
        for content_type in ("application/pdf", "application/octet-stream"):
            r = extrair(f"{B}/manuais/mos-manual-de-orientacao-esocial-v2.2", content_type, pdf)
            assert r.status == "ok"
            assert r.titulo.startswith("MANUAL DE ORIENTAÇÃO DO ESOCIAL")
            assert "Versão 2.2" in r.secoes[1].texto

    def test_rar_devolve_filhos(self):
        r = extrair(
            f"{B}/manuais/leiautes-do-esocial-s-1-0.rar",
            "application/octet-stream",
            (FIX / "leiautes-do-esocial-s-1-0.recorte.rar").read_bytes(),
        )
        assert r.status == "ok"
        assert [n for n, _ in r.filhos] == ["Leiautes do eSocial S-1.0 - Anexo II - Regras de Validação.pdf"]
        assert r.filhos[0][1].startswith(b"%PDF-")

    def test_formato_sem_extrator_continua_nao_suportado(self):
        """.odt é ZIP por dentro: a extensão de documento conhecida vale mais que a assinatura."""
        r = extrair(f"{B}/modelos/aviso.odt", "application/vnd.oasis.opendocument.text", b"PK\x03\x04 odt")
        assert r.status == "nao_suportado"

    def test_doc_do_word_97(self):
        r = extrair(
            f"{B}/empregador-domestico/modelos-de-documentos/aviso-de-ferias.doc",
            "application/msword",
            (FIX / "aviso-de-ferias.doc").read_bytes(),
        )
        assert r.status == "ok"
        assert r.titulo == "AVISO DE FÉRIAS"
        texto = r.secoes[0].texto
        assert texto.startswith("AVISO DE FÉRIAS")
        assert "Período Aquisitivo" in texto
        assert not any(c in texto for c in "\r\x07\x13\x14\x15")

    def test_rtf_publicado_como_doc(self):
        r = extrair(
            f"{B}/empregador-domestico/modelos-de-documentos/modelo-folha-de-ponto.doc",
            "application/msword",
            (FIX / "modelo-folha-de-ponto.doc").read_bytes(),
        )
        assert r.status == "ok"
        texto = r.secoes[0].texto
        assert texto.startswith("Folha de Ponto")
        assert "Início do Intervalo" in texto
        assert "\\" not in texto and "{" not in texto

    def test_xsd_lista_elementos_e_documentacao(self):
        xsd = b"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
            <xs:element name="tpInsc" type="xs:byte">
              <xs:annotation><xs:documentation>Tipo de inscricao</xs:documentation></xs:annotation>
              <xs:simpleType><xs:restriction base="xs:byte"><xs:enumeration value="1"/></xs:restriction></xs:simpleType>
            </xs:element></xs:schema>"""
        r = extrair(f"{B}/a.xsd", "", xsd)
        assert "element tpInsc (xs:byte): Tipo de inscricao" in r.secoes[0].texto
        assert "valor 1" in r.secoes[0].texto

    def test_xml_com_entidade_externa_nao_e_resolvida(self):
        xxe = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><r name="a">&x;</r>'
        r = extrair(f"{B}/a.xml", "", xxe)
        assert "root:" not in "".join(s.texto for s in r.secoes)

    def test_csv(self):
        r = extrair(f"{B}/a.csv", "", (FIX / "entes-federados-responsaveis.csv").read_bytes())
        assert r.secoes[0].texto.startswith("CNPJ | UF | ENTE FEDERATIVO")

    def test_arquivo_corrompido_vira_erro_sem_excecao(self):
        r = extrair(f"{B}/a.pdf", "application/pdf", b"%PDF-1.7 lixo")
        assert r.status == "erro" and r.erro

    def test_formato_desconhecido(self):
        assert extrair(f"{B}/a.docx", "", b"x").status == "nao_suportado"


class TestDividir:
    def test_secao_curta_vira_um_trecho_com_titulo(self):
        assert [(t.secao, t.texto) for t in dividir([Secao("S-1000", "Texto curto.")])] == [
            ("S-1000", "Texto curto.")
        ]

    def test_titulos_numerados_viram_subsecoes(self):
        texto = "Introdução\n1. Objetivo\nApresentar ajustes.\n2.1 Alterações no MOS\nItem X alterado."
        secoes = [t.secao for t in dividir([Secao("Página 2", texto)])]
        assert secoes == ["Página 2", "Página 2 › 1. Objetivo", "Página 2 › 2.1 Alterações no MOS"]

    def test_respeita_tamanho_maximo_e_nao_perde_texto(self):
        paragrafos = [f"Parágrafo {i} " + "palavra " * 40 for i in range(30)]
        trechos = dividir([Secao("X", "\n\n".join(paragrafos))], max_chars=500, sobreposicao=80)
        assert all(len(t.texto) <= 500 for t in trechos)
        juntos = " ".join(t.texto for t in trechos)
        assert all(f"Parágrafo {i} " in juntos for i in range(30))

    def test_texto_sem_separador_usa_corte_fixo(self):
        trechos = dividir([Secao("X", "a" * 1200)], max_chars=500, sobreposicao=100)
        assert [len(t.texto) for t in trechos] == [500, 500, 400]


def test_pasta_originais_enderecada_por_hash(tmp_path):
    pasta = PastaOriginais(tmp_path)
    sha = "ab" + "c" * 62
    rel = pasta.salvar(sha, "pdf", b"conteudo")
    assert rel == f"ab/cc/{sha}.pdf"
    assert pasta.salvar(sha, "pdf", b"ignorado") == rel  # idempotente
    assert pasta.ler(rel) == b"conteudo"


class TestHttpFetcher:
    """Regras de rede do fetcher real, com transporte simulado (sem rede)."""

    @staticmethod
    def _fetcher(rotas):
        import httpx

        from especialista_esocial.ingestao.fetcher import HttpFetcher

        def responder(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url.endswith("/robots.txt"):
                return httpx.Response(200, text="User-agent: *\nDisallow: /esocial/privado\n")
            status, headers, corpo = rotas.get(url, (404, {}, b""))
            return httpx.Response(status, headers=headers, content=corpo)

        return HttpFetcher(intervalo=0, transport=httpx.MockTransport(responder))

    async def test_segue_redirecionamento_no_mesmo_host(self):
        f = self._fetcher({
            f"{B}/a": (301, {"location": f"{B}/b"}, b""),
            f"{B}/b": (200, {"content-type": "text/html"}, b"<p>ok</p>"),
        })
        r = await f.get(f"{B}/a")
        assert (r.status, r.url_final, r.conteudo) == (200, f"{B}/b", b"<p>ok</p>")

    async def test_nao_segue_redirecionamento_para_outro_host(self):
        f = self._fetcher({f"{B}/sistema": (302, {"location": "https://frontend.esocial.gov.br/x"}, b"")})
        r = await f.get(f"{B}/sistema")
        assert r.status == 302 and r.url_final == "https://frontend.esocial.gov.br/x"

    async def test_erro_de_servidor_vira_erro_busca(self):
        from especialista_esocial.ingestao.fetcher import ErroBusca

        f = self._fetcher({f"{B}/a": (503, {}, b"")})
        with pytest.raises(ErroBusca):
            await f.get(f"{B}/a")

    async def test_respeita_robots(self):
        from especialista_esocial.ingestao.fetcher import BloqueadoPorRobots

        f = self._fetcher({})
        with pytest.raises(BloqueadoPorRobots):
            await f.get("https://www.gov.br/esocial/privado/x")


def test_texto_com_nul_e_limpo():
    r = extrair(f"{B}/a.txt", "", b"antes\x00depois")
    assert r.secoes[0].texto == "antesdepois"


def test_zip_com_nome_unicode_no_campo_extra():
    """Visto no gov.br: nome sem a flag UTF-8, mas com o campo extra Unicode Path (0x7075)."""
    import io
    import struct
    import zipfile
    import zlib

    nome = "esocial-nde-versão.pdf"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo("esocial-nde-vers?o.pdf")
        utf8 = nome.encode("utf-8")
        info.extra = struct.pack("<HHBI", 0x7075, 5 + len(utf8), 1, zlib.crc32(b"esocial-nde-vers?o.pdf")) + utf8
        z.writestr(info, b"%PDF")
    r = extrair(f"{B}/a.zip", "", buf.getvalue())
    assert r.status == "ok"
    assert [n for n, _ in r.filhos] == [nome]

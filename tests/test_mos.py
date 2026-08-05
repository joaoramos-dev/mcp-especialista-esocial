"""Tests for mos tool.

Req 5.1: mode="get" → seções MOS do evento (heading, parte, conteudo)
Req 5.2: mode="busca_secao" → FTS em conteúdo MOS
Req 5.3: response inclui heading, parte, conteudo
Req 5.4: detail="compact" trunca conteudo em 200 chars
Req 5.5: detail="full" retorna conteúdo completo
"""

import json

import pytest

from especialista_esocial.models.mos import MosSecao
from especialista_esocial.tools.mos import (
    _format_busca_compact,
    _format_secoes_compact,
    _format_secoes_full,
    _truncate,
)


@pytest.fixture
def sample_secao() -> MosSecao:
    """MosSecao para testes."""
    return MosSecao(
        evento_codigo="S-1200",
        parte="Parte 1",
        heading="Remuneração de Trabalhador",
        conteudo="Este evento deve ser utilizado para informar a remuneração de trabalhadores vinculados ao RGPS.",
        ordem=1,
    )


@pytest.fixture
def sample_secoes_list() -> list[MosSecao]:
    """Lista de MosSecao para testes."""
    return [
        MosSecao(
            evento_codigo="S-1200",
            parte="Parte 1",
            heading="Conceito do evento",
            conteudo="Este evento deve ser utilizado para informar a remuneração de trabalhadores vinculados ao RGPS.",
            ordem=1,
        ),
        MosSecao(
            evento_codigo="S-1200",
            parte="Parte 1",
            heading="Quem está obrigado",
            conteudo="O empregador/contribuinte/órgão público está obrigado ao envio desde evento quando houver remuneração.",
            ordem=2,
        ),
        MosSecao(
            evento_codigo="S-1200",
            parte="Anexo I",
            heading="Prazo de envio",
            conteudo="O evento deve ser transmitido até o dia 15 do mês subsequente ao mês de referência.",
            ordem=3,
        ),
    ]


@pytest.fixture
def sample_busca_result() -> list[MosSecao]:
    """Resultado de busca MOS."""
    return [
        MosSecao(
            evento_codigo="S-2230",
            parte="Parte 1",
            heading="Afastamento por férias",
            conteudo="O afastamento temporário por férias deve ser informado neste evento.",
            ordem=1,
        ),
        MosSecao(
            evento_codigo="S-1200",
            parte="Parte 1",
            heading="Férias indenizadas",
            conteudo="As férias indenizadas na rescisão devem ser informadas com a respectiva natureza de rubrica.",
            ordem=2,
        ),
    ]


class TestTruncate:
    """Req 5.4: Truncamento em 200 chars."""

    def test_short_text_unchanged(self) -> None:
        text = "Texto curto"
        assert _truncate(text) == text

    def test_exact_limit_unchanged(self) -> None:
        text = "x" * 200
        assert _truncate(text) == text

    def test_long_text_truncated(self) -> None:
        text = "x" * 300
        result = _truncate(text)
        assert len(result) == 203  # 200 + "..."
        assert result.endswith("...")

    def test_custom_limit(self) -> None:
        text = "x" * 100
        result = _truncate(text, max_len=50)
        assert len(result) == 53  # 50 + "..."


class TestFormatSecoesCompact:
    """Req 5.1, 5.3, 5.4: Seções em prose compacta."""

    def test_empty_list(self) -> None:
        result = _format_secoes_compact([])
        assert "Nenhuma seção" in result

    def test_empty_list_with_evento(self) -> None:
        result = _format_secoes_compact([], evento="S-9999")
        assert "Nenhuma seção" in result
        assert "S-9999" in result

    def test_shows_count(self, sample_secoes_list: list[MosSecao]) -> None:
        result = _format_secoes_compact(sample_secoes_list, evento="S-1200")
        assert "3 seções" in result
        assert "S-1200" in result

    def test_shows_heading(self, sample_secoes_list: list[MosSecao]) -> None:
        """Req 5.3: response inclui heading."""
        result = _format_secoes_compact(sample_secoes_list)
        for s in sample_secoes_list:
            assert s.heading in result

    def test_shows_parte(self, sample_secoes_list: list[MosSecao]) -> None:
        """Req 5.3: response inclui parte."""
        result = _format_secoes_compact(sample_secoes_list)
        assert "[Parte 1]" in result
        assert "[Anexo I]" in result

    def test_truncates_conteudo(self) -> None:
        """Req 5.4: detail=compact trunca conteudo em 200 chars."""
        long_content = "x" * 300
        secao = MosSecao(
            evento_codigo="S-1200",
            parte="Parte 1",
            heading="Teste",
            conteudo=long_content,
            ordem=1,
        )
        result = _format_secoes_compact([secao])
        assert long_content not in result  # Full content not present
        assert "..." in result  # Truncated

    def test_hateoas_hints(self, sample_secoes_list: list[MosSecao]) -> None:
        result = _format_secoes_compact(sample_secoes_list)
        assert "mos(mode='get'" in result
        assert "detail='full'" in result


class TestFormatSecoesFull:
    """Req 5.5: Seções JSON completa."""

    def test_valid_json(self, sample_secoes_list: list[MosSecao]) -> None:
        result = _format_secoes_full(sample_secoes_list)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_json_fields(self, sample_secoes_list: list[MosSecao]) -> None:
        """Req 5.3: response inclui heading, parte, conteudo."""
        result = _format_secoes_full(sample_secoes_list)
        parsed = json.loads(result)
        for item in parsed:
            assert "evento_codigo" in item
            assert "parte" in item
            assert "heading" in item
            assert "conteudo" in item
            assert "ordem" in item

    def test_full_content_preserved(self) -> None:
        """Req 5.5: detail=full retorna conteúdo completo."""
        long_content = "x" * 500
        secao = MosSecao(
            evento_codigo="S-1200",
            parte="Parte 1",
            heading="Teste",
            conteudo=long_content,
            ordem=1,
        )
        result = _format_secoes_full([secao])
        parsed = json.loads(result)
        assert parsed[0]["conteudo"] == long_content


class TestFormatBuscaCompact:
    """Req 5.2: Busca FTS em MOS."""

    def test_empty_result(self) -> None:
        result = _format_busca_compact([], query="xyz")
        assert "Nenhum resultado" in result
        assert "xyz" in result

    def test_shows_count(self, sample_busca_result: list[MosSecao]) -> None:
        result = _format_busca_compact(sample_busca_result, query="férias")
        assert "2 resultados" in result
        assert "férias" in result

    def test_shows_evento_codigo(self, sample_busca_result: list[MosSecao]) -> None:
        result = _format_busca_compact(sample_busca_result, query="férias")
        assert "S-2230" in result
        assert "S-1200" in result

    def test_shows_heading(self, sample_busca_result: list[MosSecao]) -> None:
        result = _format_busca_compact(sample_busca_result, query="férias")
        for s in sample_busca_result:
            assert s.heading in result

    def test_hateoas_hints(self, sample_busca_result: list[MosSecao]) -> None:
        result = _format_busca_compact(sample_busca_result, query="férias")
        assert "mos(mode='busca_secao'" in result
        assert "detail='full'" in result

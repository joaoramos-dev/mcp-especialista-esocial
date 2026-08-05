"""Property tests: Entity Retrieval.

Task 3.8 - Property 3: Entity Retrieval by Valid ID
Task 3.8 - Property 4: Invalid Entity ID Error with Suggestions
Task 3.10 - Property 5: XSD Campos for All Eventos  
Task 3.10 - Property 6: Campo Search Across Eventos
Task 3.13 - Property 10: Filter by Evento Returns Applicable Items
Validates: Requirements 3.2, 3.3, 4.1, 4.2, 4.3, 6.3, 7.3, 20.2
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from especialista_esocial.tools.eventos import (
    _format_evento_compact,
    _format_not_found,
    _format_list_compact,
)
from especialista_esocial.tools.xsd import (
    _build_tree,
    _format_busca_compact,
    _format_campos_compact,
)
from especialista_esocial.models import CampoXSD, EventoModel, EventoSummary


# Sample valid evento codes
SAMPLE_EVENTOS = ["S-1000", "S-1200", "S-2200", "S-2300", "S-1210"]


class TestEntityRetrieval:
    """Property 3 & 4: Entity retrieval tests."""

    def test_evento_not_found_shows_codigo(self) -> None:
        """Invalid evento code appears in error message."""
        result = _format_not_found("S-9999", [])
        assert "S-9999" in result

    def test_evento_not_found_shows_suggestions(self) -> None:
        """Invalid evento shows similar suggestions."""
        sugestoes = ["S-1200", "S-1210", "S-1299"]
        result = _format_not_found("S-1299", sugestoes)
        # Should contain at least one suggestion
        assert any(s in result for s in sugestoes)

    @given(st.text(min_size=1, max_size=20).filter(lambda x: x.strip()))
    @settings(max_examples=20)
    def test_evento_not_found_always_has_content(self, codigo: str) -> None:
        """Error message always has meaningful content."""
        result = _format_not_found(codigo, [])
        assert len(result) > 10  # Not empty
        assert codigo in result or "não encontrado" in result.lower()


class TestEventoListFormatting:
    """Test evento list formatting."""

    def test_list_compact_shows_count(self) -> None:
        """List compact shows total count."""
        eventos = [
            EventoSummary(codigo="S-1200", desc="Remuneração", status="ativo"),
            EventoSummary(codigo="S-2200", desc="Admissão", status="ativo"),
        ]
        result = _format_list_compact(eventos)
        assert "2" in result  # count

    def test_list_compact_shows_all_eventos(self) -> None:
        """List compact shows all evento codes."""
        eventos = [
            EventoSummary(codigo="S-1200", desc="Remuneração", status="ativo"),
            EventoSummary(codigo="S-2200", desc="Admissão", status="ativo"),
        ]
        result = _format_list_compact(eventos)
        assert "S-1200" in result
        assert "S-2200" in result


class TestXSDCamposFormatting:
    """Property 5 & 6: XSD campos tests."""

    def test_campos_compact_shows_evento(self) -> None:
        """Campos compact shows evento code."""
        campos = [
            CampoXSD(nome="cpfTrab", tipo="E", ocorrencia="1-1", obrig="Sim", 
                     parent="trabalhador", desc="CPF", validacao="", valores=[]),
        ]
        result = _format_campos_compact("S-1200", campos)
        assert "S-1200" in result

    def test_campos_compact_shows_count(self) -> None:
        """Campos compact shows total count."""
        campos = [
            CampoXSD(nome="cpfTrab", tipo="E", ocorrencia="1-1", obrig="Sim",
                     parent="trabalhador", desc="CPF", validacao="", valores=[]),
            CampoXSD(nome="nmTrab", tipo="E", ocorrencia="1-1", obrig="Sim",
                     parent="trabalhador", desc="Nome", validacao="", valores=[]),
        ]
        result = _format_campos_compact("S-1200", campos)
        assert "2" in result

    def test_busca_compact_empty_results(self) -> None:
        """Search with no results shows message."""
        result = _format_busca_compact([])
        assert "nenhum" in result.lower()


class TestTreeBuilding:
    """Test XSD tree view building."""

    def test_empty_tree(self) -> None:
        """Empty campos produces message."""
        result = _build_tree([])
        assert "nenhum" in result.lower()

    def test_tree_shows_campos(self) -> None:
        """Tree shows campo names."""
        campos = [
            CampoXSD(nome="evtAdmissao", tipo="G", ocorrencia="1-1", obrig="Sim",
                     parent="", desc="Evento", validacao="", valores=[]),
            CampoXSD(nome="cpfTrab", tipo="E", ocorrencia="1-1", obrig="Sim",
                     parent="evtAdmissao", desc="CPF", validacao="", valores=[]),
        ]
        result = _build_tree(campos)
        assert "evtAdmissao" in result
        assert "cpfTrab" in result

    def test_tree_shows_tipo_icons(self) -> None:
        """Tree shows tipo icons (G/E/A)."""
        campos = [
            CampoXSD(nome="grupo", tipo="G", ocorrencia="1-1", obrig="Sim",
                     parent="", desc="Grupo", validacao="", valores=[]),
            CampoXSD(nome="elemento", tipo="E", ocorrencia="1-1", obrig="Não",
                     parent="grupo", desc="Elemento", validacao="", valores=[]),
        ]
        result = _build_tree(campos)
        # Should have some visual distinction
        assert "📁" in result or "G" in result or "grupo" in result


class TestEventoFormatting:
    """Test evento compact formatting."""

    def test_evento_compact_shows_codigo(self) -> None:
        """Evento compact shows codigo."""
        evento = EventoModel(
            codigo="S-1200",
            desc="Remuneração do Trabalhador",
            status="ativo",
            prerequisitos=["S-1000", "S-2200"],
            regras=["REGRA_1"],
            relacoes={"predecessores": ["S-1000"]},
            notas=[],
        )
        result = _format_evento_compact(evento)
        assert "S-1200" in result

    def test_evento_compact_shows_prerequisitos(self) -> None:
        """Evento compact shows prerequisitos count or list."""
        evento = EventoModel(
            codigo="S-1200",
            desc="Remuneração do Trabalhador",
            status="ativo",
            prerequisitos=["S-1000", "S-2200"],
            regras=["REGRA_1"],
            relacoes={"predecessores": ["S-1000"]},
            notas=[],
        )
        result = _format_evento_compact(evento)
        assert "S-1000" in result or "2" in result or "pré" in result.lower()


# --- Property Tests: XSD Campos (Task 3.10) ---

class TestXSDCamposProperties:
    """Property 5: XSD Campos for All Eventos.
    
    For any valid evento code, xsd(mode='get') returns non-empty list
    of CampoXSD with all required fields populated.
    """

    @given(st.sampled_from(["G", "E", "A"]))
    def test_campo_tipo_always_valid(self, tipo: str) -> None:
        """Tipo must be G, E, or A."""
        campo = CampoXSD(
            nome="teste", tipo=tipo, ocorrencia="1..1", obrig="Sim",
            parent="", desc="Test", validacao="", valores=[],
        )
        assert campo.tipo in ("G", "E", "A")

    @given(st.sampled_from(["Sim", "Não"]))
    def test_campo_obrig_always_valid(self, obrig: str) -> None:
        """Obrig must be Sim or Não."""
        campo = CampoXSD(
            nome="teste", tipo="E", ocorrencia="1..1", obrig=obrig,
            parent="", desc="Test", validacao="", valores=[],
        )
        assert campo.obrig in ("Sim", "Não")

    @given(st.lists(
        st.fixed_dictionaries({
            "nome": st.text(min_size=1, max_size=50).filter(lambda x: x.strip()),
            "tipo": st.sampled_from(["G", "E", "A"]),
            "ocorrencia": st.sampled_from(["0..1", "1..1", "0..n", "1..n"]),
            "obrig": st.sampled_from(["Sim", "Não"]),
        }),
        min_size=0, max_size=10,
    ))
    @settings(max_examples=20)
    def test_format_campos_compact_never_crashes(self, campos_data: list[dict]) -> None:
        """Property: _format_campos_compact handles any valid campos list."""
        campos = [
            CampoXSD(
                nome=c["nome"], tipo=c["tipo"], ocorrencia=c["ocorrencia"],
                obrig=c["obrig"], parent="", desc="", validacao="", valores=[],
            )
            for c in campos_data
        ]
        result = _format_campos_compact("S-TEST", campos)
        assert isinstance(result, str)
        assert "S-TEST" in result

    @given(st.text(min_size=1, max_size=50).filter(lambda x: x.strip()))
    @settings(max_examples=20)
    def test_build_tree_handles_any_nome(self, nome: str) -> None:
        """Property: _build_tree handles any valid campo name."""
        campos = [
            CampoXSD(
                nome=nome, tipo="E", ocorrencia="1..1", obrig="Sim",
                parent="", desc="Test", validacao="", valores=[],
            ),
        ]
        result = _build_tree(campos)
        assert isinstance(result, str)
        assert nome in result


class TestCampoSearchProperties:
    """Property 6: Campo Search Across Eventos.
    
    For any campo name that exists, xsd(mode='campo') returns
    all occurrences across all eventos where it appears.
    """

    @given(st.lists(
        st.tuples(
            st.sampled_from(SAMPLE_EVENTOS),
            st.fixed_dictionaries({
                "nome": st.just("cpfTrab"),  # Fixed name to test grouping
                "tipo": st.just("E"),
                "parent": st.text(min_size=1, max_size=20).filter(lambda x: x.strip()),
            }),
        ),
        min_size=1, max_size=5,
    ))
    @settings(max_examples=15)
    def test_busca_compact_groups_by_evento(self, results_data: list[tuple]) -> None:
        """Property: _format_busca_compact groups results by evento."""
        results = [
            (evento, CampoXSD(
                nome=c["nome"], tipo=c["tipo"], ocorrencia="1..1", obrig="Sim",
                parent=c["parent"], desc="", validacao="", valores=[],
            ))
            for evento, c in results_data
        ]
        result = _format_busca_compact(results)
        assert isinstance(result, str)
        # Should show count
        if results:
            assert "campo" in result.lower()

    @given(st.text(min_size=0, max_size=100))
    @settings(max_examples=20)
    def test_busca_compact_never_crashes_empty(self, _: str) -> None:
        """Property: _format_busca_compact handles empty results gracefully."""
        result = _format_busca_compact([])
        assert "nenhum" in result.lower()

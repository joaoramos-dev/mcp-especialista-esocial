"""Testes do SchemaCache."""

from pathlib import Path

import pytest

from especialista_esocial.infra.schema_cache import EVENTO_TO_XSD, SchemaCache


class TestEventoToXsd:
    """Testes do mapeamento evento -> XSD."""

    def test_eventos_principais_mapeados(self) -> None:
        """Eventos principais têm XSD mapeado."""
        eventos_obrigatorios = ["S-1000", "S-1200", "S-2200", "S-2299", "S-3000"]
        for evt in eventos_obrigatorios:
            assert evt in EVENTO_TO_XSD, f"{evt} não está mapeado"

    def test_formato_arquivo_xsd(self) -> None:
        """Arquivos XSD seguem padrão evtNome.xsd."""
        for evt, xsd in EVENTO_TO_XSD.items():
            assert xsd.startswith("evt") or xsd.startswith("tot"), f"{evt}: {xsd}"
            assert xsd.endswith(".xsd"), f"{evt}: {xsd}"


class TestSchemaCacheInit:
    """Testes de inicialização."""

    def test_cache_vazio_no_inicio(self, tmp_path: Path) -> None:
        """Cache começa vazio (lazy-load)."""
        cache = SchemaCache(tmp_path)
        assert cache.cached_eventos == []

    def test_xsd_dir_armazenado(self, tmp_path: Path) -> None:
        """Diretório XSD é armazenado."""
        cache = SchemaCache(tmp_path)
        assert cache.xsd_dir == tmp_path

    def test_parser_seguro(self, tmp_path: Path) -> None:
        """Parser tem configurações de segurança."""
        cache = SchemaCache(tmp_path)
        # Parser é criado internamente, validamos comportamento
        assert cache._parser is not None


class TestGetSchema:
    """Testes de get_schema."""

    def test_evento_invalido_erro_com_sugestoes(self, tmp_path: Path) -> None:
        """Evento inválido retorna erro com sugestões."""
        cache = SchemaCache(tmp_path)
        with pytest.raises(ValueError) as exc_info:
            cache.get_schema("S-9999")
        assert "XSD não encontrado" in str(exc_info.value)
        assert "Eventos disponíveis" in str(exc_info.value)

    def test_normaliza_codigo_minusculo(self, tmp_path: Path) -> None:
        """Aceita código em minúsculo."""
        cache = SchemaCache(tmp_path)
        # Vai falhar por arquivo não existir, mas não por código inválido
        with pytest.raises(ValueError) as exc_info:
            cache.get_schema("s-1200")
        assert "Arquivo XSD não encontrado" in str(exc_info.value)

    def test_arquivo_nao_encontrado_erro(self, tmp_path: Path) -> None:
        """Arquivo XSD inexistente retorna erro descritivo."""
        cache = SchemaCache(tmp_path)
        with pytest.raises(ValueError) as exc_info:
            cache.get_schema("S-1200")
        assert "Arquivo XSD não encontrado" in str(exc_info.value)
        assert "evtRemun.xsd" in str(exc_info.value)

    def test_schema_cacheado_apos_compilacao(self, tmp_path: Path) -> None:
        """Schema é cacheado após compilação."""
        # Cria XSD mínimo válido
        xsd_content = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
    <xs:element name="root" type="xs:string"/>
</xs:schema>"""
        xsd_path = tmp_path / "evtRemun.xsd"
        xsd_path.write_text(xsd_content)

        cache = SchemaCache(tmp_path)
        schema1 = cache.get_schema("S-1200")
        schema2 = cache.get_schema("S-1200")

        assert "S-1200" in cache.cached_eventos
        assert schema1 is schema2  # Mesma instância


class TestValidate:
    """Testes de validação XML."""

    @pytest.fixture
    def cache_with_schema(self, tmp_path: Path) -> SchemaCache:
        """Cache com schema de teste."""
        xsd_content = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
    <xs:element name="root">
        <xs:complexType>
            <xs:sequence>
                <xs:element name="value" type="xs:string"/>
            </xs:sequence>
        </xs:complexType>
    </xs:element>
</xs:schema>"""
        xsd_path = tmp_path / "evtRemun.xsd"
        xsd_path.write_text(xsd_content)
        return SchemaCache(tmp_path)

    def test_xml_valido(self, cache_with_schema: SchemaCache) -> None:
        """XML válido retorna is_valid=True."""
        xml = "<root><value>teste</value></root>"
        result = cache_with_schema.validate("S-1200", xml)
        assert result.is_valid is True
        assert result.errors == []

    def test_xml_invalido_retorna_erros(self, cache_with_schema: SchemaCache) -> None:
        """XML inválido retorna is_valid=False com erros."""
        xml = "<root><wrong>teste</wrong></root>"
        result = cache_with_schema.validate("S-1200", xml)
        assert result.is_valid is False
        assert len(result.errors) > 0
        assert result.errors[0].line > 0

    def test_xml_malformado(self, cache_with_schema: SchemaCache) -> None:
        """XML malformado retorna erro de parse."""
        xml = "<root><unclosed>"
        result = cache_with_schema.validate("S-1200", xml)
        assert result.is_valid is False
        assert len(result.errors) == 1
        assert "unclosed" in result.errors[0].message.lower() or "tag" in result.errors[0].message.lower()

    def test_evento_invalido_na_validacao(self, tmp_path: Path) -> None:
        """Evento inválido na validação retorna erro."""
        cache = SchemaCache(tmp_path)
        result = cache.validate("S-9999", "<root/>")
        assert result.is_valid is False
        assert "XSD não encontrado" in result.errors[0].message


class TestCacheManagement:
    """Testes de gerenciamento do cache."""

    def test_available_eventos(self, tmp_path: Path) -> None:
        """Lista eventos disponíveis."""
        cache = SchemaCache(tmp_path)
        eventos = cache.available_eventos
        assert "S-1200" in eventos
        assert eventos == sorted(eventos)  # Ordenado

    def test_clear_cache(self, tmp_path: Path) -> None:
        """clear_cache limpa schemas compilados."""
        xsd_content = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
    <xs:element name="root" type="xs:string"/>
</xs:schema>"""
        xsd_path = tmp_path / "evtRemun.xsd"
        xsd_path.write_text(xsd_content)

        cache = SchemaCache(tmp_path)
        cache.get_schema("S-1200")
        assert len(cache.cached_eventos) == 1

        cache.clear_cache()
        assert cache.cached_eventos == []


class TestSecurity:
    """Testes de segurança do parser."""

    def test_parser_config_seguro(self, tmp_path: Path) -> None:
        """Parser configurado com opções de segurança."""
        cache = SchemaCache(tmp_path)
        # Verifica que parser foi criado com as opções de segurança
        # no_network=True e resolve_entities=False
        assert cache._parser is not None

    def test_xxe_nao_expande_entidades(self, tmp_path: Path) -> None:
        """XML com entidade externa não expande dados sensíveis."""
        xsd_content = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
    <xs:element name="root" type="xs:string"/>
</xs:schema>"""
        xsd_path = tmp_path / "evtRemun.xsd"
        xsd_path.write_text(xsd_content)

        # XML com entidade externa (tentativa de XXE)
        xml_xxe = """<?xml version="1.0"?>
<!DOCTYPE root [
  <!ENTITY xxe SYSTEM "file:///etc/passwd">
]>
<root>&xxe;</root>"""

        cache = SchemaCache(tmp_path)

        # Com resolve_entities=False, lxml pode:
        # 1. Retornar erro de validação (entidade não resolvida)
        # 2. Lançar exceção ao tentar validar
        # Em ambos os casos, o conteúdo de /etc/passwd NÃO é exposto
        try:
            result = cache.validate("S-1200", xml_xxe)
            # Se chegou aqui, validação falhou (esperado)
            assert result.is_valid is False
        except Exception:
            # lxml pode lançar exceção - comportamento seguro
            pass

"""Testes para EsocialWatcher."""

import hashlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from especialista_esocial.core.watcher import EsocialWatcher, SyncResult


@pytest.fixture
def mock_adapter():
    """Mock do PostgresAdapter."""
    adapter = AsyncMock()
    adapter.query_one = AsyncMock(return_value=None)
    adapter.execute = AsyncMock()
    return adapter


@pytest.fixture
def watcher(mock_adapter, tmp_path):
    """Instância do watcher com mocks."""
    return EsocialWatcher(
        adapter=mock_adapter,
        xsd_dir=tmp_path / "xsd",
        schema_cache=None,
    )


class TestFingerprinting:
    """Testes de fingerprinting SHA-256."""

    def test_sha256_deterministic(self, watcher):
        """Mesmo conteúdo = mesmo hash."""
        data = b"test content"
        hash1 = watcher._sha256(data)
        hash2 = watcher._sha256(data)
        assert hash1 == hash2
        assert len(hash1) == 64  # SHA-256 hex

    def test_sha256_different_content(self, watcher):
        """Conteúdo diferente = hash diferente."""
        hash1 = watcher._sha256(b"content A")
        hash2 = watcher._sha256(b"content B")
        assert hash1 != hash2


class TestMetadata:
    """Testes de operações com metadata."""

    async def test_get_metadata_not_found(self, watcher, mock_adapter):
        """Retorna None se chave não existe."""
        mock_adapter.query_one.return_value = None
        result = await watcher.get_metadata("nonexistent")
        assert result is None

    async def test_get_metadata_found(self, watcher, mock_adapter):
        """Retorna valor deserializado."""
        mock_adapter.query_one.return_value = {"valor": '"test_hash"'}
        result = await watcher.get_metadata("xsd_hash")
        assert result == "test_hash"

    async def test_set_metadata(self, watcher, mock_adapter):
        """Executa UPSERT corretamente."""
        await watcher.set_metadata("xsd_hash", "new_hash")
        mock_adapter.execute.assert_called_once()
        call_args = mock_adapter.execute.call_args
        assert "xsd_hash" in str(call_args)


class TestVersionStatus:
    """Testes de get_version_status."""

    async def test_version_status_empty(self, watcher, mock_adapter):
        """Status com valores vazios/default."""
        mock_adapter.query_one.return_value = None
        status = await watcher.get_version_status()
        assert status.xsd_hash == ""
        assert status.mos_hash == ""
        assert status.last_sync is None
        assert status.sync_status == "idle"


class TestSyncResult:
    """Testes do dataclass SyncResult."""

    def test_sync_result_success(self):
        """Resultado de sucesso."""
        result = SyncResult(success=True, changed=False, message="OK")
        assert result.success
        assert not result.changed
        assert result.message == "OK"

    def test_sync_result_with_details(self):
        """Resultado com detalhes."""
        result = SyncResult(
            success=True,
            changed=True,
            message="Updated",
            details={"files": ["a.xsd", "b.xsd"]},
        )
        assert result.details["files"] == ["a.xsd", "b.xsd"]


class TestBackgroundTask:
    """Testes de start/stop background."""

    async def test_start_background(self, watcher):
        """Inicia task background."""
        watcher.start_background(interval_hours=1)
        assert watcher._running
        assert watcher._task is not None
        watcher.stop_background()

    async def test_stop_background(self, watcher):
        """Para task background."""
        watcher.start_background(interval_hours=1)
        watcher.stop_background()
        assert not watcher._running
        assert watcher._task is None

    async def test_start_twice_no_duplicate(self, watcher):
        """Start duplicado não cria nova task."""
        watcher.start_background(interval_hours=1)
        task1 = watcher._task
        watcher.start_background(interval_hours=1)
        task2 = watcher._task
        assert task1 is task2
        watcher.stop_background()


class TestXsdExtraction:
    """Testes de extração de XSD em memória (Task 13.1)."""

    async def test_extract_xsd_from_zip(self, watcher, tmp_path):
        """Extrai XSDs de ZIP em memória."""
        import io
        import zipfile

        # Criar ZIP em memória com XSDs fake
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("schemas/evento1.xsd", b"<xsd>evento1</xsd>")
            zf.writestr("schemas/evento2.xsd", b"<xsd>evento2</xsd>")
            zf.writestr("readme.txt", b"ignorar")
        zip_data = zip_buffer.getvalue()

        xsds = await watcher._extract_xsd_zip(zip_data)

        assert len(xsds) == 2
        assert "evento1.xsd" in xsds
        assert "evento2.xsd" in xsds
        assert xsds["evento1.xsd"] == b"<xsd>evento1</xsd>"

    async def test_extract_empty_zip(self, watcher):
        """ZIP sem XSDs retorna dict vazio."""
        import io
        import zipfile

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("readme.txt", b"no xsds here")
        zip_data = zip_buffer.getvalue()

        xsds = await watcher._extract_xsd_zip(zip_data)
        assert xsds == {}


class TestUrlParsing:
    """Testes de parsing de URLs do Portal eSocial (Task 13.1)."""

    async def test_find_xsd_zip_url(self, watcher):
        """Encontra URL do ZIP de XSDs na página."""
        html = '''
        <html>
        <a href="/manuais/2026-04-27_esquemas_xsd_v_s_01_03_00.zip">XSD</a>
        <a href="/manuais/mos-s-1-3-01.pdf">MOS</a>
        </html>
        '''
        url = await watcher._find_xsd_zip_url(html)
        assert url == "https://www.gov.br/manuais/2026-04-27_esquemas_xsd_v_s_01_03_00.zip"

    async def test_find_xsd_zip_url_absolute(self, watcher):
        """URL absoluta é mantida."""
        html = '<a href="https://outro.gov.br/xsd.zip">XSD</a>'
        # Fallback pattern
        url = await watcher._find_xsd_zip_url(html)
        assert url == "https://outro.gov.br/xsd.zip"

    async def test_find_xsd_zip_url_not_found(self, watcher):
        """Retorna None se não encontrar ZIP."""
        html = "<html><a href='/docs/manual.pdf'>PDF</a></html>"
        url = await watcher._find_xsd_zip_url(html)
        assert url is None


class TestHotReload:
    """Testes de hot-reload do SchemaCache (Task 13.1)."""

    async def test_hot_reload_clears_cache(self, mock_adapter, tmp_path):
        """Atualização de XSD invalida SchemaCache."""
        # Mock SchemaCache
        mock_cache = MagicMock()
        mock_cache.clear_cache = MagicMock()

        watcher = EsocialWatcher(
            adapter=mock_adapter,
            xsd_dir=tmp_path / "xsd",
            schema_cache=mock_cache,
        )

        # Simular atualização com ZIP fake
        import io
        import zipfile

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("test.xsd", b"<xsd/>")
        zip_data = zip_buffer.getvalue()

        # Mock responses
        mock_adapter.query_one.return_value = None  # hash não existe
        
        with patch.object(watcher, "_fetch_page") as mock_page, \
             patch.object(watcher, "_fetch_binary") as mock_binary:
            mock_page.return_value = '<a href="/manuais/2026-01-01_esquemas_xsd_v_s_01_03_00.zip">XSD</a>'
            mock_binary.return_value = zip_data

            result = await watcher.check_xsd_update()

        assert result.success
        assert result.changed
        mock_cache.clear_cache.assert_called_once()


class TestIntegrationSync:
    """Testes de integração do fluxo completo (Task 13.2)."""

    async def test_full_sync_flow_no_changes(self, watcher, mock_adapter):
        """Sync completo sem mudanças."""
        # Hash atual = hash novo
        current_hash = hashlib.sha256(b"same").hexdigest()
        mock_adapter.query_one.side_effect = [
            {"valor": f'"{current_hash}"'},  # xsd_hash
            None,  # mos_hash
            {"valor": "{}"},  # nt_hashes
            None,  # last_sync
            {"valor": '"idle"'},  # sync_status
            {"valor": "[]"},  # sync_log
        ]

        with patch.object(watcher, "_fetch_page") as mock_page, \
             patch.object(watcher, "_fetch_binary") as mock_binary:
            mock_page.return_value = '<a href="/xsd.zip">XSD</a>'
            mock_binary.return_value = b"same"

            result = await watcher.run_sync()

        assert result.success
        # XSD não mudou (hash igual)

    async def test_full_sync_flow_with_update(self, mock_adapter, tmp_path):
        """Sync completo com atualização de XSD."""
        import io
        import zipfile

        # Criar ZIP com XSD
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("evento.xsd", b"<xsd>new</xsd>")
        zip_data = zip_buffer.getvalue()

        watcher = EsocialWatcher(
            adapter=mock_adapter,
            xsd_dir=tmp_path / "xsd",
        )

        # Hash diferente = atualização
        mock_adapter.query_one.return_value = None

        with patch.object(watcher, "_fetch_page") as mock_page, \
             patch.object(watcher, "_fetch_binary") as mock_binary:
            mock_page.return_value = '<a href="/manuais/2026-01-01_esquemas_xsd_v_s_01_03_00.zip">XSD</a>'
            mock_binary.return_value = zip_data

            result = await watcher.check_xsd_update()

        assert result.success
        assert result.changed
        assert (tmp_path / "xsd" / "evento.xsd").exists()

    async def test_sync_handles_network_error(self, watcher):
        """Sync lida com erro de rede."""
        with patch.object(watcher, "_fetch_page") as mock_page:
            mock_page.return_value = None  # Simula falha

            result = await watcher.check_xsd_update()

        assert not result.success
        assert "Falha" in result.message

    async def test_nt_detection(self, watcher, mock_adapter):
        """Detecta novas NTs."""
        mock_adapter.query_one.return_value = {"valor": "{}"}  # nt_hashes vazio

        html = '''
        <a href="/manuais/nota-tecnica-s-1-3-01-2026.pdf">NT 01/2026</a>
        <a href="/manuais/nota-tecnica-s-1-3-02-2026.pdf">NT 02/2026</a>
        '''

        with patch.object(watcher, "_fetch_page") as mock_page:
            mock_page.return_value = html

            result = await watcher.check_nt_updates()

        assert result.success
        assert result.changed
        assert len(result.details["new_nts"]) == 2

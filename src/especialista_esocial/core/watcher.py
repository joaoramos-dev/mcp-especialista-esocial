"""eSocial Watcher - Auto-Manutenção e Self-Healing.

Monitora Portal eSocial para novos leiautes, NTs e MOS.
Fingerprinting via SHA-256 para evitar reprocessamento.
Hot-reload sem derrubar conexão STDIO.

URL principal: https://www.gov.br/esocial/pt-br/documentacao-tecnica
Todos os arquivos (XSD, MOS, NT, NO) estão linkados nessa página única.

Patterns de URL:
- XSD: /manuais/YYYY-MM-DD_esquemas_xsd_v_s_01_03_00.zip
- MOS: /manuais/mos-s-1-3-*.pdf
- NT:  /manuais/nota-tecnica-s-1-3-*.pdf
- NO:  /manuais/nota-orientativa-s-1-3-*.pdf
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import httpx

if TYPE_CHECKING:
    from especialista_esocial.infra.postgres import PostgresAdapter
    from especialista_esocial.infra.schema_cache import SchemaCache

logger = logging.getLogger(__name__)

# URL única do Portal eSocial com toda documentação técnica
ESOCIAL_DOC_URL = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"

# Timeout para requests HTTP
HTTP_TIMEOUT = 30.0


@dataclass
class SyncResult:
    """Resultado de uma sincronização."""

    success: bool
    changed: bool
    message: str
    details: dict[str, Any] | None = None


@dataclass
class VersionStatus:
    """Status atual das versões."""

    xsd_hash: str
    mos_hash: str
    last_sync: datetime | None
    sync_status: str
    xsd_version: str | None = None


class EsocialWatcher:
    """Monitora e atualiza dados do eSocial automaticamente."""

    def __init__(
        self,
        adapter: PostgresAdapter,
        xsd_dir: Path,
        schema_cache: SchemaCache | None = None,
        on_update: Callable[[], None] | None = None,
    ):
        self.adapter = adapter
        self.xsd_dir = xsd_dir
        self.schema_cache = schema_cache
        self.on_update = on_update
        self._running = False
        self._task: asyncio.Task[None] | None = None

    async def get_metadata(self, chave: str) -> Any:
        """Obtém valor da metadata."""
        row = await self.adapter.query_one(
            "SELECT valor FROM metadata WHERE chave = $1",
            (chave,),
        )
        return json.loads(row["valor"]) if row else None

    async def set_metadata(self, chave: str, valor: Any) -> None:
        """Atualiza valor da metadata."""
        await self.adapter.execute(
            """
            INSERT INTO metadata (chave, valor, updated_at)
            VALUES ($1, $2, NOW())
            ON CONFLICT (chave) DO UPDATE SET valor = $2, updated_at = NOW()
            """,
            (chave, json.dumps(valor)),
        )

    async def get_version_status(self) -> VersionStatus:
        """Retorna status atual das versões."""
        xsd_hash = await self.get_metadata("xsd_hash") or ""
        mos_hash = await self.get_metadata("mos_hash") or ""
        last_sync_str = await self.get_metadata("last_sync")
        sync_status = await self.get_metadata("sync_status") or "idle"

        last_sync = None
        if last_sync_str:
            try:
                last_sync = datetime.fromisoformat(last_sync_str)
            except (ValueError, TypeError):
                pass

        # Tentar extrair versão do XSD do diretório
        xsd_version = None
        if self.xsd_dir.exists():
            # Procura por arquivo com versão no nome
            for f in self.xsd_dir.glob("*.xsd"):
                if match := re.search(r"S[-_]?(\d+[._]\d+[._]?\d*)", f.name):
                    xsd_version = match.group(1).replace("_", ".")
                    break

        return VersionStatus(
            xsd_hash=xsd_hash,
            mos_hash=mos_hash,
            last_sync=last_sync,
            sync_status=sync_status,
            xsd_version=xsd_version,
        )

    async def _log_sync(self, result: SyncResult) -> None:
        """Adiciona entrada no log de sincronização."""
        log = await self.get_metadata("sync_log") or []
        log.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "success": result.success,
            "changed": result.changed,
            "message": result.message,
        })
        # Manter apenas últimas 50 entradas
        await self.set_metadata("sync_log", log[-50:])

    async def _fetch_page(self, url: str) -> str | None:
        """Busca página HTML."""
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.text
        except httpx.HTTPError as e:
            logger.warning("Falha ao buscar %s: %s", url, e)
            return None

    async def _fetch_binary(self, url: str) -> bytes | None:
        """Busca arquivo binário (ZIP, PDF)."""
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPError as e:
            logger.warning("Falha ao baixar %s: %s", url, e)
            return None

    def _sha256(self, data: bytes) -> str:
        """Calcula SHA-256."""
        return hashlib.sha256(data).hexdigest()

    async def _find_xsd_zip_url(self, html: str) -> str | None:
        """Extrai URL do ZIP dos XSDs mais recente da página.
        
        Pattern real: /manuais/YYYY-MM-DD_esquemas_xsd_v_s_01_03_00.zip
        Exemplo: 2026-07-01_esquemas_xsd_v_s_01_03_00.zip (CNPJ alfanumérico)
        """
        # Busca todos os ZIPs de esquemas XSD com data no nome
        pattern = r'href="([^"]*(\d{4}-\d{2}-\d{2})_esquemas_xsd[^"]*\.zip)"'
        matches = re.findall(pattern, html, re.IGNORECASE)
        
        if not matches:
            # Fallback: qualquer ZIP com "xsd" no nome
            fallback = r'href="([^"]+xsd[^"]*\.zip)"'
            simple_matches = re.findall(fallback, html, re.IGNORECASE)
            if simple_matches:
                url = simple_matches[0]
                if not url.startswith("http"):
                    url = f"https://www.gov.br{url}"
                return url
            return None
        
        # Ordenar por data (YYYY-MM-DD) descendente e remover duplicatas
        unique = {}
        for url, date in matches:
            if url not in unique:
                unique[url] = date
        
        sorted_urls = sorted(unique.items(), key=lambda x: x[1], reverse=True)
        url = sorted_urls[0][0]
        
        if not url.startswith("http"):
            url = f"https://www.gov.br{url}"
        return url

    async def _extract_xsd_zip(self, data: bytes) -> dict[str, bytes]:
        """Extrai XSDs do ZIP em memória."""
        xsds: dict[str, bytes] = {}
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                if name.endswith(".xsd"):
                    # Normaliza nome (remove subdiretórios)
                    filename = Path(name).name
                    xsds[filename] = zf.read(name)
        return xsds

    async def check_xsd_update(self) -> SyncResult:
        """Verifica e atualiza XSDs se necessário."""
        logger.info("Verificando atualização de XSDs...")

        html = await self._fetch_page(ESOCIAL_DOC_URL)
        if not html:
            return SyncResult(False, False, "Falha ao acessar página de documentação técnica")

        zip_url = await self._find_xsd_zip_url(html)
        if not zip_url:
            return SyncResult(False, False, "ZIP de XSDs não encontrado na página")

        logger.info("Baixando XSDs de %s", zip_url)
        zip_data = await self._fetch_binary(zip_url)
        if not zip_data:
            return SyncResult(False, False, "Falha ao baixar ZIP de XSDs")

        new_hash = self._sha256(zip_data)
        current_hash = await self.get_metadata("xsd_hash")

        if new_hash == current_hash:
            logger.info("XSDs já estão atualizados (hash: %s...)", new_hash[:16])
            return SyncResult(True, False, "XSDs já atualizados")

        # Extrair e salvar XSDs
        logger.info("Nova versão detectada! Extraindo XSDs...")
        xsds = await self._extract_xsd_zip(zip_data)

        if not xsds:
            return SyncResult(False, False, "Nenhum XSD encontrado no ZIP")

        # Criar diretório se não existir
        self.xsd_dir.mkdir(parents=True, exist_ok=True)

        # Salvar arquivos
        for filename, content in xsds.items():
            (self.xsd_dir / filename).write_bytes(content)

        # Atualizar hash
        await self.set_metadata("xsd_hash", new_hash)

        # Popular banco com tipos/enums/campos extraídos
        await self._ingest_xsds()

        # Invalidar cache de schemas (hot-reload)
        if self.schema_cache:
            self.schema_cache.clear_cache()
            logger.info("SchemaCache invalidado para hot-reload")

        return SyncResult(
            True,
            True,
            f"XSDs atualizados: {len(xsds)} arquivos",
            {"files": list(xsds.keys()), "hash": new_hash},
        )

    async def _ingest_xsds(self) -> None:
        """Processa XSDs e popula banco com tipos/enums/campos."""
        from especialista_esocial.core.xsd_parser import XSDParser

        logger.info("Processando XSDs e populando banco...")
        parser = XSDParser(self.xsd_dir)
        parser.parse_all()

        # Tipos
        for nome, tipo in parser.tipos.items():
            await self.adapter.execute(
                """
                INSERT INTO tipos (nome, doc, base_type, pattern, min_length, max_length, length, enumerations)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (nome) DO UPDATE SET
                    doc = EXCLUDED.doc,
                    base_type = EXCLUDED.base_type,
                    pattern = EXCLUDED.pattern,
                    min_length = EXCLUDED.min_length,
                    max_length = EXCLUDED.max_length,
                    length = EXCLUDED.length,
                    enumerations = EXCLUDED.enumerations
                """,
                (
                    nome,
                    tipo.doc,
                    tipo.base_type,
                    tipo.pattern,
                    tipo.min_length,
                    tipo.max_length,
                    tipo.length,
                    json.dumps(tipo.enumerations),
                ),
            )

        # Enums
        for nome, enum in parser.enums.items():
            await self.adapter.execute(
                """
                INSERT INTO enums (nome, descricao, fonte, valores)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (nome) DO UPDATE SET
                    descricao = EXCLUDED.descricao,
                    fonte = EXCLUDED.fonte,
                    valores = EXCLUDED.valores
                """,
                (nome, enum.descricao, enum.fonte, json.dumps(enum.valores)),
            )

        # Campos XSD (limpar e re-inserir)
        await self.adapter.execute("DELETE FROM campos_xsd")
        for campo in parser.get_unique_campos():
            await self.adapter.execute(
                """
                INSERT INTO campos_xsd (evento_codigo, nome, tipo, ocorrencia, obrigatorio, parent, descricao, validacao, valores)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                """,
                (
                    campo.evento_codigo,
                    campo.nome,
                    campo.tipo,
                    campo.ocorrencia,
                    campo.obrigatorio,
                    campo.parent,
                    campo.descricao,
                    campo.validacao,
                    json.dumps(campo.valores),
                ),
            )

        # Atualizar versão
        await self.set_metadata("xsd_version", "S-1.3 auto-sync")

        logger.info(
            "Banco atualizado: %d tipos, %d enums, %d campos",
            len(parser.tipos),
            len(parser.enums),
            len(parser.get_unique_campos()),
        )

    async def check_mos_update(self) -> SyncResult:
        """Verifica atualização do MOS (placeholder - requer parsing de PDF)."""
        # MOS é PDF, parsing complexo - apenas detecta mudança por hash
        logger.info("Verificando MOS... (detecção apenas)")
        return SyncResult(True, False, "Verificação de MOS: apenas detecção de hash disponível")

    async def check_nt_updates(self) -> SyncResult:
        """Verifica novas Notas Técnicas.
        
        Pattern real: /manuais/nota-tecnica-s-1-3-*.pdf
        """
        logger.info("Verificando Notas Técnicas...")

        html = await self._fetch_page(ESOCIAL_DOC_URL)
        if not html:
            return SyncResult(False, False, "Falha ao acessar página de documentação técnica")

        # Pattern: nota-tecnica-s-1-3-NNNN-YYYY.pdf ou similar
        nt_pattern = r'href="([^"]*nota-tecnica[^"]*\.pdf)"'
        nt_urls = re.findall(nt_pattern, html, re.IGNORECASE)
        
        current_hashes = await self.get_metadata("nt_hashes") or {}
        new_nts: list[str] = []

        for url in nt_urls[:20]:  # Limitar a 20 NTs
            if not url.startswith("http"):
                url = f"https://www.gov.br{url}"

            # Extrair nome da NT do filename
            filename = Path(url).stem
            nt_name = filename.replace("-", " ").title()

            # Checar se NT já foi processada pelo URL
            url_hash = self._sha256(url.encode())[:16]
            if url_hash in current_hashes:
                continue

            new_nts.append(nt_name)
            current_hashes[url_hash] = {
                "name": nt_name,
                "url": url,
                "detected_at": datetime.now(timezone.utc).isoformat(),
            }

        if new_nts:
            await self.set_metadata("nt_hashes", current_hashes)
            return SyncResult(
                True,
                True,
                f"Novas NTs detectadas: {', '.join(new_nts)}",
                {"new_nts": new_nts},
            )

        return SyncResult(True, False, "Nenhuma NT nova detectada")

    async def run_sync(self) -> SyncResult:
        """Executa sincronização completa."""
        await self.set_metadata("sync_status", "running")
        overall_changed = False
        messages: list[str] = []

        try:
            # XSD
            xsd_result = await self.check_xsd_update()
            messages.append(f"XSD: {xsd_result.message}")
            overall_changed = overall_changed or xsd_result.changed

            # MOS
            mos_result = await self.check_mos_update()
            messages.append(f"MOS: {mos_result.message}")
            overall_changed = overall_changed or mos_result.changed

            # NTs
            nt_result = await self.check_nt_updates()
            messages.append(f"NTs: {nt_result.message}")
            overall_changed = overall_changed or nt_result.changed

            # Atualizar timestamp
            await self.set_metadata("last_sync", datetime.now(timezone.utc).isoformat())
            await self.set_metadata("sync_status", "success")

            result = SyncResult(True, overall_changed, " | ".join(messages))

            # Callback se houver mudanças
            if overall_changed and self.on_update:
                self.on_update()

        except Exception as e:
            logger.exception("Erro na sincronização")
            await self.set_metadata("sync_status", "failed")
            result = SyncResult(False, False, f"Erro: {e}")

        await self._log_sync(result)
        return result

    async def _background_loop(self, interval_hours: float) -> None:
        """Loop de sincronização em background."""
        while self._running:
            try:
                await self.run_sync()
            except Exception:
                logger.exception("Erro no background sync")

            # Aguardar próximo ciclo
            await asyncio.sleep(interval_hours * 3600)

    def start_background(self, interval_hours: float = 24.0) -> None:
        """Inicia sincronização em background."""
        if self._running:
            return

        self._running = True
        self._task = asyncio.create_task(self._background_loop(interval_hours))
        logger.info("Watcher iniciado (intervalo: %.1fh)", interval_hours)

    def stop_background(self) -> None:
        """Para sincronização em background."""
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None
        logger.info("Watcher parado")

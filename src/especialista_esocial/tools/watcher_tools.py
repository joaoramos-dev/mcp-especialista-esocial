"""MCP Tools para gerenciamento do Watcher.

Tools expostas:
- trigger_esocial_update: Solicita checagem/atualização manual
- get_esocial_version_status: Consulta versão/hash atual e última sincronização
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from especialista_esocial.core.watcher import EsocialWatcher


def register_watcher_tools(
    server: FastMCP,
    get_watcher: Callable[[], EsocialWatcher | None],
) -> None:
    """Registra tools de gerenciamento do watcher."""

    @server.tool()
    async def trigger_esocial_update() -> str:
        """Solicita checagem e atualização manual do eSocial.

        Verifica Portal eSocial por novos XSDs, MOS e NTs.
        Se detectar mudanças, atualiza banco e invalida caches.

        Returns:
            Resultado da sincronização com detalhes das mudanças.
        """
        watcher = get_watcher()
        if not watcher:
            return "❌ Watcher não inicializado. Configure XSD_DIR e reinicie o servidor."

        result = await watcher.run_sync()

        if not result.success:
            return f"❌ Falha na sincronização: {result.message}"

        if result.changed:
            details = ""
            if result.details:
                if files := result.details.get("files"):
                    details = f"\nArquivos: {len(files)}"
                if new_nts := result.details.get("new_nts"):
                    details += f"\nNovas NTs: {', '.join(new_nts)}"
            return f"✅ Atualização concluída com mudanças!\n{result.message}{details}"

        return f"✅ Verificação concluída. Nenhuma mudança detectada.\n{result.message}"

    @server.tool()
    async def get_esocial_version_status() -> str:
        """Consulta versão e status atual do eSocial Knowledge.

        Retorna hash dos XSDs, versão do leiaute, data da última
        sincronização e status do watcher.

        Returns:
            Status formatado com versão, hashes e timestamps.
        """
        watcher = get_watcher()
        if not watcher:
            return "❌ Watcher não inicializado."

        status = await watcher.get_version_status()

        lines = [
            "📊 **Status eSocial Knowledge**",
            "",
            f"**Versão XSD:** {status.xsd_version or 'desconhecida'}",
            f"**Hash XSD:** {status.xsd_hash[:16]}..." if status.xsd_hash else "**Hash XSD:** não disponível",
            f"**Hash MOS:** {status.mos_hash[:16]}..." if status.mos_hash else "**Hash MOS:** não disponível",
            "",
            f"**Última sincronização:** {status.last_sync.isoformat() if status.last_sync else 'nunca'}",
            f"**Status:** {status.sync_status}",
            "",
            "→ Use `trigger_esocial_update()` para forçar atualização",
        ]

        return "\n".join(lines)

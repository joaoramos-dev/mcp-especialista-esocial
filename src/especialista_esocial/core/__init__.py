"""Core domain: repository, watcher, parser."""

from especialista_esocial.core.repository import EsocialRepository
from especialista_esocial.core.watcher import EsocialWatcher, SyncResult

__all__ = ["EsocialRepository", "EsocialWatcher", "SyncResult"]

"""Originais guardados por hash, fora do banco (docs/arquitetura.md, Q9)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


class PastaOriginais:
    """`raiz/ab/cd/<sha256>.<ext>`. Escrever o mesmo hash duas vezes não faz nada."""

    def __init__(self, raiz: Path | str) -> None:
        self.raiz = Path(raiz)

    @staticmethod
    def caminho_relativo(sha256: str, ext: str) -> str:
        nome = f"{sha256}.{ext}" if ext else sha256
        return f"{sha256[:2]}/{sha256[2:4]}/{nome}"

    def salvar(self, sha256: str, ext: str, conteudo: bytes) -> str:
        relativo = self.caminho_relativo(sha256, ext)
        destino = self.raiz / relativo
        if destino.exists():
            return relativo
        destino.parent.mkdir(parents=True, exist_ok=True)
        # escrita atômica: arquivo temporário na mesma pasta + rename
        fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(conteudo)
            os.replace(tmp, destino)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return relativo

    def ler(self, relativo: str) -> bytes:
        return (self.raiz / relativo).read_bytes()

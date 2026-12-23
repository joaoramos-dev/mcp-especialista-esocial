"""Schema compacto das tools: o que o cliente recebe a cada turno, sem mudar a validação.

O Pydantic descreve todo parâmetro opcional como `anyOf: [{tipo}, {null}]` com `default: null`, e o
cliente paga esses tokens em todo turno. Aqui o schema anunciado vira só o tipo; quem valida os
argumentos continua sendo a assinatura da função, no servidor.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastmcp.server.transforms import Transform
from fastmcp.tools import Tool


def compactar(schema: dict[str, Any]) -> dict[str, Any]:
    propriedades = {}
    for nome, p in schema.get("properties", {}).items():
        p = dict(p)
        variantes = p.get("anyOf")
        if variantes and len(variantes) == 2 and {"type": "null"} in variantes:
            p.pop("anyOf")
            p = {**next(v for v in variantes if v != {"type": "null"}), **p}
        if p.get("default", ...) is None:
            p.pop("default")
        p.pop("title", None)
        propriedades[nome] = p
    compacto = {k: v for k, v in schema.items() if k not in ("additionalProperties", "title")}
    compacto["properties"] = propriedades
    return compacto


class SchemaCompacto(Transform):
    async def list_tools(self, tools: Sequence[Tool]) -> Sequence[Tool]:
        return [t.model_copy(update={"parameters": compactar(t.parameters)}) for t in tools]

"""Parser de XSDs do eSocial.

Extrai tipos, enums e campos dos arquivos XSD.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

XS = "{http://www.w3.org/2001/XMLSchema}"

# Mapeamento arquivo → código evento
EVENTO_MAPPING = {
    "evtInfoEmpregador": "S-1000",
    "evtTabEstab": "S-1005",
    "evtTabRubrica": "S-1010",
    "evtTabLotacao": "S-1020",
    "evtTabProcesso": "S-1070",
    "evtRemun": "S-1200",
    "evtRmnRPPS": "S-1202",
    "evtBenPrRP": "S-1207",
    "evtPgtos": "S-1210",
    "evtComProd": "S-1260",
    "evtContratAvNP": "S-1270",
    "evtInfoComplPer": "S-1280",
    "evtReabreEvPer": "S-1298",
    "evtFechaEvPer": "S-1299",
    "evtAdmPrelim": "S-2190",
    "evtAdmissao": "S-2200",
    "evtAltCadastral": "S-2205",
    "evtAltContratual": "S-2206",
    "evtAfastTemp": "S-2230",
    "evtExpRisco": "S-2240",
    "evtDeslig": "S-2299",
    "evtTSVInicio": "S-2300",
    "evtTSVAltContr": "S-2306",
    "evtTSVTermino": "S-2399",
    "evtCdBenefIn": "S-2400",
    "evtCdBenefAlt": "S-2405",
    "evtCdBenTerm": "S-2416",
    "evtReintegr": "S-2418",
    "evtProcTrab": "S-2500",
    "evtContProc": "S-2501",
    "evtExclusao": "S-3000",
    "evtBasesTrab": "S-5001",
    "evtIrrfBenef": "S-5002",
    "evtBasesFGTS": "S-5003",
}


@dataclass
class TipoXSD:
    """Tipo simples extraído do XSD."""

    nome: str
    doc: str | None = None
    base_type: str | None = None
    pattern: str | None = None
    min_length: int | None = None
    max_length: int | None = None
    length: int | None = None
    enumerations: list[dict] = field(default_factory=list)


@dataclass
class CampoXSD:
    """Campo extraído do XSD."""

    evento_codigo: str
    nome: str
    tipo: str  # G (grupo), E (elemento), A (atributo)
    ocorrencia: str
    obrigatorio: bool
    parent: str
    descricao: str
    validacao: str
    valores: list[dict] = field(default_factory=list)


@dataclass
class EnumXSD:
    """Enumeração extraída do XSD."""

    nome: str
    descricao: str
    fonte: str
    valores: list[dict] = field(default_factory=list)


class XSDParser:
    """Parser de arquivos XSD do eSocial."""

    def __init__(self, xsd_dir: Path):
        self.xsd_dir = xsd_dir
        self.tipos: dict[str, TipoXSD] = {}
        self.campos: list[CampoXSD] = []
        self.enums: dict[str, EnumXSD] = {}

    def _get_doc(self, elem: ET.Element) -> str:
        """Extrai documentação do elemento."""
        ann = elem.find(f"{XS}annotation")
        if ann is None:
            return ""
        doc = ann.find(f"{XS}documentation")
        return doc.text.strip() if doc is not None and doc.text else ""

    def _parse_restriction(self, rest: ET.Element) -> dict:
        """Extrai restrições de um simpleType."""
        info = {"base": rest.get("base", "").replace("xs:", "")}

        for child in rest:
            tag = child.tag.replace(XS, "")
            val = child.get("value")
            if tag == "minLength":
                info["minLength"] = int(val) if val else None
            elif tag == "maxLength":
                info["maxLength"] = int(val) if val else None
            elif tag == "length":
                info["length"] = int(val) if val else None
            elif tag == "pattern":
                info["pattern"] = val
            elif tag == "enumeration":
                if "enumerations" not in info:
                    info["enumerations"] = []
                doc = self._get_doc(child)
                info["enumerations"].append({"valor": val, "desc": doc})

        return info

    def parse_tipos(self, content: str, filename: str) -> None:
        """Processa arquivo tipos.xsd."""
        root = ET.fromstring(content)

        for st in root.findall(f"{XS}simpleType"):
            name = st.get("name")
            if not name:
                continue

            doc = self._get_doc(st)
            rest = st.find(f"{XS}restriction")

            tipo = TipoXSD(nome=name, doc=doc or None)

            if rest is not None:
                info = self._parse_restriction(rest)
                tipo.base_type = info.get("base")
                tipo.pattern = info.get("pattern")
                tipo.min_length = info.get("minLength")
                tipo.max_length = info.get("maxLength")
                tipo.length = info.get("length")
                tipo.enumerations = info.get("enumerations", [])

                # Se tem enumerations, criar enum separado
                if tipo.enumerations:
                    enum = EnumXSD(
                        nome=name,
                        descricao=doc or "",
                        fonte=filename,
                        valores=tipo.enumerations,
                    )
                    self.enums[name] = enum

            self.tipos[name] = tipo

    def _extract_evento_codigo(self, filename: str) -> str | None:
        """Extrai código do evento do nome do arquivo."""
        base = filename.replace(".xsd", "")
        return EVENTO_MAPPING.get(base)

    def parse_evento(self, content: str, filename: str) -> None:
        """Processa arquivo de evento XSD."""
        evento_codigo = self._extract_evento_codigo(filename)
        if not evento_codigo:
            return

        root = ET.fromstring(content)

        def walk(elem: ET.Element, parent: str, depth: int) -> None:
            for child in elem:
                tag = child.tag.replace(XS, "")

                if tag == "element":
                    name = child.get("name")
                    if not name:
                        continue

                    min_occ = child.get("minOccurs", "1")
                    max_occ = child.get("maxOccurs", "1")

                    # Determinar tipo (G=grupo, E=elemento)
                    has_complex = child.find(f"{XS}complexType") is not None
                    tipo = "G" if has_complex else "E"

                    occ = f"{min_occ}..{max_occ}" if min_occ != "1" or max_occ != "1" else "1..1"
                    obrig = min_occ != "0"

                    doc = self._get_doc(child)

                    # Extrair validação inline
                    validacao = ""
                    valores = []
                    st = child.find(f"{XS}simpleType")
                    if st is not None:
                        rest = st.find(f"{XS}restriction")
                        if rest is not None:
                            info = self._parse_restriction(rest)
                            if info.get("pattern"):
                                validacao = f"pattern: {info['pattern']}"
                            valores = info.get("enumerations", [])

                    campo = CampoXSD(
                        evento_codigo=evento_codigo,
                        nome=name,
                        tipo=tipo,
                        ocorrencia=occ,
                        obrigatorio=obrig,
                        parent=parent,
                        descricao=doc,
                        validacao=validacao,
                        valores=valores,
                    )
                    self.campos.append(campo)

                    # Recursão para filhos
                    if has_complex:
                        ct = child.find(f"{XS}complexType")
                        walk(ct, name, depth + 1)

                elif tag in ("complexType", "sequence", "choice", "all"):
                    walk(child, parent, depth)

        # Começar do elemento raiz
        for elem in root.findall(f"{XS}element"):
            walk(elem, "", 0)

    def parse_all(self) -> None:
        """Processa todos os XSDs do diretório."""
        for xsd_file in sorted(self.xsd_dir.glob("*.xsd")):
            if xsd_file.name == "xmldsig-core-schema.xsd":
                continue

            content = xsd_file.read_text(encoding="utf-8-sig")

            if "tipos" in xsd_file.name.lower():
                self.parse_tipos(content, xsd_file.name)
            elif xsd_file.name.startswith("evt"):
                self.parse_evento(content, xsd_file.name)

    def get_unique_campos(self) -> list[CampoXSD]:
        """Retorna campos sem duplicatas."""
        seen = set()
        unique = []
        for campo in self.campos:
            key = (campo.evento_codigo, campo.nome, campo.parent)
            if key not in seen:
                seen.add(key)
                unique.append(campo)
        return unique

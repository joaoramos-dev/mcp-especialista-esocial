"""XSD structure models."""

from pydantic import BaseModel, ConfigDict


class CampoXSD(BaseModel):
    """Campo da estrutura XSD de um evento."""

    nome: str
    tipo: str  # G (grupo), E (elemento), A (atributo)
    ocorrencia: str  # 0..1, 1..1, 0..n
    obrig: str  # Sim/Não
    parent: str
    desc: str
    validacao: str
    valores: list[dict]  # enums inline

    model_config = ConfigDict(frozen=True)


class TipoModel(BaseModel):
    """Tipo XSD com patterns e restrições."""

    nome: str  # TS_cpfTrab, T_ideEvento
    doc: str | None
    base_type: str | None
    pattern: str | None
    min_length: int | None
    max_length: int | None
    length: int | None
    enumerations: list[dict]

    model_config = ConfigDict(frozen=True)


class TipoSummary(BaseModel):
    """Resumo de tipo para listagem."""

    nome: str
    base_type: str | None

    model_config = ConfigDict(frozen=True)


class EnumModel(BaseModel):
    """Enumeração XSD."""

    nome: str
    desc: str | None
    fonte: str | None  # XSD file of origin
    valores: list[dict]  # [{valor, desc}, ...]

    model_config = ConfigDict(frozen=True)


class EnumSummary(BaseModel):
    """Resumo de enum para listagem."""

    nome: str
    desc: str | None

    model_config = ConfigDict(frozen=True)

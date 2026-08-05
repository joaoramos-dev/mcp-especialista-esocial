"""XML validation models."""

from pydantic import BaseModel, ConfigDict


class ValidationError(BaseModel):
    """Erro de validação XSD."""

    line: int
    message: str

    model_config = ConfigDict(frozen=True)


class ValidationResult(BaseModel):
    """Resultado de validação XML."""

    is_valid: bool
    errors: list[ValidationError]

    model_config = ConfigDict(frozen=True)

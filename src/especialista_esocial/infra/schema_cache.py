"""SchemaCache - Cache de schemas XSD compilados para validação XML.

Lazy-load: schemas são compilados apenas no primeiro uso.
Segurança: lxml configurado com no_network=True, resolve_entities=False.

Requirements: 15.6, 15.7, 18.2, 19.2
"""

from pathlib import Path

from lxml import etree

from especialista_esocial.models import ValidationError, ValidationResult

# Mapeamento evento eSocial -> arquivo XSD
# Baseado na convenção: S-XXXX -> evtNome.xsd
EVENTO_TO_XSD: dict[str, str] = {
    "S-1000": "evtInfoEmpregador.xsd",
    "S-1005": "evtTabEstab.xsd",
    "S-1010": "evtTabRubrica.xsd",
    "S-1020": "evtTabLotacao.xsd",
    "S-1070": "evtTabProcesso.xsd",
    "S-1200": "evtRemun.xsd",
    "S-1202": "evtRmnRPPS.xsd",
    "S-1207": "evtBenPrRP.xsd",
    "S-1210": "evtPgtos.xsd",
    "S-1260": "evtComProd.xsd",
    "S-1270": "evtContratAvNP.xsd",
    "S-1280": "evtInfoComplPer.xsd",
    "S-1298": "evtReabreEvPer.xsd",
    "S-1299": "evtFechaEvPer.xsd",
    "S-2190": "evtAdmPrelim.xsd",
    "S-2200": "evtAdmissao.xsd",
    "S-2205": "evtAltCadastral.xsd",
    "S-2206": "evtAltContratual.xsd",
    "S-2210": "evtCAT.xsd",
    "S-2220": "evtMonit.xsd",
    "S-2230": "evtAfastTemp.xsd",
    "S-2231": "evtCessao.xsd",
    "S-2240": "evtExpRisco.xsd",
    "S-2250": "evtAvPrevio.xsd",  # ponytail: removido S-1.3, mantido pra compatibilidade
    "S-2298": "evtReintegr.xsd",
    "S-2299": "evtDeslig.xsd",
    "S-2300": "evtTSVInicio.xsd",
    "S-2306": "evtTSVAltContr.xsd",
    "S-2399": "evtTSVTermino.xsd",
    "S-2400": "evtCdBenefIn.xsd",
    "S-2405": "evtCdBenefAlt.xsd",
    "S-2410": "evtCdBenIn.xsd",
    "S-2416": "evtCdBenAlt.xsd",
    "S-2418": "evtReativBen.xsd",
    "S-2420": "evtCdBenTerm.xsd",
    "S-2500": "evtProcTrab.xsd",
    "S-2501": "evtContProc.xsd",
    "S-3000": "evtExclusao.xsd",
    "S-3500": "evtExcProcTrab.xsd",
    "S-5001": "totContrANFS.xsd",
    "S-5002": "totContrIRRF.xsd",
    "S-5003": "totContrCS.xsd",
    "S-5011": "totContribSocial.xsd",
    "S-5012": "totContribIRRF.xsd",
    "S-5013": "totFGTS.xsd",
    "S-5501": "totContrProcTrab.xsd",
    "S-8299": "evtBaixa.xsd",
}


class SchemaCache:
    """Cache de schemas XSD compilados.

    Schemas são compilados apenas no primeiro uso (lazy-load).
    Parser configurado para prevenir XXE e acesso à rede.
    """

    def __init__(self, xsd_dir: Path):
        """Inicializa cache.

        Args:
            xsd_dir: Diretório contendo arquivos .xsd
        """
        self.xsd_dir = xsd_dir
        self._cache: dict[str, etree.XMLSchema] = {}
        self._parser = etree.XMLParser(
            no_network=True,
            resolve_entities=False,
        )

    def get_schema(self, evento: str) -> etree.XMLSchema:
        """Obtém schema compilado do cache ou compila.

        Args:
            evento: Código do evento (ex: S-1200)

        Returns:
            Schema XSD compilado

        Raises:
            ValueError: Evento desconhecido ou XSD não encontrado
        """
        # Normaliza código (aceita s-1200 ou S-1200)
        evento = evento.upper()

        if evento not in self._cache:
            self._cache[evento] = self._compile_schema(evento)
        return self._cache[evento]

    def _compile_schema(self, evento: str) -> etree.XMLSchema:
        """Compila schema XSD do evento.

        Args:
            evento: Código do evento normalizado

        Returns:
            Schema compilado

        Raises:
            ValueError: Evento desconhecido ou arquivo não encontrado
        """
        xsd_file = EVENTO_TO_XSD.get(evento)
        if not xsd_file:
            eventos_disponiveis = ", ".join(sorted(EVENTO_TO_XSD.keys())[:10])
            raise ValueError(
                f"XSD não encontrado para {evento}. "
                f"Eventos disponíveis: {eventos_disponiveis}..."
            )

        xsd_path = self.xsd_dir / xsd_file
        if not xsd_path.exists():
            raise ValueError(f"Arquivo XSD não encontrado: {xsd_path}")

        doc = etree.parse(str(xsd_path), parser=self._parser)
        return etree.XMLSchema(doc)

    def validate(self, evento: str, xml: str) -> ValidationResult:
        """Valida XML contra schema do evento.

        Args:
            evento: Código do evento (ex: S-1200)
            xml: Conteúdo XML como string

        Returns:
            ValidationResult com is_valid e lista de erros
        """
        # Parse XML (pode falhar se malformado)
        try:
            doc = etree.fromstring(xml.encode("utf-8"), parser=self._parser)
        except etree.XMLSyntaxError as e:
            return ValidationResult(
                is_valid=False,
                errors=[ValidationError(line=e.lineno or 0, message=str(e))],
            )

        # Obtém schema (pode falhar se evento inválido)
        try:
            schema = self.get_schema(evento)
        except ValueError as e:
            return ValidationResult(
                is_valid=False,
                errors=[ValidationError(line=0, message=str(e))],
            )

        # Valida
        is_valid = schema.validate(doc)

        if is_valid:
            return ValidationResult(is_valid=True, errors=[])

        # Coleta erros
        errors = [
            ValidationError(line=e.line, message=e.message)
            for e in schema.error_log
        ]
        return ValidationResult(is_valid=False, errors=errors)

    @property
    def cached_eventos(self) -> list[str]:
        """Lista eventos com schema em cache."""
        return list(self._cache.keys())

    @property
    def available_eventos(self) -> list[str]:
        """Lista todos eventos com XSD mapeado."""
        return sorted(EVENTO_TO_XSD.keys())

    def clear_cache(self) -> None:
        """Limpa cache de schemas compilados."""
        self._cache.clear()

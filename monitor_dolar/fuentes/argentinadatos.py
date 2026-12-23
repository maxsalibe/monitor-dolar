"""Fuente ArgentinaDatos (https://api.argentinadatos.com/v1/cotizaciones/dolares).

A diferencia de DolarApi, que da el valor del momento, trae la historia completa con un
valor por día y tipo de dólar. Los nombres de los tipos coinciden con los de DolarApi.

Ejemplo de un elemento de la respuesta:
    {"casa": "blue", "compra": 1685, "venta": 1705, "fecha": "2026-12-21"}
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from monitor_dolar.fuentes.modelo import CotizacionDiaria, ErrorDeFuente
from monitor_dolar.http_client import ClienteHttp, ErrorHttp

logger = logging.getLogger(__name__)

FUENTE = "argentinadatos"

# La respuesta tiene decenas de miles de elementos: si cambiara el formato, registrar
# cada uno llenaría el log. Se detallan los primeros y del resto queda el total.
MAXIMO_DETALLE = 5


def obtener_historico(cliente: ClienteHttp, base_url: str) -> list[CotizacionDiaria]:
    """Descarga la historia completa. Lanza ErrorDeFuente si no se puede usar."""
    try:
        datos = cliente.get_json(f"{base_url}/cotizaciones/dolares")
    except ErrorHttp as error:
        raise ErrorDeFuente(f"{FUENTE}: {error}") from error

    return parsear_respuesta(datos)


def parsear_respuesta(datos: Any) -> list[CotizacionDiaria]:
    """Convierte la respuesta en cotizaciones diarias. Descarta solo los elementos inválidos."""
    if not isinstance(datos, list):
        raise ErrorDeFuente(f"{FUENTE}: se esperaba una lista, se recibió {type(datos).__name__}")

    cotizaciones: list[CotizacionDiaria] = []
    descartados = 0
    for elemento in datos:
        try:
            cotizaciones.append(_parsear_elemento(elemento))
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            descartados += 1
            if descartados <= MAXIMO_DETALLE:
                logger.warning(
                    "%s: se descarta un elemento inválido (%s): %r", FUENTE, error, elemento
                )

    if not cotizaciones:
        raise ErrorDeFuente(f"{FUENTE}: ninguna cotización válida ({len(datos)} recibidos)")

    logger.info("%s: %d cotizaciones válidas, %d descartadas", FUENTE, len(cotizaciones), descartados)
    return cotizaciones


def _parsear_elemento(elemento: dict[str, Any]) -> CotizacionDiaria:
    return CotizacionDiaria(
        fuente=FUENTE,
        tipo=elemento["casa"],
        compra=elemento.get("compra"),
        venta=elemento.get("venta"),
        fecha=date.fromisoformat(elemento["fecha"]),
    )

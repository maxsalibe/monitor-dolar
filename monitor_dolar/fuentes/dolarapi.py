"""Fuente DolarApi (https://dolarapi.com/v1/dolares).

Ejemplo de un elemento de la respuesta:
    {"moneda": "USD", "casa": "blue", "nombre": "Blue", "compra": 1670, "venta": 1690,
     "fechaActualizacion": "2026-12-20T12:03:00.000Z"}

Traducción al formato común:
    casa               -> tipo  ("oficial", "blue", "bolsa" = MEP, "contadoconliqui" = CCL...)
    compra / venta     -> compra / venta
    fechaActualizacion -> fecha_actualizacion (convertida a UTC)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from monitor_dolar.fuentes.modelo import Cotizacion, ErrorDeFuente
from monitor_dolar.http_client import ClienteHttp, ErrorHttp

logger = logging.getLogger(__name__)

FUENTE = "dolarapi"


def obtener_cotizaciones(
    cliente: ClienteHttp, base_url: str, fecha_consulta: datetime
) -> list[Cotizacion]:
    """Consulta DolarApi y devuelve las cotizaciones válidas.

    `fecha_consulta` la decide quien llama, no esta función: así todas las fuentes de
    una misma ejecución comparten el mismo instante, y los tests pueden fijarlo.

    Lanza ErrorDeFuente si falla la red o si no se obtiene ninguna cotización válida.
    """
    url = f"{base_url}/dolares"
    try:
        datos = cliente.get_json(url)
    except ErrorHttp as error:
        raise ErrorDeFuente(f"{FUENTE}: {error}") from error

    return parsear_respuesta(datos, fecha_consulta)


def parsear_respuesta(datos: Any, fecha_consulta: datetime) -> list[Cotizacion]:
    """Convierte la respuesta JSON en cotizaciones.

    Un elemento inválido se registra y se descarta: que falle uno (por ejemplo, un tipo
    nuevo con un formato raro) no debería impedir guardar los demás.
    Pero si la respuesta entera no tiene la forma esperada, o no queda ninguna
    cotización válida, es un error de la fuente y se informa como tal.
    """
    if not isinstance(datos, list):
        raise ErrorDeFuente(f"{FUENTE}: se esperaba una lista, se recibió {type(datos).__name__}")

    cotizaciones: list[Cotizacion] = []
    for elemento in datos:
        try:
            cotizaciones.append(_parsear_elemento(elemento, fecha_consulta))
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            logger.warning("%s: se descarta un elemento inválido (%s): %r", FUENTE, error, elemento)

    descartados = len(datos) - len(cotizaciones)
    if not cotizaciones:
        raise ErrorDeFuente(
            f"{FUENTE}: ninguna cotización válida ({len(datos)} recibidos, {descartados} descartados)"
        )

    logger.info("%s: %d cotizaciones válidas, %d descartadas", FUENTE, len(cotizaciones), descartados)
    return cotizaciones


def _parsear_elemento(elemento: dict[str, Any], fecha_consulta: datetime) -> Cotizacion:
    """Traduce un elemento. Si le falta algo o algo es inválido, lanza una excepción."""
    return Cotizacion(
        fuente=FUENTE,
        tipo=elemento["casa"],
        compra=elemento.get("compra"),
        venta=elemento.get("venta"),
        fecha_consulta=fecha_consulta,
        fecha_actualizacion=_parsear_fecha(elemento["fechaActualizacion"]),
    )


def _parsear_fecha(texto: str) -> datetime:
    """'2026-12-20T12:03:00.000Z' -> datetime en UTC.

    Desde Python 3.11, fromisoformat entiende la 'Z' y los milisegundos.
    Si el texto no trae zona horaria, queda sin zona y Cotizacion lo rechaza.
    """
    fecha = datetime.fromisoformat(texto)
    return fecha.astimezone(timezone.utc) if fecha.tzinfo else fecha

"""Tests de la fuente DolarApi. Sin red: usan respuestas de ejemplo."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import pytest

from monitor_dolar.fuentes import dolarapi
from monitor_dolar.fuentes.modelo import ErrorDeFuente
from monitor_dolar.http_client import ErrorHttp

CONSULTA = datetime(2026, 12, 20, 12, 30, tzinfo=timezone.utc)

# Extracto de una respuesta real de https://dolarapi.com/v1/dolares (20/12/2026).
RESPUESTA_REAL = [
    {"moneda": "USD", "casa": "oficial", "nombre": "Oficial", "compra": 1600, "venta": 1650,
     "fechaActualizacion": "2026-12-18T18:55:00.000Z"},
    {"moneda": "USD", "casa": "blue", "nombre": "Blue", "compra": 1670, "venta": 1690,
     "fechaActualizacion": "2026-12-20T12:03:00.000Z"},
    {"moneda": "USD", "casa": "bolsa", "nombre": "Bolsa", "compra": 1655.5, "venta": 1661.3,
     "fechaActualizacion": "2026-12-20T12:03:00.000Z"},
]


class ClienteFalso:
    """Reemplaza a ClienteHttp: devuelve datos fijos o lanza un error, y anota la URL pedida."""

    def __init__(self, respuesta=None, error: Exception | None = None) -> None:
        self.respuesta = respuesta
        self.error = error
        self.urls: list[str] = []

    def get_json(self, url: str):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.respuesta


def test_traduce_la_respuesta_real():
    cotizaciones = dolarapi.parsear_respuesta(RESPUESTA_REAL, CONSULTA)

    assert [c.tipo for c in cotizaciones] == ["oficial", "blue", "bolsa"]
    bolsa = cotizaciones[2]
    assert bolsa.fuente == "dolarapi"
    assert (bolsa.compra, bolsa.venta) == (1655.5, 1661.3)
    assert bolsa.fecha_consulta == CONSULTA
    assert bolsa.fecha_actualizacion == datetime(2026, 12, 20, 12, 3, tzinfo=timezone.utc)


def test_convierte_fechas_con_otra_zona_a_utc():
    elemento = dict(RESPUESTA_REAL[0], fechaActualizacion="2026-12-18T15:55:00-03:00")

    [cotizacion] = dolarapi.parsear_respuesta([elemento], CONSULTA)

    assert cotizacion.fecha_actualizacion == datetime(2026, 12, 18, 18, 55, tzinfo=timezone.utc)
    assert cotizacion.fecha_actualizacion.tzinfo == timezone.utc


def test_acepta_compra_nula():
    elemento = dict(RESPUESTA_REAL[0], compra=None)

    [cotizacion] = dolarapi.parsear_respuesta([elemento], CONSULTA)

    assert cotizacion.compra is None


@pytest.mark.parametrize(
    "elemento_roto",
    [
        {"compra": 1, "venta": 2, "fechaActualizacion": "2026-12-20T12:03:00Z"},  # sin casa
        {"casa": "blue", "compra": 1, "venta": 2},  # sin fecha
        {"casa": "blue", "compra": 1, "venta": 2, "fechaActualizacion": "ayer"},  # fecha ilegible
        {"casa": "blue", "compra": 1, "venta": 2, "fechaActualizacion": "2026-12-20T12:03:00"},  # sin zona
        {"casa": "blue", "compra": "1670", "venta": 2, "fechaActualizacion": "2026-12-20T12:03:00Z"},
        {"casa": "blue", "compra": None, "venta": None, "fechaActualizacion": "2026-12-20T12:03:00Z"},
        {"casa": "blue", "compra": -1, "venta": 2, "fechaActualizacion": "2026-12-20T12:03:00Z"},
        "no soy un diccionario",
        None,
    ],
)
def test_descarta_solo_el_elemento_invalido(elemento_roto, caplog):
    with caplog.at_level(logging.WARNING):
        cotizaciones = dolarapi.parsear_respuesta([*RESPUESTA_REAL, elemento_roto], CONSULTA)

    assert len(cotizaciones) == 3
    assert "se descarta un elemento inválido" in caplog.text


@pytest.mark.parametrize("datos", [{"error": "algo"}, "texto", None])
def test_respuesta_que_no_es_lista(datos):
    with pytest.raises(ErrorDeFuente, match="se esperaba una lista"):
        dolarapi.parsear_respuesta(datos, CONSULTA)


@pytest.mark.parametrize("datos", [[], [{"casa": "blue"}]])
def test_sin_ninguna_cotizacion_valida_es_un_error(datos):
    with pytest.raises(ErrorDeFuente, match="ninguna cotización válida"):
        dolarapi.parsear_respuesta(datos, CONSULTA)


def test_obtener_consulta_la_url_correcta():
    cliente = ClienteFalso(respuesta=RESPUESTA_REAL)

    cotizaciones = dolarapi.obtener_cotizaciones(cliente, "https://dolarapi.com/v1", CONSULTA)

    assert cliente.urls == ["https://dolarapi.com/v1/dolares"]
    assert len(cotizaciones) == 3


def test_un_error_http_se_informa_como_error_de_la_fuente():
    cliente = ClienteFalso(error=ErrorHttp("HTTP 503 al consultar ..."))

    with pytest.raises(ErrorDeFuente, match="dolarapi: HTTP 503") as info:
        dolarapi.obtener_cotizaciones(cliente, "https://dolarapi.com/v1", CONSULTA)

    # La causa original queda encadenada, para el traceback del log.
    assert isinstance(info.value.__cause__, ErrorHttp)

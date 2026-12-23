"""Tests del histórico diario: fuente ArgentinaDatos, tabla y actualización. Sin red."""

from __future__ import annotations

import logging
from contextlib import closing
from datetime import date, datetime, timezone

import pytest

from monitor_dolar import db, historico
from monitor_dolar.config import cargar_config
from monitor_dolar.fuentes import argentinadatos
from monitor_dolar.fuentes.modelo import CotizacionDiaria, ErrorDeFuente
from monitor_dolar.http_client import ErrorHttp

# Elementos reales de la API (el último es un tipo que dejó de publicarse, sin compra).
RESPUESTA = [
    {"casa": "blue", "compra": 1685, "venta": 1705, "fecha": "2026-12-21"},
    {"casa": "tarjeta", "compra": 2086.5, "venta": 2151.5, "fecha": "2026-12-21"},
    {"casa": "solidario", "compra": None, "venta": 700.88, "fecha": "2023-12-13"},
]
MEDIODIA_22 = datetime(2026, 12, 22, 15, 0, tzinfo=timezone.utc)


class ClienteFalso:
    def __init__(self, respuesta=None, error: Exception | None = None) -> None:
        self.respuesta = respuesta
        self.error = error
        self.urls: list[str] = []

    def get_json(self, url: str):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.respuesta


@pytest.fixture
def conexion(tmp_path):
    with closing(db.conectar(tmp_path / "test.db")) as conexion:
        yield conexion


def filas(conexion):
    return conexion.execute(
        "SELECT fecha, fuente, tipo, compra, venta FROM historico ORDER BY fecha, tipo"
    ).fetchall()


def test_traduce_la_respuesta():
    blue, _, solidario = argentinadatos.parsear_respuesta(RESPUESTA)

    assert blue == CotizacionDiaria("argentinadatos", "blue", 1685.0, 1705.0, date(2026, 12, 21))
    assert solidario.compra is None


@pytest.mark.parametrize(
    "roto",
    [
        {"compra": 1, "venta": 2, "fecha": "2026-12-21"},  # sin casa
        {"casa": "blue", "compra": 1, "venta": 2},  # sin fecha
        {"casa": "blue", "compra": 1, "venta": 2, "fecha": "ayer"},
        {"casa": "blue", "compra": None, "venta": None, "fecha": "2026-12-21"},
        {"casa": "blue", "compra": 0, "venta": 2, "fecha": "2026-12-21"},
        None,
    ],
)
def test_descarta_solo_el_elemento_invalido(roto):
    assert len(argentinadatos.parsear_respuesta([*RESPUESTA, roto])) == 3


def test_muchos_elementos_invalidos_no_llenan_el_log(caplog):
    with caplog.at_level(logging.WARNING):
        argentinadatos.parsear_respuesta([*RESPUESTA, *[None] * 100])

    assert len(caplog.records) == argentinadatos.MAXIMO_DETALLE


@pytest.mark.parametrize("datos", [{"error": "x"}, None, [], [None]])
def test_respuesta_inutilizable_es_un_error(datos):
    with pytest.raises(ErrorDeFuente):
        argentinadatos.parsear_respuesta(datos)


def test_la_fecha_no_puede_tener_hora():
    with pytest.raises(TypeError, match="fecha"):
        CotizacionDiaria("x", "blue", 1.0, 2.0, MEDIODIA_22)


def test_guardar_dos_veces_no_duplica_ni_cuenta_cambios(conexion):
    cotizaciones = argentinadatos.parsear_respuesta(RESPUESTA)

    assert db.guardar_historico(conexion, cotizaciones) == 3
    assert db.guardar_historico(conexion, cotizaciones) == 0
    assert len(filas(conexion)) == 3


def test_un_valor_corregido_por_la_fuente_se_actualiza(conexion):
    dia = date(2026, 12, 21)
    db.guardar_historico(conexion, [CotizacionDiaria("argentinadatos", "blue", None, 1700.0, dia)])

    cambios = db.guardar_historico(
        conexion, [CotizacionDiaria("argentinadatos", "blue", 1685.0, 1705.0, dia)]
    )

    assert cambios == 1
    assert filas(conexion) == [("2026-12-21", "argentinadatos", "blue", 1685.0, 1705.0)]


def test_actualizar_descarga_solo_si_falta_algun_dia(conexion):
    cliente = ClienteFalso(RESPUESTA)
    config = cargar_config({})

    assert historico.actualizar(cliente, config, conexion, MEDIODIA_22) == 3
    assert cliente.urls == ["https://api.argentinadatos.com/v1/cotizaciones/dolares"]

    # Ya tenemos el 21, que es ayer: no vuelve a descargar.
    assert historico.actualizar(cliente, config, conexion, MEDIODIA_22) == 0
    assert len(cliente.urls) == 1

    # Al día siguiente falta el 22: descarga de nuevo.
    historico.actualizar(cliente, config, conexion, MEDIODIA_22.replace(day=23))
    assert len(cliente.urls) == 2


def test_ayer_se_calcula_en_hora_argentina(conexion):
    cliente = ClienteFalso(RESPUESTA)
    config = cargar_config({})
    historico.actualizar(cliente, config, conexion, MEDIODIA_22)

    # Las 02:00 UTC del 23 son las 23:00 del 22 en Argentina: ayer sigue siendo el 21.
    historico.actualizar(
        cliente, config, conexion, datetime(2026, 12, 23, 2, 0, tzinfo=timezone.utc)
    )

    assert len(cliente.urls) == 1


def test_un_error_http_se_informa_como_error_de_la_fuente(conexion):
    cliente = ClienteFalso(error=ErrorHttp("HTTP 503"))

    with pytest.raises(ErrorDeFuente, match="argentinadatos: HTTP 503"):
        historico.actualizar(cliente, cargar_config({}), conexion, MEDIODIA_22)

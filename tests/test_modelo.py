"""Tests de la dataclass Cotizacion."""

from datetime import datetime, timezone

import pytest

from monitor_dolar.fuentes.modelo import Cotizacion

AHORA = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)


def crear(**cambios):
    """Arma una cotización válida y le aplica los cambios que pida cada test."""
    datos = {
        "fuente": "dolarapi",
        "tipo": "blue",
        "compra": 1400.0,
        "venta": 1420.0,
        "fecha_consulta": AHORA,
        "fecha_actualizacion": AHORA,
    }
    datos.update(cambios)
    return Cotizacion(**datos)


def test_cotizacion_valida():
    cotizacion = crear()
    assert cotizacion.tipo == "blue"
    assert cotizacion.venta == 1420.0


def test_normaliza_fuente_y_tipo():
    cotizacion = crear(fuente=" DolarApi ", tipo="Blue")
    assert (cotizacion.fuente, cotizacion.tipo) == ("dolarapi", "blue")


def test_acepta_compra_o_venta_ausente_pero_no_ambas():
    assert crear(compra=None).compra is None
    assert crear(venta=None).venta is None
    with pytest.raises(ValueError, match="ni compra ni venta"):
        crear(compra=None, venta=None)


def test_acepta_precios_enteros_y_los_guarda_como_float():
    cotizacion = crear(compra=1400)
    assert cotizacion.compra == 1400.0
    assert isinstance(cotizacion.compra, float)


@pytest.mark.parametrize("precio", [0, -5.0, float("nan"), float("inf")])
def test_rechaza_precios_no_positivos_o_no_finitos(precio):
    with pytest.raises(ValueError):
        crear(venta=precio)


@pytest.mark.parametrize("precio", ["1420", True])
def test_rechaza_precios_que_no_son_numeros(precio):
    with pytest.raises(TypeError):
        crear(venta=precio)


@pytest.mark.parametrize("campo", ["fuente", "tipo"])
def test_rechaza_nombres_vacios(campo):
    with pytest.raises(ValueError, match=campo):
        crear(**{campo: "  "})


@pytest.mark.parametrize("campo", ["fecha_consulta", "fecha_actualizacion"])
def test_rechaza_fechas_sin_zona_horaria(campo):
    with pytest.raises(ValueError, match="zona horaria"):
        crear(**{campo: datetime(2026, 12, 20, 15, 0)})


def test_es_inmutable():
    with pytest.raises(AttributeError):
        crear().venta = 1.0

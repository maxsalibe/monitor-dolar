"""Tests de la capa de SQLite, sobre una base temporal."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from monitor_dolar import db
from monitor_dolar.fuentes.modelo import Cotizacion

CONSULTA = datetime(2026, 12, 20, 15, 38, 40, tzinfo=timezone.utc)
ACTUALIZACION = datetime(2026, 12, 20, 15, 3, tzinfo=timezone.utc)


def cotizacion(tipo="blue", fecha_consulta=CONSULTA, fuente="dolarapi", **cambios) -> Cotizacion:
    datos = {"compra": 1670.0, "venta": 1690.0, "fecha_actualizacion": ACTUALIZACION}
    datos.update(cambios)
    return Cotizacion(fuente=fuente, tipo=tipo, fecha_consulta=fecha_consulta, **datos)


@pytest.fixture
def conexion(tmp_path):
    with closing(db.conectar(tmp_path / "test.db")) as conexion:
        yield conexion


def filas(conexion):
    return conexion.execute(
        "SELECT fecha_consulta, fuente, tipo, compra, venta, fecha_actualizacion "
        "FROM cotizaciones ORDER BY tipo"
    ).fetchall()


def test_crea_la_carpeta_y_la_tabla(tmp_path):
    ruta = tmp_path / "no" / "existe" / "test.db"
    with closing(db.conectar(ruta)) as conexion:
        tablas = conexion.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    assert ruta.exists()
    assert ("cotizaciones",) in tablas


def test_conectar_dos_veces_no_falla_ni_borra_datos(tmp_path):
    ruta = tmp_path / "test.db"
    with closing(db.conectar(ruta)) as conexion:
        db.guardar(conexion, [cotizacion()])
    with closing(db.conectar(ruta)) as conexion:
        assert len(filas(conexion)) == 1


def test_guarda_con_fechas_en_texto_iso_utc(conexion):
    insertadas = db.guardar(conexion, [cotizacion(tipo="blue"), cotizacion(tipo="oficial", compra=None)])

    assert insertadas == 2
    assert filas(conexion) == [
        ("2026-12-20T15:38:40+00:00", "dolarapi", "blue", 1670.0, 1690.0, "2026-12-20T15:03:00+00:00"),
        ("2026-12-20T15:38:40+00:00", "dolarapi", "oficial", None, 1690.0, "2026-12-20T15:03:00+00:00"),
    ]


def test_fechas_con_otra_zona_se_guardan_en_utc(conexion):
    argentina = timezone(timedelta(hours=-3))
    db.guardar(conexion, [cotizacion(fecha_consulta=datetime(2026, 12, 20, 12, 38, 40, tzinfo=argentina))])

    assert filas(conexion)[0][0] == "2026-12-20T15:38:40+00:00"


def test_repetir_la_misma_consulta_no_duplica(conexion):
    db.guardar(conexion, [cotizacion(tipo="blue"), cotizacion(tipo="oficial")])

    insertadas = db.guardar(conexion, [cotizacion(tipo="blue"), cotizacion(tipo="oficial")])

    assert insertadas == 0
    assert len(filas(conexion)) == 2


def test_tipo_repetido_dentro_de_un_mismo_lote_se_guarda_una_vez(conexion):
    insertadas = db.guardar(conexion, [cotizacion(venta=1690.0), cotizacion(venta=9999.0)])

    assert insertadas == 1
    assert filas(conexion)[0][4] == 1690.0  # queda la primera


def test_otra_fecha_de_consulta_u_otra_fuente_son_filas_nuevas(conexion):
    db.guardar(conexion, [cotizacion()])

    insertadas = db.guardar(
        conexion,
        [cotizacion(fecha_consulta=CONSULTA + timedelta(hours=1)), cotizacion(fuente="bcra")],
    )

    assert insertadas == 2
    assert len(filas(conexion)) == 3


def test_lista_vacia(conexion):
    assert db.guardar(conexion, []) == 0


def test_la_base_rechaza_filas_sin_compra_ni_venta(conexion):
    # Cotizacion ya lo impide; el CHECK protege la tabla si alguien inserta por otro camino.
    with pytest.raises(sqlite3.IntegrityError):
        conexion.execute(
            "INSERT INTO cotizaciones (fecha_consulta, fuente, tipo, fecha_actualizacion) "
            "VALUES ('x', 'y', 'z', 'w')"
        )

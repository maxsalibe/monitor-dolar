"""Tests del punto de entrada, con fuentes falsas (sin red) y una base temporal.

DB_PATH y LOG_PATH se fijan como variables de entorno: como tienen prioridad sobre el
.env, los tests nunca tocan la base ni el log reales.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from monitor_dolar import __main__ as principal
from monitor_dolar.fuentes.modelo import Cotizacion, ErrorDeFuente
from monitor_dolar.logging_setup import _quitar_handlers_propios


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("LOG_PATH", str(tmp_path / "test.log"))
    # Sin esto, los tests saldrían a la red a buscar el histórico real.
    monkeypatch.setattr(principal.historico, "actualizar", lambda *args: 0)
    yield tmp_path
    _quitar_handlers_propios(logging.getLogger())  # cerrar el archivo de log


def fuente_ok(tipo: str):
    def obtener(cliente, config, fecha: datetime) -> list[Cotizacion]:
        return [Cotizacion("falsa", tipo, 100.0, 110.0, fecha, fecha)]

    return obtener


def fuente_rota(cliente, config, fecha):
    raise ErrorDeFuente("falsa: HTTP 503")


def contar_filas(ruta) -> int:
    # Ojo: "with sqlite3.connect()" maneja la transacción pero NO cierra la conexión.
    with closing(sqlite3.connect(ruta)) as conexion:
        return conexion.execute("SELECT COUNT(*) FROM cotizaciones").fetchone()[0]


def test_todo_bien_devuelve_0_y_guarda(entorno, monkeypatch):
    monkeypatch.setattr(principal, "FUENTES", {"a": fuente_ok("blue"), "b": fuente_ok("oficial")})
    monkeypatch.setattr(principal.historico, "actualizar", lambda *args: 5)

    assert principal.main() == 0
    assert contar_filas(entorno / "test.db") == 2
    log = (entorno / "test.log").read_text(encoding="utf-8")
    assert "Fin sin errores. Guardadas: 2 cotizaciones y 5 filas del histórico" in log


def test_una_fuente_rota_no_frena_a_las_demas(entorno, monkeypatch):
    monkeypatch.setattr(principal, "FUENTES", {"rota": fuente_rota, "buena": fuente_ok("blue")})

    assert principal.main() == 1
    assert contar_filas(entorno / "test.db") == 1
    log = (entorno / "test.log").read_text(encoding="utf-8")
    assert "No se pudo consultar rota: falsa: HTTP 503" in log
    assert "Fin con errores en: rota" in log


def test_si_falla_el_historico_se_guardan_igual_las_cotizaciones(entorno, monkeypatch):
    def historico_roto(*args):
        raise ErrorDeFuente("argentinadatos: HTTP 503")

    monkeypatch.setattr(principal, "FUENTES", {"buena": fuente_ok("blue")})
    monkeypatch.setattr(principal.historico, "actualizar", historico_roto)

    assert principal.main() == 1
    assert contar_filas(entorno / "test.db") == 1
    log = (entorno / "test.log").read_text(encoding="utf-8")
    assert "No se pudo actualizar el histórico: argentinadatos: HTTP 503" in log


def test_error_inesperado_queda_en_el_log_y_devuelve_1(entorno, monkeypatch):
    def fuente_con_bug(cliente, config, fecha):
        raise ZeroDivisionError("bug")

    monkeypatch.setattr(principal, "FUENTES", {"bug": fuente_con_bug})

    assert principal.main() == 1
    log = (entorno / "test.log").read_text(encoding="utf-8")
    assert "Error inesperado" in log
    assert "ZeroDivisionError" in log  # con traceback


def test_configuracion_invalida_devuelve_2(entorno, monkeypatch, capsys):
    monkeypatch.setenv("HTTP_TIMEOUT", "rapido")

    assert principal.main() == 2
    assert "HTTP_TIMEOUT" in capsys.readouterr().err

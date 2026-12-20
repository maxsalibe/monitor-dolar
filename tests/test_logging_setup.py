"""Tests de la configuración del logging."""

import logging

import pytest

from monitor_dolar.config import cargar_config
from monitor_dolar.logging_setup import _quitar_handlers_propios, configurar_logging


@pytest.fixture
def config(tmp_path):
    config = cargar_config({"LOG_PATH": str(tmp_path / "subcarpeta" / "test.log"), "LOG_LEVEL": "INFO"})
    yield config
    # Cerrar el archivo: en Windows no se puede borrar un archivo abierto.
    _quitar_handlers_propios(logging.getLogger())


def test_crea_la_carpeta_y_escribe_en_el_archivo(config):
    configurar_logging(config)
    logging.getLogger("monitor_dolar.prueba").warning("mensaje de prueba")

    contenido = config.log_path.read_text(encoding="utf-8")
    assert "WARNING" in contenido
    assert "monitor_dolar.prueba: mensaje de prueba" in contenido


def test_respeta_el_nivel_configurado(config):
    configurar_logging(config)
    logging.getLogger("x").debug("no deberia aparecer")
    logging.getLogger("x").info("si deberia aparecer")

    contenido = config.log_path.read_text(encoding="utf-8")
    assert "no deberia aparecer" not in contenido
    assert "si deberia aparecer" in contenido


def test_llamarlo_dos_veces_no_duplica_mensajes(config):
    configurar_logging(config)
    configurar_logging(config)
    logging.getLogger("x").warning("una sola vez")

    assert config.log_path.read_text(encoding="utf-8").count("una sola vez") == 1

"""Tests de config.py. Pasan un diccionario como entorno: no dependen del .env real."""

import pytest

from monitor_dolar.config import RAIZ_PROYECTO, ErrorDeConfiguracion, cargar_config


def test_sin_variables_usa_los_valores_por_defecto():
    config = cargar_config({})

    assert config.db_path == RAIZ_PROYECTO / "data" / "cotizaciones.db"
    assert config.dolarapi_base_url == "https://dolarapi.com/v1"
    assert config.http_timeout == 10.0
    assert config.http_max_retries == 3
    assert config.http_backoff_factor == 1.0
    assert config.log_level == "INFO"


def test_convierte_los_tipos_y_normaliza():
    config = cargar_config(
        {
            "HTTP_TIMEOUT": "2.5",
            "HTTP_MAX_RETRIES": "5",
            "LOG_LEVEL": "debug",
            "DOLARAPI_BASE_URL": "https://ejemplo.com/v1/",
        }
    )

    assert config.http_timeout == 2.5
    assert config.http_max_retries == 5
    assert config.log_level == "DEBUG"
    assert config.dolarapi_base_url == "https://ejemplo.com/v1"  # sin la barra final


def test_valor_vacio_cuenta_como_ausente():
    assert cargar_config({"HTTP_MAX_RETRIES": "  "}).http_max_retries == 3


def test_ruta_absoluta_se_respeta(tmp_path):
    ruta = tmp_path / "otra.db"
    assert cargar_config({"DB_PATH": str(ruta)}).db_path == ruta


@pytest.mark.parametrize(
    "entorno",
    [
        {"HTTP_MAX_RETRIES": "tres"},
        {"HTTP_MAX_RETRIES": "-1"},
        {"HTTP_TIMEOUT": "0"},
        {"HTTP_TIMEOUT": "nan"},
        {"HTTP_BACKOFF_FACTOR": "inf"},
        {"LOG_LEVEL": "VERBOSO"},
        {"DOLARAPI_BASE_URL": "dolarapi.com/v1"},
    ],
)
def test_valores_invalidos_fallan_con_mensaje_claro(entorno):
    clave = next(iter(entorno))
    with pytest.raises(ErrorDeConfiguracion, match=clave):
        cargar_config(entorno)


def test_la_config_es_inmutable():
    config = cargar_config({})
    with pytest.raises(AttributeError):
        config.http_timeout = 99

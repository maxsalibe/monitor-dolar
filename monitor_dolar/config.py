"""Configuración: lee el archivo .env y define valores por defecto.

Uso:
    config = cargar_config()

Prioridad de los valores: variables de entorno reales > archivo .env > valores por defecto.
Que las variables reales ganen permite que Docker o cron sobrescriban el .env sin editarlo.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Raíz del proyecto: la carpeta que contiene al paquete monitor_dolar/.
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent

NIVELES_DE_LOG = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


class ErrorDeConfiguracion(ValueError):
    """Un valor de configuración falta o es inválido."""


@dataclass(frozen=True)
class Config:
    """Configuración ya validada y con los tipos correctos. Inmutable."""

    db_path: Path
    dolarapi_base_url: str
    argentinadatos_base_url: str
    http_timeout: float
    http_max_retries: int
    http_backoff_factor: float
    log_level: str
    log_path: Path
    agente_modelo: str


def cargar_config(entorno: Mapping[str, str] | None = None) -> Config:
    """Arma la configuración.

    Sin argumentos, carga el .env de la raíz del proyecto y lee os.environ.
    Los tests pueden pasar un diccionario en `entorno` para no depender del .env real.
    """
    if entorno is None:
        # override=False: si la variable ya existe en el entorno, el .env no la pisa.
        load_dotenv(RAIZ_PROYECTO / ".env", override=False)
        entorno = os.environ

    return Config(
        db_path=_leer_ruta(entorno, "DB_PATH", "data/cotizaciones.db"),
        dolarapi_base_url=_leer_url(entorno, "DOLARAPI_BASE_URL", "https://dolarapi.com/v1"),
        argentinadatos_base_url=_leer_url(
            entorno, "ARGENTINADATOS_BASE_URL", "https://api.argentinadatos.com/v1"
        ),
        http_timeout=_leer_float(entorno, "HTTP_TIMEOUT", 10.0, minimo=0.1),
        http_max_retries=_leer_int(entorno, "HTTP_MAX_RETRIES", 3, minimo=0),
        http_backoff_factor=_leer_float(entorno, "HTTP_BACKOFF_FACTOR", 1.0, minimo=0.0),
        log_level=_leer_nivel_de_log(entorno, "LOG_LEVEL", "INFO"),
        log_path=_leer_ruta(entorno, "LOG_PATH", "logs/monitor_dolar.log"),
        agente_modelo=_leer_texto(entorno, "AGENTE_MODELO", "claude-opus-5-6"),
    )


# --- Lectores: cada uno convierte un texto del entorno al tipo correcto y lo valida ---


def _leer_texto(entorno: Mapping[str, str], clave: str, defecto: str) -> str:
    """Devuelve el valor sin espacios; si falta o está vacío, el valor por defecto."""
    valor = entorno.get(clave, "").strip()
    return valor or defecto


def _leer_int(entorno: Mapping[str, str], clave: str, defecto: int, minimo: int) -> int:
    texto = _leer_texto(entorno, clave, str(defecto))
    try:
        valor = int(texto)
    except ValueError:
        raise ErrorDeConfiguracion(f"{clave} debe ser un número entero, se recibió {texto!r}") from None
    if valor < minimo:
        raise ErrorDeConfiguracion(f"{clave} debe ser >= {minimo}, se recibió {valor}")
    return valor


def _leer_float(entorno: Mapping[str, str], clave: str, defecto: float, minimo: float) -> float:
    texto = _leer_texto(entorno, clave, str(defecto))
    try:
        valor = float(texto)
    except ValueError:
        raise ErrorDeConfiguracion(f"{clave} debe ser un número, se recibió {texto!r}") from None
    # float() acepta "nan" e "inf"; ninguno tiene sentido como timeout o backoff.
    if not math.isfinite(valor):
        raise ErrorDeConfiguracion(f"{clave} debe ser un número finito, se recibió {texto!r}")
    if valor < minimo:
        raise ErrorDeConfiguracion(f"{clave} debe ser >= {minimo}, se recibió {valor}")
    return valor


def _leer_ruta(entorno: Mapping[str, str], clave: str, defecto: str) -> Path:
    """Las rutas relativas se resuelven desde la raíz del proyecto, no desde la carpeta actual."""
    ruta = Path(_leer_texto(entorno, clave, defecto))
    return ruta if ruta.is_absolute() else RAIZ_PROYECTO / ruta


def _leer_url(entorno: Mapping[str, str], clave: str, defecto: str) -> str:
    url = _leer_texto(entorno, clave, defecto).rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ErrorDeConfiguracion(f"{clave} debe empezar con http:// o https://, se recibió {url!r}")
    return url


def _leer_nivel_de_log(entorno: Mapping[str, str], clave: str, defecto: str) -> str:
    nivel = _leer_texto(entorno, clave, defecto).upper()
    if nivel not in NIVELES_DE_LOG:
        opciones = ", ".join(sorted(NIVELES_DE_LOG))
        raise ErrorDeConfiguracion(f"{clave} debe ser uno de: {opciones}; se recibió {nivel!r}")
    return nivel

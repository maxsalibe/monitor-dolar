"""Configura el logging: archivo con rotación y salida por consola.

Se configura el logger raíz, así también quedan registrados los mensajes de librerías
como urllib3 (por ejemplo, cada reintento que hace).

Uso, una sola vez al arrancar el programa:
    configurar_logging(config)
y en cada módulo:
    logger = logging.getLogger(__name__)
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from monitor_dolar.config import Config

# Fecha local con su offset (ej. 2026-12-20T07:43:42-0300): sin ambigüedad sobre la zona.
FORMATO = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
FORMATO_FECHA = "%Y-%m-%dT%H:%M:%S%z"

# Rotación: cuando el archivo llega a 1 MB se renombra (.1, .2...) y se guardan 5 viejos.
# Así el log nunca ocupa más de ~6 MB, aunque el cron corra durante meses.
TAMANIO_MAXIMO_BYTES = 1_000_000
ARCHIVOS_DE_RESPALDO = 5

# Marca para reconocer los handlers que agregamos nosotros.
_MARCA = "_monitor_dolar"


def configurar_logging(config: Config) -> None:
    """Agrega un handler de archivo rotativo y uno de consola al logger raíz.

    Se puede llamar más de una vez: reemplaza los handlers propios en vez de duplicarlos
    (si no, cada mensaje se escribiría dos veces).
    """
    raiz = logging.getLogger()
    _quitar_handlers_propios(raiz)

    config.log_path.parent.mkdir(parents=True, exist_ok=True)
    formato = logging.Formatter(FORMATO, datefmt=FORMATO_FECHA)

    archivo = RotatingFileHandler(
        config.log_path,
        maxBytes=TAMANIO_MAXIMO_BYTES,
        backupCount=ARCHIVOS_DE_RESPALDO,
        encoding="utf-8",
    )
    consola = logging.StreamHandler()

    for handler in (archivo, consola):
        handler.setFormatter(formato)
        setattr(handler, _MARCA, True)
        raiz.addHandler(handler)

    raiz.setLevel(config.log_level)


def _quitar_handlers_propios(raiz: logging.Logger) -> None:
    """Quita y cierra solo los handlers que agregamos nosotros; deja los de terceros (ej. pytest)."""
    for handler in list(raiz.handlers):
        if getattr(handler, _MARCA, False):
            raiz.removeHandler(handler)
            handler.close()

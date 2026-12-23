"""Mantiene al día la tabla `historico`, con un valor por día y tipo de dólar.

El programa no necesita correr todos los días: si estuvo apagado una semana, la próxima
ejecución baja los días que falten.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from monitor_dolar import db
from monitor_dolar.config import Config
from monitor_dolar.fuentes import argentinadatos
from monitor_dolar.http_client import ClienteHttp

logger = logging.getLogger(__name__)

# Argentina no usa horario de verano, así que alcanza con un desfase fijo.
HORA_ARGENTINA = timezone(timedelta(hours=-3))


def actualizar(
    cliente: ClienteHttp, config: Config, conexion: sqlite3.Connection, ahora: datetime
) -> int:
    """Descarga la historia si falta algún día reciente. Devuelve cuántas filas cambiaron.

    El último día completo es ayer. Si ya lo tenemos, no se descarga nada: la respuesta
    pesa unos 3 MB y el cron corre cada hora.
    Lanza ErrorDeFuente si la descarga falla.
    """
    ayer = ahora.astimezone(HORA_ARGENTINA).date() - timedelta(days=1)
    ultima = db.ultima_fecha_historico(conexion, argentinadatos.FUENTE)
    if ultima is not None and ultima >= ayer:
        logger.info("Histórico al día (último: %s)", ultima)
        return 0

    cotizaciones = argentinadatos.obtener_historico(cliente, config.argentinadatos_base_url)
    cambios = db.guardar_historico(conexion, cotizaciones)
    logger.info("Histórico: %d filas nuevas o corregidas", cambios)
    return cambios

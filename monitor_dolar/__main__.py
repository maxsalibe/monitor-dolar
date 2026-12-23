"""Punto de entrada: `python -m monitor_dolar`.

Orquesta el pipeline: consulta cada fuente, guarda las cotizaciones en la base y pone
al día el histórico diario.

Códigos de salida (los usan cron y Docker para saber si la ejecución salió bien):
    0  todo bien
    1  alguna fuente falló, o hubo un error al guardar o un error inesperado
    2  la configuración es inválida (no se llegó a consultar nada)
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone

from monitor_dolar import db, historico
from monitor_dolar.config import Config, ErrorDeConfiguracion, cargar_config
from monitor_dolar.fuentes import dolarapi
from monitor_dolar.fuentes.modelo import Cotizacion, ErrorDeFuente
from monitor_dolar.http_client import ClienteHttp
from monitor_dolar.logging_setup import configurar_logging

logger = logging.getLogger("monitor_dolar")

# Cada fuente es una función que recibe el cliente HTTP, la configuración y la fecha de
# consulta, y devuelve cotizaciones. Sumar otra fuente es agregar una entrada acá.
Fuente = Callable[[ClienteHttp, Config, datetime], list[Cotizacion]]

FUENTES: dict[str, Fuente] = {
    "dolarapi": lambda cliente, config, fecha: dolarapi.obtener_cotizaciones(
        cliente, config.dolarapi_base_url, fecha
    ),
}


def main() -> int:
    try:
        config = cargar_config()
    except ErrorDeConfiguracion as error:
        # El logging todavía no está configurado (depende de la config): va a stderr.
        print(f"Configuración inválida: {error}", file=sys.stderr)
        return 2

    configurar_logging(config)
    try:
        return _ejecutar(config)
    except Exception:
        # Último recurso: que cualquier error inesperado quede en el log con su traceback,
        # en vez de perderse en una terminal que nadie mira (como la de cron).
        logger.exception("Error inesperado; se aborta la ejecución")
        return 1


def _ejecutar(config: Config) -> int:
    # Un único instante para toda la ejecución, compartido por todas las fuentes.
    fecha_consulta = datetime.now(timezone.utc).replace(microsecond=0)
    logger.info("Inicio de la consulta %s", fecha_consulta.isoformat())

    fuentes_con_error = []
    total_insertadas = 0
    cambios_historico = 0

    with ClienteHttp(config) as cliente, closing(db.conectar(config.db_path)) as conexion:
        for nombre, obtener in FUENTES.items():
            try:
                cotizaciones = obtener(cliente, config, fecha_consulta)
            except ErrorDeFuente as error:
                # Falla esperable (API caída, respuesta rota): se registra y se sigue
                # con las demás fuentes. El mensaje ya incluye la causa.
                logger.error("No se pudo consultar %s: %s", nombre, error)
                fuentes_con_error.append(nombre)
                continue

            insertadas = db.guardar(conexion, cotizaciones)
            total_insertadas += insertadas
            logger.info("%s: %d cotizaciones guardadas", nombre, insertadas)

        # Va al final: si falla, las cotizaciones del momento ya quedaron guardadas.
        try:
            cambios_historico = historico.actualizar(cliente, config, conexion, fecha_consulta)
        except ErrorDeFuente as error:
            logger.error("No se pudo actualizar el histórico: %s", error)
            fuentes_con_error.append("histórico")

    resumen = f"Guardadas: {total_insertadas} cotizaciones y {cambios_historico} filas del histórico"
    if fuentes_con_error:
        logger.error("Fin con errores en: %s. %s", ", ".join(fuentes_con_error), resumen)
        return 1

    logger.info("Fin sin errores. %s", resumen)
    return 0


if __name__ == "__main__":
    sys.exit(main())

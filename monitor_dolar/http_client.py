"""Cliente HTTP compartido por todas las fuentes: reintentos con backoff y timeout.

Uso:
    cliente = ClienteHttp(config)
    datos = cliente.get_json("https://dolarapi.com/v1/dolares")

Por qué una clase propia y no una requests.Session suelta:
- requests no tiene timeout por defecto: si nadie lo pasa, una request puede colgarse
  para siempre. ClienteHttp lo aplica siempre.
- Las fuentes reciben un único tipo de error (ErrorHttp), sea cual sea la causa:
  red caída, timeout, status de error o JSON inválido.
"""

from __future__ import annotations

import logging
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import MaxRetryError
from urllib3.util.retry import Retry

from monitor_dolar.config import Config

logger = logging.getLogger(__name__)

# Status que vale la pena reintentar: 429 (demasiadas requests) y errores del servidor.
# Un 4xx distinto (404, 400...) es un error nuestro: reintentar no lo arregla.
STATUS_REINTENTABLES = (429, 500, 502, 503, 504)

# Una API saturada puede pedir, con Retry-After, que esperemos horas. Más allá de este límite
# conviene fallar y dejarlo registrado: la próxima ejecución lo vuelve a intentar.
ESPERA_MAXIMA_SEGUNDOS = 60

# Identificarse con un nombre propio es una cortesía con las APIs públicas.
USER_AGENT = "monitor-dolar/0.1"


class ErrorHttp(Exception):
    """No se pudo obtener una respuesta válida, incluso después de los reintentos."""


class ReintentosConLimite(Retry):
    """Retry de urllib3 que se da por vencido si Retry-After pide esperar demasiado."""

    def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None):
        # urllib3 llama a este método antes de cada reintento, y MaxRetryError es su forma
        # de decir "no hay más": con raise_on_status=False, devuelve la última respuesta.
        if response is not None:
            espera = self.get_retry_after(response)
            if espera is not None and espera > ESPERA_MAXIMA_SEGUNDOS:
                logger.warning("%s pide esperar %.0f s: no se reintenta", url, espera)
                raise MaxRetryError(_pool, url)
        return super().increment(method, url, response, error, _pool, _stacktrace)


class ClienteHttp:
    def __init__(self, config: Config) -> None:
        self.timeout = config.http_timeout
        self.sesion = requests.Session()
        self.sesion.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

        reintentos = ReintentosConLimite(
            total=config.http_max_retries,
            backoff_factor=config.http_backoff_factor,
            status_forcelist=STATUS_REINTENTABLES,
            # Solo GET: es idempotente, repetirlo no tiene efectos secundarios.
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
            # Al agotar los reintentos, devolver la última respuesta en vez de lanzar
            # RetryError: así raise_for_status() informa el status real (por ejemplo 503).
            raise_on_status=False,
        )
        adaptador = HTTPAdapter(max_retries=reintentos)
        self.sesion.mount("https://", adaptador)
        self.sesion.mount("http://", adaptador)

    def get_json(self, url: str) -> Any:
        """Hace un GET y devuelve el JSON ya parseado. Ante cualquier falla lanza ErrorHttp."""
        logger.debug("GET %s", url)
        try:
            respuesta = self.sesion.get(url, timeout=self.timeout)
            respuesta.raise_for_status()
        except requests.Timeout as error:
            raise ErrorHttp(f"Timeout de {self.timeout}s al consultar {url}") from error
        except requests.HTTPError as error:
            raise ErrorHttp(f"HTTP {error.response.status_code} al consultar {url}") from error
        except requests.RequestException as error:
            # Red caída, DNS, conexión rechazada, demasiados reintentos, etc.
            raise ErrorHttp(f"Error de conexión al consultar {url}: {error}") from error

        try:
            return respuesta.json()
        except ValueError as error:
            raise ErrorHttp(f"La respuesta de {url} no es JSON válido") from error

    def cerrar(self) -> None:
        self.sesion.close()

    # Permite usarlo con "with ClienteHttp(config) as cliente:" y que se cierre solo.
    def __enter__(self) -> ClienteHttp:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.cerrar()

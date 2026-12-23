"""Tests del cliente HTTP contra un servidor local real.

No se mockea requests: los reintentos los hace urllib3 por debajo de requests, así que
un mock a nivel de requests los saltearía. Un servidor local de verdad (de la librería
estándar) permite comprobar que los reintentos ocurren realmente.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from monitor_dolar.config import cargar_config
from monitor_dolar.http_client import ClienteHttp, ErrorHttp


class ServidorFalso:
    """Servidor HTTP local que responde una lista de respuestas, en orden.

    Cada respuesta es (status, cuerpo, headers, demora_en_segundos).
    La última se repite si llegan más pedidos que respuestas.
    """

    def __init__(self) -> None:
        self.respuestas: list[tuple[int, str, dict[str, str], float]] = []
        self.pedidos = 0
        servidor_falso = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                servidor_falso.pedidos += 1
                lista = servidor_falso.respuestas
                status, cuerpo, headers, demora = lista.pop(0) if len(lista) > 1 else lista[0]
                time.sleep(demora)
                datos = cuerpo.encode()
                self.send_response(status)
                for nombre, valor in headers.items():
                    self.send_header(nombre, valor)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *args: object) -> None:  # silencia el log del servidor
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.http.handle_error = lambda *args: None  # cliente que cortó por timeout
        self.url = f"http://127.0.0.1:{self.http.server_port}/dolares"

    def responder(self, status: int, cuerpo: object = None, headers=None, demora: float = 0) -> None:
        texto = cuerpo if isinstance(cuerpo, str) else json.dumps(cuerpo)
        self.respuestas.append((status, texto, headers or {}, demora))


@pytest.fixture
def servidor():
    falso = ServidorFalso()
    hilo = threading.Thread(target=falso.http.serve_forever, daemon=True)
    hilo.start()
    yield falso
    falso.http.shutdown()
    falso.http.server_close()


def crear_cliente(**valores: str) -> ClienteHttp:
    # Backoff 0 por defecto para que los tests no esperen entre reintentos.
    entorno = {"HTTP_TIMEOUT": "2", "HTTP_MAX_RETRIES": "2", "HTTP_BACKOFF_FACTOR": "0"}
    entorno.update(valores)
    return ClienteHttp(cargar_config(entorno))


def test_devuelve_el_json_parseado(servidor):
    servidor.responder(200, [{"casa": "blue", "venta": 1420}])

    with crear_cliente() as cliente:
        assert cliente.get_json(servidor.url) == [{"casa": "blue", "venta": 1420}]
    assert servidor.pedidos == 1


def test_reintenta_ante_errores_del_servidor_y_se_recupera(servidor):
    servidor.responder(503, {"error": "no disponible"})
    servidor.responder(500, {"error": "interno"})
    servidor.responder(200, {"ok": True})

    with crear_cliente() as cliente:
        assert cliente.get_json(servidor.url) == {"ok": True}
    assert servidor.pedidos == 3


def test_agotados_los_reintentos_informa_el_status_real(servidor):
    servidor.responder(503, {"error": "no disponible"})

    with crear_cliente(HTTP_MAX_RETRIES="2") as cliente:
        with pytest.raises(ErrorHttp, match="HTTP 503"):
            cliente.get_json(servidor.url)
    assert servidor.pedidos == 3  # 1 intento original + 2 reintentos


def test_no_reintenta_errores_del_cliente(servidor):
    servidor.responder(404, {"error": "no existe"})

    with crear_cliente() as cliente:
        with pytest.raises(ErrorHttp, match="HTTP 404"):
            cliente.get_json(servidor.url)
    assert servidor.pedidos == 1


def test_respeta_el_header_retry_after(servidor):
    servidor.responder(429, {"error": "demasiadas requests"}, headers={"Retry-After": "1"})
    servidor.responder(200, {"ok": True})

    inicio = time.monotonic()
    with crear_cliente() as cliente:
        assert cliente.get_json(servidor.url) == {"ok": True}
    assert time.monotonic() - inicio >= 0.9


def test_no_espera_si_retry_after_es_excesivo(servidor):
    servidor.responder(429, {"error": "demasiadas requests"}, headers={"Retry-After": "3600"})

    inicio = time.monotonic()
    with crear_cliente() as cliente:
        with pytest.raises(ErrorHttp, match="HTTP 429"):
            cliente.get_json(servidor.url)
    assert time.monotonic() - inicio < 5
    assert servidor.pedidos == 1


def test_respuesta_que_no_es_json(servidor):
    servidor.responder(200, "<html>mantenimiento</html>")

    with crear_cliente() as cliente:
        with pytest.raises(ErrorHttp, match="no es JSON"):
            cliente.get_json(servidor.url)


def test_timeout(servidor):
    servidor.responder(200, {"ok": True}, demora=1.0)

    with crear_cliente(HTTP_TIMEOUT="0.2", HTTP_MAX_RETRIES="0") as cliente:
        with pytest.raises(ErrorHttp, match="Timeout"):
            cliente.get_json(servidor.url)


def test_servidor_inaccesible():
    # Pedimos un puerto libre al sistema y lo soltamos: nadie escucha ahí.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]

    # Linux rechaza la conexión al instante ("Error de conexión"), pero Windows reintenta
    # el intento de conexión y termina en timeout. Lo que importa en los dos casos es que
    # la falla llegue como ErrorHttp, no como una excepción de requests.
    with crear_cliente(HTTP_TIMEOUT="0.5", HTTP_MAX_RETRIES="0") as cliente:
        with pytest.raises(ErrorHttp, match="conexión|Timeout"):
            cliente.get_json(f"http://127.0.0.1:{puerto}/dolares")

"""Tests del agente. No gastan plata ni salen a la red.

Se usa la librería real de Anthropic, pero sus pedidos llegan a una API simulada que
devuelve respuestas escritas de antemano. Así se prueba también lo que se le envía.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date

import anthropic
import httpx2
import pytest

from monitor_dolar import db
from monitor_dolar.agente import __main__ as principal
from monitor_dolar.agente import bucle, herramientas
from monitor_dolar.fuentes.modelo import CotizacionDiaria

HOY = date(2024, 1, 15)


@pytest.fixture
def ruta_base(tmp_path):
    ruta = tmp_path / "test.db"
    with closing(db.conectar(ruta)) as conexion:
        db.guardar_historico(
            conexion,
            [
                CotizacionDiaria("argentinadatos", "blue", 1000.0, 1020.0, date(2024, 1, 10)),
                CotizacionDiaria("argentinadatos", "blue", 1080.0, 1100.0, date(2024, 1, 11)),
                CotizacionDiaria("argentinadatos", "oficial", 794.5, 834.5, date(2024, 1, 10)),
            ],
        )
    return ruta


@pytest.fixture
def conexion(ruta_base):
    with closing(herramientas.abrir_solo_lectura(ruta_base)) as abierta:
        yield abierta


class ApiSimulada:
    """Devuelve las respuestas en orden y guarda lo que recibió."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.pedidos = []
        transporte = httpx2.MockTransport(self._atender)
        self.cliente = anthropic.Anthropic(
            api_key="clave-de-prueba",
            http_client=anthropic.DefaultHttpxClient(transport=transporte),
        )

    def _atender(self, pedido):
        self.pedidos.append(json.loads(pedido.content))
        motivo, contenido = self.respuestas.pop(0)
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-6",
                "content": contenido,
                "stop_reason": motivo,
                "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": 20},
            },
        )


def texto(contenido):
    return ("end_turn", [{"type": "text", "text": contenido}])


def bloque(id_, **datos):
    return {"type": "tool_use", "id": id_, "name": "consultar_cotizaciones", "input": datos}


def pide(*bloques):
    return ("tool_use", list(bloques))


BLUE = {"tipo": "blue", "desde": "2024-01-10", "hasta": "2024-01-11"}


def preguntar(api, conexion):
    return bucle.responder(api.cliente, "claude-opus-5-6", conexion, "¿Y el blue?", HOY)


# --- El bucle ---


def test_usa_la_herramienta_y_responde(conexion):
    api = ApiSimulada(pide(bloque("a", **BLUE)), texto("El 11/01/2024 cerró a 1100."))

    resultado = preguntar(api, conexion)

    assert resultado.respuesta == "El 11/01/2024 cerró a 1100."
    assert resultado.herramientas_usadas == ["consultar_cotizaciones"]
    assert (resultado.pasos, resultado.tokens_entrada, resultado.tokens_salida) == (2, 200, 40)
    # El segundo pedido lleva toda la charla, con el dato real de la base.
    pregunta, pedido, devuelto = api.pedidos[1]["messages"]
    assert pregunta["content"] == "¿Y el blue?"
    assert pedido["content"][0]["id"] == devuelto["content"][0]["tool_use_id"] == "a"
    assert json.loads(devuelto["content"][0]["content"])["cotizaciones"][1]["venta"] == 1100.0
    assert "Hoy es 2024-01-15" in api.pedidos[0]["system"]


def test_varias_herramientas_vuelven_en_un_solo_mensaje(conexion):
    oficial = {**BLUE, "tipo": "oficial"}
    api = ApiSimulada(pide(bloque("a", **BLUE), bloque("b", **oficial)), texto("Listo."))

    preguntar(api, conexion)

    devueltos = api.pedidos[1]["messages"][2]["content"]
    assert [d["tool_use_id"] for d in devueltos] == ["a", "b"]


def test_un_error_de_la_herramienta_vuelve_al_modelo(conexion):
    malo = {**BLUE, "desde": "ayer"}
    api = ApiSimulada(pide(bloque("a", **malo)), pide(bloque("b", **BLUE)), texto("Listo."))

    assert preguntar(api, conexion).pasos == 3
    devuelto = api.pedidos[1]["messages"][2]["content"][0]
    assert devuelto["is_error"] is True
    assert "AAAA-MM-DD" in devuelto["content"]


def test_corta_si_da_vueltas_sin_responder(conexion):
    api = ApiSimulada(*[pide(bloque("a", **BLUE))] * (bucle.MAXIMO_DE_PASOS + 5))

    with pytest.raises(bucle.ErrorDeAgente, match="No llegó"):
        preguntar(api, conexion)
    assert len(api.pedidos) == bucle.MAXIMO_DE_PASOS


@pytest.mark.parametrize("motivo", ["max_tokens", "refusal", "schema_enforcement_failed"])
def test_no_corre_herramientas_si_la_respuesta_quedo_a_medias(conexion, motivo, monkeypatch):
    monkeypatch.setattr(herramientas, "ejecutar", lambda *args: pytest.fail("no debía correr"))
    api = ApiSimulada((motivo, [bloque("a", **BLUE)]))

    with pytest.raises(bucle.ErrorDeAgente, match=motivo):
        preguntar(api, conexion)


def test_una_respuesta_vacia_es_un_error(conexion):
    with pytest.raises(bucle.ErrorDeAgente, match="sin escribir"):
        preguntar(ApiSimulada(texto("  ")), conexion)


# --- La herramienta ---


def consultar(conexion, **cambios):
    datos = {**BLUE, **cambios}
    return json.loads(herramientas.ejecutar(conexion, "consultar_cotizaciones", datos))


def test_devuelve_los_dias_pedidos(conexion):
    resultado = consultar(conexion, hasta="2024-01-10")

    assert resultado["cotizaciones"] == [{"fecha": "2024-01-10", "compra": 1000.0, "venta": 1020.0}]
    assert resultado["ultima_fecha_disponible"] == "2024-01-11"


def test_sin_datos_devuelve_una_lista_vacia(conexion):
    resultado = consultar(conexion, tipo="cripto")

    assert resultado["cotizaciones"] == []
    assert resultado["ultima_fecha_disponible"] is None


@pytest.mark.parametrize(
    ("cambios", "mensaje"),
    [
        ({"tipo": "blue' OR 1=1 --"}, "Tipo desconocido"),
        ({"desde": None}, "AAAA-MM-DD"),
        ({"desde": "2024-01-12"}, "posterior"),
        ({"desde": "2020-01-01"}, "supera"),
    ],
)
def test_rechaza_pedidos_invalidos(conexion, cambios, mensaje):
    with pytest.raises(herramientas.ErrorDeHerramienta, match=mensaje):
        consultar(conexion, **cambios)


def buscar(conexion, condicion, valor, tipo="blue"):
    datos = {"tipo": tipo, "condicion": condicion, "valor": valor}
    return json.loads(herramientas.ejecutar(conexion, "buscar_ultima_fecha", datos))


# En la base de prueba, la venta del blue es 1020 el 10/01 y 1100 el 11/01.
@pytest.mark.parametrize(
    ("condicion", "valor", "fecha"),
    [
        ("menor_que", 1050, "2024-01-10"),
        ("menor_que", 2000, "2024-01-11"),  # cumplen los dos días: vale el más nuevo
        ("mayor_que", 1000.5, "2024-01-11"),
    ],
)
def test_busca_la_ultima_fecha(conexion, condicion, valor, fecha):
    resultado = buscar(conexion, condicion, valor)

    assert resultado["resultado"]["fecha"] == fecha
    assert resultado["ultima_fecha_disponible"] == "2024-01-11"


def test_el_limite_no_se_incluye(conexion):
    assert buscar(conexion, "menor_que", 1020)["resultado"] is None


@pytest.mark.parametrize(
    ("cambios", "mensaje"),
    [
        ({"tipo": "euro"}, "Tipo desconocido"),
        ({"condicion": "< 0 OR 1=1 --"}, "condicion"),
        ({"valor": "1200"}, "número"),
        ({"valor": True}, "número"),
    ],
)
def test_la_busqueda_rechaza_pedidos_invalidos(conexion, cambios, mensaje):
    with pytest.raises(herramientas.ErrorDeHerramienta, match=mensaje):
        buscar(conexion, **{"condicion": "menor_que", "valor": 1, **cambios})


def test_rechaza_una_herramienta_que_no_existe(conexion):
    with pytest.raises(herramientas.ErrorDeHerramienta, match="No existe"):
        herramientas.ejecutar(conexion, "borrar_todo", {})


@pytest.mark.parametrize("sql", ["DELETE FROM historico", "DROP TABLE historico"])
def test_la_base_es_de_solo_lectura(conexion, sql):
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conexion.execute(sql)


# --- La línea de comandos ---


def test_sin_pregunta_explica_como_usarlo(capsys):
    assert principal.main([]) == 2
    assert "Uso:" in capsys.readouterr().err


@pytest.mark.parametrize("carpeta", ["ANTHROPIC_CONFIG_DIR", "APPDATA"])
def test_sin_clave_avisa(carpeta, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")  # vacía: así tampoco se usa la del .env
    for variable in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR"):
        monkeypatch.delenv(variable, raising=False)
    # Una carpeta vacía: que el resultado no dependa de si esta PC inició sesión en la API.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(carpeta, str(tmp_path))

    assert principal.main(["hola"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_sin_base_avisa_y_no_la_crea(tmp_path, monkeypatch, capsys):
    ruta = tmp_path / "no-existe.db"
    monkeypatch.setenv("DB_PATH", str(ruta))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-de-prueba")

    assert principal.main(["hola"]) == 1
    assert "No se pudo leer la base" in capsys.readouterr().err
    assert not ruta.exists()


def test_muestra_la_respuesta(ruta_base, monkeypatch, capsys):
    api = ApiSimulada(texto("Hola."))
    monkeypatch.setenv("DB_PATH", str(ruta_base))
    monkeypatch.setattr(principal.anthropic, "Anthropic", lambda: api.cliente)

    assert principal.main(["¿Cómo", "va?"]) == 0
    assert capsys.readouterr().out == "Hola.\n"
    assert api.pedidos[0]["messages"][0]["content"] == "¿Cómo va?"

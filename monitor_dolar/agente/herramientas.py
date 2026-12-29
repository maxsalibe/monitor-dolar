"""Lo que el agente puede hacer: dos herramientas de consulta.

El modelo nunca toca la base. Solo puede pedir una herramienta de esta lista, con ciertos
datos; las consultas SQL están escritas acá y el modelo no las puede cambiar.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

TIPOS = (
    "oficial",
    "mayorista",
    "blue",
    "bolsa",
    "contadoconliqui",
    "cripto",
    "tarjeta",
    "solidario",
)

# Tope de días por consulta: cada fila que se le manda al modelo se paga.
MAXIMO_DE_DIAS = 92

# La descripción es lo único que el modelo sabe de la herramienta: con esto decide cuándo
# usarla y qué datos pasarle. "strict" le exige a la API respetar este formato.
CONSULTAR_COTIZACIONES = {
    "name": "consultar_cotizaciones",
    "description": (
        "Devuelve el valor diario (compra y venta, en pesos argentinos) de un tipo de dólar "
        "entre dos fechas, ambas incluidas. Hay datos desde 2011, según el tipo. "
        "La respuesta incluye ultima_fecha_disponible: si el usuario pide el valor actual, "
        "es la fecha más reciente que se puede informar. "
        f"El rango no puede superar {MAXIMO_DE_DIAS} días."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "tipo": {
                "type": "string",
                "enum": list(TIPOS),
                "description": "bolsa es el MEP; contadoconliqui es el CCL.",
            },
            "desde": {"type": "string", "description": "Primer día, AAAA-MM-DD."},
            "hasta": {"type": "string", "description": "Último día, AAAA-MM-DD."},
        },
        "required": ["tipo", "desde", "hasta"],
        "additionalProperties": False,
    },
}

# Sin esta herramienta, para encontrar una fecha el modelo tenía que pedir todos los precios
# y leerlos uno por uno. La base lo resuelve con una sola consulta.
BUSCAR_ULTIMA_FECHA = {
    "name": "buscar_ultima_fecha",
    "description": (
        "Busca en toda la historia la última fecha en que el precio de venta de un tipo de "
        "dólar fue menor o mayor que un valor en pesos argentinos. Usala para preguntas como "
        "'¿cuándo fue la última vez que...?', en vez de pedir muchos días de cotizaciones. "
        "Si nunca ocurrió, resultado es null."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "tipo": {
                "type": "string",
                "enum": list(TIPOS),
                "description": "bolsa es el MEP; contadoconliqui es el CCL.",
            },
            "condicion": {"type": "string", "enum": ["menor_que", "mayor_que"]},
            "valor": {"type": "number", "description": "Precio en pesos."},
        },
        "required": ["tipo", "condicion", "valor"],
        "additionalProperties": False,
    },
}

DEFINICIONES = [CONSULTAR_COTIZACIONES, BUSCAR_ULTIMA_FECHA]

# El signo no se puede pasar como "?" en SQL. Se elige de esta lista, nunca del texto que
# manda el modelo.
SIGNOS = {"menor_que": "<", "mayor_que": ">"}


class ErrorDeHerramienta(Exception):
    """El pedido no se pudo cumplir. El mensaje se le devuelve al modelo para que lo corrija."""


def abrir_solo_lectura(db_path: Path) -> sqlite3.Connection:
    """Abre la base en modo lectura: SQLite rechaza cualquier intento de escribir o borrar."""
    return sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)


def ejecutar(conexion: sqlite3.Connection, nombre: str, datos: dict[str, Any]) -> str:
    """Corre la herramienta que pidió el modelo y devuelve el resultado como texto JSON."""
    if nombre == CONSULTAR_COTIZACIONES["name"]:
        resultado = _consultar_cotizaciones(
            conexion, datos.get("tipo"), datos.get("desde"), datos.get("hasta")
        )
    elif nombre == BUSCAR_ULTIMA_FECHA["name"]:
        resultado = _buscar_ultima_fecha(
            conexion, datos.get("tipo"), datos.get("condicion"), datos.get("valor")
        )
    else:
        raise ErrorDeHerramienta(f"No existe la herramienta {nombre!r}")
    return json.dumps(resultado, ensure_ascii=False)


def _consultar_cotizaciones(
    conexion: sqlite3.Connection, tipo: Any, desde: Any, hasta: Any
) -> dict[str, Any]:
    # Aunque la API de Claude promete respetar el formato, los datos los escribió un modelo:
    # se validan igual que cualquier dato que viene de afuera.
    _validar_tipo(tipo)
    inicio, fin = _leer_fecha("desde", desde), _leer_fecha("hasta", hasta)
    if inicio > fin:
        raise ErrorDeHerramienta("'desde' no puede ser posterior a 'hasta'")
    if (fin - inicio).days + 1 > MAXIMO_DE_DIAS:
        raise ErrorDeHerramienta(f"El rango supera los {MAXIMO_DE_DIAS} días: pedí uno más corto")

    filas = conexion.execute(
        "SELECT fecha, compra, venta FROM historico"
        " WHERE tipo = ? AND fecha BETWEEN ? AND ? ORDER BY fecha",
        (tipo, inicio.isoformat(), fin.isoformat()),
    ).fetchall()

    return {
        "tipo": tipo,
        "fuente": "argentinadatos",
        "ultima_fecha_disponible": _ultima_fecha_disponible(conexion, tipo),
        "cotizaciones": [{"fecha": f, "compra": c, "venta": v} for f, c, v in filas],
    }


def _buscar_ultima_fecha(
    conexion: sqlite3.Connection, tipo: Any, condicion: Any, valor: Any
) -> dict[str, Any]:
    _validar_tipo(tipo)
    if condicion not in SIGNOS:
        raise ErrorDeHerramienta(f"'condicion' debe ser una de: {', '.join(SIGNOS)}")
    # En Python, True y False también son números: hay que descartarlos aparte.
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ErrorDeHerramienta(f"'valor' debe ser un número: {valor!r}")

    fila = conexion.execute(
        "SELECT fecha, compra, venta FROM historico"
        f" WHERE tipo = ? AND venta {SIGNOS[condicion]} ? ORDER BY fecha DESC LIMIT 1",
        (tipo, valor),
    ).fetchone()

    return {
        "tipo": tipo,
        "fuente": "argentinadatos",
        "ultima_fecha_disponible": _ultima_fecha_disponible(conexion, tipo),
        "resultado": fila and {"fecha": fila[0], "compra": fila[1], "venta": fila[2]},
    }


def _validar_tipo(tipo: Any) -> None:
    if tipo not in TIPOS:
        raise ErrorDeHerramienta(f"Tipo desconocido: {tipo!r}. Opciones: {', '.join(TIPOS)}")


def _ultima_fecha_disponible(conexion: sqlite3.Connection, tipo: str) -> str | None:
    [ultima] = conexion.execute(
        "SELECT MAX(fecha) FROM historico WHERE tipo = ?", (tipo,)
    ).fetchone()
    return ultima


def _leer_fecha(nombre: str, valor: Any) -> date:
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        raise ErrorDeHerramienta(f"{nombre!r} debe ser una fecha AAAA-MM-DD: {valor!r}") from None

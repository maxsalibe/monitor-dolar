"""Hacerle una pregunta al agente:

    python -m monitor_dolar.agente "¿Cuánto valía el blue el 10 de diciembre de 2023?"

Códigos de salida: 0 respondió, 1 falló, 2 falta la pregunta o la configuración es inválida.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from contextlib import closing
from datetime import datetime

import anthropic

from monitor_dolar.agente import bucle, herramientas
from monitor_dolar.config import ErrorDeConfiguracion, cargar_config
from monitor_dolar.historico import HORA_ARGENTINA


def main(argumentos: list[str]) -> int:
    pregunta = " ".join(argumentos).strip()
    if not pregunta:
        print('Uso: python -m monitor_dolar.agente "tu pregunta"', file=sys.stderr)
        return 2
    try:
        config = cargar_config()
    except ErrorDeConfiguracion as error:
        print(f"Configuración inválida: {error}", file=sys.stderr)
        return 2

    try:
        cliente = anthropic.Anthropic()
        hay_clave = cliente.api_key or cliente.auth_token or cliente.credentials
    except anthropic.AnthropicError:
        hay_clave = False
    if not hay_clave:
        print("Falta la clave de la API: completá ANTHROPIC_API_KEY en el .env.", file=sys.stderr)
        return 2

    # La consola de Windows no puede mostrar todos los caracteres que escribe el modelo.
    for salida in (sys.stdout, sys.stderr):
        if hasattr(salida, "reconfigure"):
            salida.reconfigure(errors="replace")

    # Muestra en pantalla qué herramientas usa, sin el detalle de la librería HTTP.
    logging.basicConfig(level=logging.WARNING, format="  [%(message)s]")
    logging.getLogger("monitor_dolar").setLevel(logging.INFO)

    try:
        with closing(herramientas.abrir_solo_lectura(config.db_path)) as conexion:
            resultado = bucle.responder(
                cliente,
                config.agente_modelo,
                conexion,
                pregunta,
                datetime.now(HORA_ARGENTINA).date(),
            )
    except sqlite3.Error as error:
        print(
            f"No se pudo leer la base {config.db_path}: {error}. "
            "¿Ya corriste python -m monitor_dolar?",
            file=sys.stderr,
        )
        return 1
    except anthropic.AuthenticationError:
        print("La API rechazó la clave. Revisá ANTHROPIC_API_KEY en el .env.", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as error:
        print(f"La API respondió con un error {error.status_code}: {error.message}", file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("No se pudo conectar con la API. Revisá tu conexión.", file=sys.stderr)
        return 1
    except anthropic.AnthropicError as error:
        print(f"No se pudo usar la API: {error}", file=sys.stderr)
        return 1
    except bucle.ErrorDeAgente as error:
        print(f"El agente no pudo responder: {error}", file=sys.stderr)
        return 1

    print(resultado.respuesta)
    print(
        f"\n({resultado.pasos} pasos, {resultado.tokens_entrada} tokens de entrada, "
        f"{resultado.tokens_salida} de salida)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

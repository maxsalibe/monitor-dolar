"""El bucle del agente: preguntarle al modelo, correr lo que pide y volver a preguntarle.

    pregunta ──> modelo ──> ¿pide una herramienta? ── no ──> respuesta final
                   ^                  │ sí
                   └── resultado <── la corremos nosotros

La librería de Anthropic puede hacer este bucle sola. Lo escribimos a mano porque más
adelante hay que frenarlo en el medio, para pedir aprobación antes de ciertas acciones.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from monitor_dolar.agente import herramientas

logger = logging.getLogger(__name__)

# Cuántas veces se puede llamar al modelo por pregunta. Evita que un agente que da
# vueltas sin llegar a una respuesta gaste sin límite.
MAXIMO_DE_PASOS = 8

# Incluye lo que el modelo piensa antes de responder, no solo la respuesta.
MAXIMO_DE_TOKENS = 16_000

INSTRUCCIONES = """\
Respondés preguntas sobre las cotizaciones del dólar en Argentina.

- Todo valor que informes tiene que salir de una herramienta, nunca de tu memoria.
- Decí siempre a qué fecha corresponde cada valor.
- Si no hay datos para lo que te piden, decilo. No estimes ni completes huecos.
- Si un valor te parece raro, avisalo y explicá por qué.
- No des consejos de inversión.
- Respondé en español, breve y en texto simple, sin tablas ni markdown.

Hoy es {hoy}."""


class ErrorDeAgente(Exception):
    """El agente no llegó a una respuesta."""


@dataclass
class Resultado:
    """La respuesta y lo que costó llegar a ella."""

    respuesta: str
    pasos: int
    tokens_entrada: int
    tokens_salida: int
    herramientas_usadas: list[str] = field(default_factory=list)


def responder(
    cliente: Any, modelo: str, conexion: sqlite3.Connection, pregunta: str, hoy: date
) -> Resultado:
    """Responde una pregunta. `cliente` es anthropic.Anthropic(), o uno falso en los tests."""
    # El modelo no recuerda nada entre llamadas: en cada una se le manda toda la charla.
    mensajes: list[dict[str, Any]] = [{"role": "user", "content": pregunta}]
    usadas: list[str] = []
    entrada = salida = 0

    for paso in range(1, MAXIMO_DE_PASOS + 1):
        respuesta = cliente.beta.messages.create(
            model=modelo,
            max_tokens=MAXIMO_DE_TOKENS,
            system=INSTRUCCIONES.format(hoy=hoy.isoformat()),
            tools=herramientas.DEFINICIONES,
            output_config={"effort": "medium"},
            messages=mensajes,
            # Si un filtro de seguridad rechaza el pedido por error, la API lo reintenta
            # con otro modelo en vez de dejarnos sin respuesta.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        entrada += respuesta.usage.input_tokens
        salida += respuesta.usage.output_tokens

        if respuesta.stop_reason == "end_turn":
            texto = "".join(b.text for b in respuesta.content if b.type == "text").strip()
            if not texto:
                raise ErrorDeAgente("El modelo terminó sin escribir una respuesta")
            return Resultado(texto, paso, entrada, salida, usadas)

        # Cualquier otro motivo (se cortó, se negó...) puede traer pedidos a medio escribir.
        if respuesta.stop_reason != "tool_use":
            raise ErrorDeAgente(f"El modelo se detuvo antes de terminar: {respuesta.stop_reason}")

        # La respuesta del modelo se agrega tal cual, y después los resultados: uno por cada
        # herramienta que pidió, todos en un mismo mensaje.
        mensajes.append({"role": "assistant", "content": respuesta.content})
        resultados = []
        for bloque in respuesta.content:
            if bloque.type == "tool_use":
                usadas.append(bloque.name)
                resultados.append(_correr_herramienta(conexion, bloque))
        mensajes.append({"role": "user", "content": resultados})

    raise ErrorDeAgente(f"No llegó a una respuesta en {MAXIMO_DE_PASOS} pasos")


def _correr_herramienta(conexion: sqlite3.Connection, bloque: Any) -> dict[str, Any]:
    logger.info("Herramienta %s %s", bloque.name, json.dumps(bloque.input, ensure_ascii=False))
    resultado = {"type": "tool_result", "tool_use_id": bloque.id}
    try:
        return {**resultado, "content": herramientas.ejecutar(conexion, bloque.name, bloque.input)}
    except herramientas.ErrorDeHerramienta as error:
        # No se corta: se le cuenta el error al modelo para que corrija el pedido.
        logger.warning("La herramienta devolvió un error: %s", error)
        return {**resultado, "content": str(error), "is_error": True}

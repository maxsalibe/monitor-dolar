"""Formato común de una cotización, compartido por todas las fuentes.

Cada fuente (DolarApi, más adelante el BCRA) traduce su respuesta a objetos Cotizacion.
El resto del pipeline (la base de datos, el log) trabaja solo con este formato,
así que sumar una fuente nueva no obliga a tocar nada más.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime


class ErrorDeFuente(Exception):
    """Una fuente no pudo entregar cotizaciones: falló la red o la respuesta no sirve.

    Todas las fuentes lanzan este mismo error, así quien las orquesta puede atraparlo
    sin saber de qué API se trata ni qué librería HTTP se usa por debajo.
    """


@dataclass(frozen=True)
class Cotizacion:
    """Una cotización de un tipo de dólar, según una fuente, en un momento dado.

    Campos:
        fuente: de dónde vino el dato, por ejemplo "dolarapi".
        tipo: el tipo de dólar, por ejemplo "oficial", "blue" o "bolsa" (MEP).
        compra / venta: precio en pesos; None si la fuente no lo informa.
        fecha_consulta: cuándo la consultamos nosotros (con zona horaria).
        fecha_actualizacion: cuándo la actualizó la fuente (con zona horaria).

    `fuente` y `tipo` se normalizan a minúsculas y sin espacios en los bordes,
    para que "Blue" y "blue " no terminen como dos tipos distintos en la base.
    """

    fuente: str
    tipo: str
    compra: float | None
    venta: float | None
    fecha_consulta: datetime
    fecha_actualizacion: datetime

    def __post_init__(self) -> None:
        # La dataclass es frozen, así que para normalizar hay que usar object.__setattr__.
        # Es el patrón estándar para ajustar campos dentro de __post_init__.
        object.__setattr__(self, "fuente", _normalizar_nombre("fuente", self.fuente))
        object.__setattr__(self, "tipo", _normalizar_nombre("tipo", self.tipo))

        _validar_precio("compra", self.compra)
        _validar_precio("venta", self.venta)
        # Las APIs mandan a veces 1600 (int) y a veces 1655.5 (float): unificamos en float.
        for campo in ("compra", "venta"):
            valor = getattr(self, campo)
            if valor is not None:
                object.__setattr__(self, campo, float(valor))
        if self.compra is None and self.venta is None:
            raise ValueError(f"La cotización {self.fuente}/{self.tipo} no tiene ni compra ni venta")

        _validar_fecha_con_zona("fecha_consulta", self.fecha_consulta)
        _validar_fecha_con_zona("fecha_actualizacion", self.fecha_actualizacion)


def _normalizar_nombre(campo: str, valor: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f"{campo} debe ser un texto no vacío, se recibió {valor!r}")
    return valor.strip().lower()


def _validar_precio(campo: str, valor: float | None) -> None:
    if valor is None:
        return
    # bool es subclase de int en Python: lo excluimos a propósito.
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise TypeError(f"{campo} debe ser un número o None, se recibió {valor!r}")
    if not math.isfinite(valor) or valor <= 0:
        raise ValueError(f"{campo} debe ser un número positivo, se recibió {valor!r}")


def _validar_fecha_con_zona(campo: str, valor: datetime) -> None:
    """Rechaza fechas sin zona horaria: no sabríamos si son hora de Argentina o UTC."""
    if not isinstance(valor, datetime):
        raise TypeError(f"{campo} debe ser un datetime, se recibió {valor!r}")
    if valor.tzinfo is None or valor.utcoffset() is None:
        raise ValueError(f"{campo} debe tener zona horaria, se recibió {valor.isoformat()}")

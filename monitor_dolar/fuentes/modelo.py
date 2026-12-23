"""Formato común de una cotización, compartido por todas las fuentes.

Hay dos formatos, según qué representa el dato:
- Cotizacion: el valor en el momento en que lo consultamos (DolarApi).
- CotizacionDiaria: el valor de un día, de una serie histórica (ArgentinaDatos).

Cada fuente traduce su respuesta a uno de los dos, y el resto del pipeline trabaja solo
con ellos, sin conocer el formato de cada API.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime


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
        _normalizar_campos_comunes(self)
        _validar_fecha_con_zona("fecha_consulta", self.fecha_consulta)
        _validar_fecha_con_zona("fecha_actualizacion", self.fecha_actualizacion)


@dataclass(frozen=True)
class CotizacionDiaria:
    """El valor de un tipo de dólar en un día, según una serie histórica.

    `fecha` es un día (date), sin hora: la fuente no informa el momento exacto.
    El resto de los campos sigue las mismas reglas que en Cotizacion.
    """

    fuente: str
    tipo: str
    compra: float | None
    venta: float | None
    fecha: date

    def __post_init__(self) -> None:
        _normalizar_campos_comunes(self)
        # datetime es subclase de date: lo excluimos para no guardar una hora por error.
        if isinstance(self.fecha, datetime) or not isinstance(self.fecha, date):
            raise TypeError(f"fecha debe ser un date, se recibió {self.fecha!r}")


def _normalizar_campos_comunes(c: Cotizacion | CotizacionDiaria) -> None:
    """Normaliza y valida fuente, tipo, compra y venta."""
    # Las dataclasses son frozen, así que para normalizar hay que usar object.__setattr__.
    # Es el patrón estándar para ajustar campos dentro de __post_init__.
    object.__setattr__(c, "fuente", _normalizar_nombre("fuente", c.fuente))
    object.__setattr__(c, "tipo", _normalizar_nombre("tipo", c.tipo))

    # Las APIs mandan a veces 1600 (int) y a veces 1655.5 (float): unificamos en float.
    for campo in ("compra", "venta"):
        valor = getattr(c, campo)
        _validar_precio(campo, valor)
        if valor is not None:
            object.__setattr__(c, campo, float(valor))
    if c.compra is None and c.venta is None:
        raise ValueError(f"La cotización {c.fuente}/{c.tipo} no tiene ni compra ni venta")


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

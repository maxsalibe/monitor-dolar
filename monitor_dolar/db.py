"""Acceso a SQLite: crea el esquema e inserta cotizaciones.

Uso:
    with closing(conectar(config.db_path)) as conexion:
        insertadas = guardar(conexion, cotizaciones)

Decisiones:
- Una sola tabla, `cotizaciones`, con una fila por (fecha_consulta, tipo, fuente).
  La restricción UNIQUE la hace cumplir la base: si el pipeline corre dos veces con la
  misma fecha de consulta, la segunda inserción se ignora en vez de duplicar datos.
- Las fechas se guardan como texto ISO 8601 en UTC con un formato fijo
  (2026-12-20T15:38:40+00:00). SQLite no tiene tipo fecha; con un formato fijo,
  ordenar o comparar el texto equivale a ordenar o comparar las fechas.
- La conversión de datetime a texto la hacemos nosotros: los adaptadores automáticos
  de sqlite3 para fechas están deprecados desde Python 3.12.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from monitor_dolar.fuentes.modelo import Cotizacion

logger = logging.getLogger(__name__)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS cotizaciones (
    id                  INTEGER PRIMARY KEY,
    fecha_consulta      TEXT NOT NULL,   -- cuándo consultamos (UTC, ISO 8601)
    fuente              TEXT NOT NULL,   -- dolarapi, bcra...
    tipo                TEXT NOT NULL,   -- oficial, blue, bolsa...
    compra              REAL,            -- NULL si la fuente no la informa
    venta               REAL,
    fecha_actualizacion TEXT NOT NULL,   -- cuándo la actualizó la fuente (UTC, ISO 8601)
    UNIQUE (fecha_consulta, tipo, fuente),
    CHECK (compra IS NOT NULL OR venta IS NOT NULL)
);
"""

INSERTAR = """
INSERT OR IGNORE INTO cotizaciones
    (fecha_consulta, fuente, tipo, compra, venta, fecha_actualizacion)
VALUES (?, ?, ?, ?, ?, ?)
"""


def conectar(db_path: Path) -> sqlite3.Connection:
    """Abre (o crea) la base y se asegura de que exista la tabla."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conexion = sqlite3.connect(db_path)
    conexion.executescript(ESQUEMA)
    return conexion


def guardar(conexion: sqlite3.Connection, cotizaciones: Iterable[Cotizacion]) -> int:
    """Inserta las cotizaciones en una sola transacción. Devuelve cuántas se insertaron.

    Las que ya existían (misma fecha de consulta, tipo y fuente) se ignoran.
    Si algo falla a mitad de camino, la transacción se deshace entera: no quedan
    datos a medio guardar.
    """
    filas = [_a_fila(c) for c in cotizaciones]
    antes = conexion.total_changes
    # "with conexion" abre una transacción: commit si todo sale bien, rollback si no.
    with conexion:
        conexion.executemany(INSERTAR, filas)
    insertadas = conexion.total_changes - antes

    if insertadas < len(filas):
        logger.info("Se ignoraron %d cotizaciones ya existentes", len(filas) - insertadas)
    return insertadas


def _a_fila(c: Cotizacion) -> tuple:
    return (
        _fecha_a_texto(c.fecha_consulta),
        c.fuente,
        c.tipo,
        c.compra,
        c.venta,
        _fecha_a_texto(c.fecha_actualizacion),
    )


def _fecha_a_texto(fecha: datetime) -> str:
    """Siempre UTC y con precisión de segundos, para que el formato sea uno solo."""
    return fecha.astimezone(timezone.utc).isoformat(timespec="seconds")

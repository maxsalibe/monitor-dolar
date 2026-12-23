# monitor-dolar

[English](README.md) | **Español**

[![Tests](https://github.com/maxsalibe/monitor-dolar/actions/workflows/tests.yml/badge.svg)](https://github.com/maxsalibe/monitor-dolar/actions/workflows/tests.yml)

Pipeline en Python que consulta las cotizaciones del dólar en Argentina (oficial, blue, MEP, CCL y otras), las guarda en SQLite y corre solo, programado con Docker y cron.

Está pensado como un pipeline de datos chico pero completo: configuración externa, reintentos ante fallas, registro de errores, validación de datos, tests y despliegue en contenedor.

## Qué hace

1. Consulta la API pública de [DolarApi](https://dolarapi.com/v1/dolares).
2. Valida cada cotización y la convierte a un formato común, independiente de la fuente.
3. Guarda una fila por **fecha de consulta, tipo de dólar y fuente** en SQLite.
4. Mantiene un histórico diario desde 2011, tomado de [ArgentinaDatos](https://api.argentinadatos.com/v1/cotizaciones/dolares). Si el programa estuvo un tiempo sin correr, la próxima ejecución completa los días que falten.
5. Registra todo en un log que rota por tamaño. Si algo falla, reintenta; si igual no se puede, lo deja registrado y termina con un código de error.
6. En Docker, se ejecuta de lunes a viernes, cada hora de 10 a 18 (hora argentina).

```mermaid
flowchart LR
    cron["supercronic<br/>lun-vie, 10 a 18 hs"] --> main["__main__.py<br/>orquesta"]
    main --> fuente["fuentes/dolarapi.py"]
    fuente -- "GET con timeout<br/>y reintentos" --> api[("DolarApi")]
    fuente -- "list[Cotizacion]" --> main
    main --> hist["historico.py"]
    hist -- "solo si falta<br/>algún día" --> api2[("ArgentinaDatos")]
    hist --> db
    main --> db["db.py"] --> sqlite[("SQLite<br/>data/cotizaciones.db")]
    main -. "info y errores" .-> log["logs/monitor_dolar.log"]
```

## Estructura

```
monitor-dolar/
├── monitor_dolar/
│   ├── __main__.py        # punto de entrada: python -m monitor_dolar
│   ├── config.py          # lee y valida la configuración (.env)
│   ├── logging_setup.py   # log a consola y a archivo rotativo
│   ├── http_client.py     # sesión HTTP con timeout y reintentos
│   ├── db.py              # esquema e inserción en SQLite
│   ├── historico.py       # mantiene al día el histórico diario
│   └── fuentes/
│       ├── modelo.py      # formatos comunes: Cotizacion y CotizacionDiaria
│       ├── dolarapi.py    # DolarApi → Cotizacion
│       └── argentinadatos.py  # ArgentinaDatos → CotizacionDiaria
├── tests/                 # pytest, sin depender de la red
├── .github/workflows/     # corre los tests en GitHub
├── Dockerfile
├── docker-compose.yml
├── crontab                # programación que usa supercronic
├── .env.example           # plantilla de configuración
├── requirements.txt       # dependencias de ejecución
└── requirements-dev.txt   # + pytest
```

## Cómo correrlo

### Con Docker (recomendado)

Requiere Docker con Compose.

```bash
cp .env.example .env
docker compose up -d --build
```

El contenedor queda corriendo y ejecuta el pipeline según el [`crontab`](crontab). La base y el log se guardan en las carpetas `data/` y `logs/` del proyecto, así que sobreviven aunque el contenedor se borre.

```bash
docker compose logs -f                                       # ver el log en vivo
docker compose exec monitor-dolar python -m monitor_dolar    # forzar una ejecución ahora
docker compose down                                          # detener (los datos quedan)
```

> En un servidor Linux, las carpetas `data/` y `logs/` deben permitir escritura al usuario con UID 1000, que es el que usa el contenedor: `sudo chown -R 1000:1000 data logs`.

### Con Python

Requiere Python 3.11 o superior.

```bash
python -m venv .venv
source .venv/bin/activate          # en Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env
python -m monitor_dolar
```

Para programarlo sin Docker alcanza con el cron del sistema o el Programador de tareas de Windows: el programa no depende de Docker.

### Códigos de salida

| Código | Significado |
|---|---|
| `0` | Todo bien |
| `1` | Falló alguna fuente, o hubo un error inesperado (queda en el log con su traceback) |
| `2` | Configuración inválida; no se llegó a consultar nada |

## Configuración

Se configura con variables de entorno o con un archivo `.env` (ver [`.env.example`](.env.example)). Si una variable existe en los dos lugares, gana la variable de entorno: así Docker o cron pueden cambiar un valor sin editar el archivo.

| Variable | Por defecto | Descripción |
|---|---|---|
| `DB_PATH` | `data/cotizaciones.db` | Ruta de la base. Las rutas relativas se resuelven desde la raíz del proyecto. |
| `DOLARAPI_BASE_URL` | `https://dolarapi.com/v1` | URL base de DolarApi. |
| `ARGENTINADATOS_BASE_URL` | `https://api.argentinadatos.com/v1` | URL base de ArgentinaDatos. |
| `HTTP_TIMEOUT` | `10` | Segundos máximos de espera por request. |
| `HTTP_MAX_RETRIES` | `3` | Reintentos ante errores de red, 429 y 5xx. |
| `HTTP_BACKOFF_FACTOR` | `1` | Factor de espera entre reintentos (0 s, 2 s, 4 s…). Respeta `Retry-After` hasta 60 s. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` o `CRITICAL`. |
| `LOG_PATH` | `logs/monitor_dolar.log` | Archivo de log. Rota al llegar a 1 MB y conserva 5 anteriores. |

Si un valor es inválido, el programa no arranca y el mensaje indica qué variable corregir.

## Datos

Dos tablas. `cotizaciones` guarda el valor en el momento de cada consulta:

| Columna | Tipo | Descripción |
|---|---|---|
| `id` | INTEGER | Clave autoincremental |
| `fecha_consulta` | TEXT | Cuándo se consultó (ISO 8601, UTC) |
| `fuente` | TEXT | De dónde vino el dato: `dolarapi` |
| `tipo` | TEXT | `oficial`, `blue`, `bolsa` (MEP), `contadoconliqui` (CCL), `mayorista`, `cripto`, `tarjeta` |
| `compra` | REAL | Precio de compra; `NULL` si la fuente no lo informa |
| `venta` | REAL | Precio de venta; `NULL` si la fuente no lo informa |
| `fecha_actualizacion` | TEXT | Cuándo actualizó el valor la fuente (ISO 8601, UTC) |

`UNIQUE (fecha_consulta, tipo, fuente)` evita duplicados si una ejecución se repite. Un `CHECK` exige que haya compra o venta.

Cada ejecución registra el valor de todos los tipos en ese momento, aunque no hayan cambiado. Para quedarse solo con los cambios reales, se puede filtrar por `fecha_actualizacion`.

`historico` guarda un valor por día:

| Columna | Tipo | Descripción |
|---|---|---|
| `id` | INTEGER | Clave autoincremental |
| `fecha` | TEXT | El día (`AAAA-MM-DD`) |
| `fuente` | TEXT | De dónde vino el dato: `argentinadatos` |
| `tipo` | TEXT | Los mismos nombres de arriba, más `solidario`, un tipo que dejó de publicarse en 2023 |
| `compra` | REAL | Precio de compra, o `NULL` |
| `venta` | REAL | Precio de venta, o `NULL` |

`UNIQUE (fecha, tipo, fuente)` mantiene una fila por día. Si la fuente corrige un valor pasado, la fila se actualiza la próxima vez que se descarga el histórico.

### Consultas de ejemplo

Última cotización de cada tipo:

```sql
SELECT tipo, compra, venta, fecha_actualizacion
FROM cotizaciones
WHERE fecha_consulta = (SELECT MAX(fecha_consulta) FROM cotizaciones)
ORDER BY venta;
```

Brecha entre el blue y el oficial en cada consulta:

```sql
SELECT blue.fecha_consulta,
       blue.venta AS blue,
       oficial.venta AS oficial,
       ROUND((blue.venta / oficial.venta - 1) * 100, 1) AS brecha_pct
FROM cotizaciones AS blue
JOIN cotizaciones AS oficial
  ON oficial.fecha_consulta = blue.fecha_consulta
 AND oficial.fuente = blue.fuente
 AND oficial.tipo = 'oficial'
WHERE blue.tipo = 'blue'
ORDER BY blue.fecha_consulta DESC;
```

Variación diaria del blue en la última semana:

```sql
SELECT fecha, venta,
       ROUND((venta / LAG(venta) OVER (ORDER BY fecha) - 1) * 100, 2) AS variacion_pct
FROM historico
WHERE tipo = 'blue'
ORDER BY fecha DESC
LIMIT 7;
```

## Tests

```bash
python -m pytest
```

Los tests no dependen de la red ni de la base o el `.env` reales:

- **Cliente HTTP:** se prueba contra un servidor HTTP local levantado en el propio test, para verificar que los reintentos ocurren de verdad (los hace urllib3, por debajo de `requests`, así que un mock de `requests` los saltearía).
- **DolarApi y ArgentinaDatos:** usan extractos de respuestas reales, más elementos rotos de distintas formas.
- **SQLite y punto de entrada:** usan bases y logs temporales, y fuentes falsas.

GitHub Actions los corre en cada pull request y en cada cambio a `main`, con Python 3.11 y 3.12.

## Decisiones de diseño

- **Las fuentes están aisladas del resto.** Cada una traduce su API a un formato común, y el resto del pipeline solo conoce ese formato. Sumar otra fuente de cotizaciones del momento es agregar un archivo en `fuentes/` y una entrada en `FUENTES` (`__main__.py`).
- **Dos tablas, porque responden preguntas distintas.** `cotizaciones` registra cuánto valía cada dólar en el momento de una consulta; `historico`, cuánto valió en un día.
- **El histórico se descarga solo cuando falta algún día.** La API devuelve la serie completa (unos 3 MB), y bajarla en cada ejecución sería un desperdicio.
- **Los datos se validan al entrar.** Los formatos comunes rechazan precios no positivos y momentos de consulta sin zona horaria. Un elemento inválido se descarta y se registra, sin frenar al resto; si no queda ninguno válido, la fuente falla.
- **Una fuente caída no frena a las demás.** Su error se registra y el programa sigue; el código de salida avisa que algo falló.
- **Reintentos solo donde sirven.** Errores de red, 429 y 5xx, con backoff exponencial y respetando `Retry-After` hasta 60 segundos. Si una API pide esperar más, el pedido falla y se vuelve a intentar en la próxima ejecución. Un 404 o un 400 no se reintentan. Siempre con timeout.
- **Fechas en UTC y en texto ISO.** SQLite no tiene tipo fecha; con un formato fijo, ordenar el texto equivale a ordenar las fechas.
- **Precios como `float`.** `Decimal` sería más exacto para dinero, pero SQLite no lo soporta nativamente y acá solo se registran cotizaciones de dos decimales, sin cálculos acumulativos.
- **Pocas dependencias.** `requests` y `python-dotenv`; el resto es biblioteca estándar (`sqlite3`, `logging`, `dataclasses`).
- **Docker.**
  - Imagen `python:3.12-slim` que corre como usuario sin privilegios.
  - `.dockerignore` como lista de permitidos, para que un `.env` o un archivo con secretos nunca entre a la imagen.
  - [supercronic](https://github.com/aptible/supercronic) en lugar del cron clásico: pasa las variables de entorno, muestra la salida en `docker logs` y se detiene limpio. El binario se descarga verificando su SHA-256.

## Limitaciones conocidas

- La imagen descarga el binario de supercronic para **amd64**. En servidores ARM (por ejemplo, AWS Graviton o Apple Silicon) hay que cambiar la URL y el checksum en el `Dockerfile`.
- SQLite alcanza para un solo proceso que escribe cada hora. Para varios escritores concurrentes o mucho volumen, convendría una base cliente-servidor como PostgreSQL.
- **El histórico contiene un error de la fuente.** El `mayorista` queda en 366,45 desde la devaluación de diciembre de 2023 hasta el 10/01/2024, mientras el oficial ya superaba los 800. Los datos se guardan como se publican, así que un gráfico de ese período muestra un salto falso.

## Próximos pasos

- **Resumen diario con un modelo de lenguaje.** Un paso opcional que tome las cotizaciones del día y genere un resumen en lenguaje natural: variaciones, brecha entre tipos y hechos destacados.
- **Dashboard en Grafana** con la evolución de cada tipo de cambio.

## Cómo se construyó

Este proyecto lo desarrollé con [Claude Code](https://claude.com/claude-code) como asistente de programación, con una forma de trabajo definida de antemano:

- **Yo definí el alcance y el orden.** El agente propuso la estructura y cada paso, pero no avanzaba sin mi aprobación.
- **Cada decisión venía explicada.** Antes de implementar, el agente presentaba las alternativas y sus costos (por ejemplo, `float` frente a `Decimal`, o supercronic frente a cron). Pedí explicaciones de todo lo que no entendía, incluido el Dockerfile línea por línea.
- **Todo se verificó contra la realidad.** El cliente HTTP se probó contra la API real y contra un servidor local, la imagen se construyó y se ejecutó, y las consultas SQL de este README se corrieron sobre datos reales.
- **Historial trazable.** Commits organizados por paso, y pull requests a partir de la etapa de Docker. Los commits llevan la coautoría del agente.

## Licencia

[MIT](LICENSE)

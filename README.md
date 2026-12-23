# monitor-dolar

**English** | [Español](README.es.md)

[![Tests](https://github.com/maxsalibe/monitor-dolar/actions/workflows/tests.yml/badge.svg)](https://github.com/maxsalibe/monitor-dolar/actions/workflows/tests.yml)

A Python pipeline that fetches US dollar exchange rates in Argentina, stores them in SQLite, and runs on a schedule with Docker and cron.

It is meant to be a small but complete data pipeline: external configuration, retries on failure, error logging, data validation, tests, and containerized deployment.

> The code, comments, and log messages are in Spanish. This README explains the Spanish names you need to follow along.

## Why several dollar rates?

Argentina has several exchange rates for the US dollar at the same time. The gap between them is a closely watched economic indicator. This project tracks the following:

| Name in the data | What it is |
|---|---|
| `oficial` | Official retail rate, offered by banks |
| `mayorista` | Wholesale rate, used between banks and for foreign trade |
| `blue` | Informal (parallel) market rate |
| `bolsa` | MEP rate, implied by buying and selling securities locally |
| `contadoconliqui` | CCL rate, similar to MEP but settling the dollars abroad |
| `cripto` | Rate implied by crypto trading |
| `tarjeta` | Rate applied to card purchases in foreign currency |

## What it does

1. Queries the public [DolarApi](https://dolarapi.com/v1/dolares) API.
2. Validates each rate and converts it to a common format that doesn't depend on the source.
3. Stores one row per **query time, dollar type, and source** in SQLite.
4. Keeps a daily history going back to 2011, from [ArgentinaDatos](https://api.argentinadatos.com/v1/cotizaciones/dolares). If the program hasn't run for a while, the next run fills in the missing days.
5. Logs everything to a file that rotates by size. If a request fails, it retries; if it still fails, it logs the error and exits with an error code.
6. In Docker, it runs Monday to Friday, every hour from 10:00 to 18:00 (Argentina time).

```mermaid
flowchart LR
    cron["supercronic<br/>Mon-Fri, 10:00-18:00"] --> main["__main__.py<br/>orchestrates"]
    main --> fuente["fuentes/dolarapi.py"]
    fuente -- "GET with timeout<br/>and retries" --> api[("DolarApi")]
    fuente -- "list[Cotizacion]" --> main
    main --> hist["historico.py"]
    hist -- "only if a day<br/>is missing" --> api2[("ArgentinaDatos")]
    hist --> db
    main --> db["db.py"] --> sqlite[("SQLite<br/>data/cotizaciones.db")]
    main -. "info and errors" .-> log["logs/monitor_dolar.log"]
```

## Project structure

```
monitor-dolar/
├── monitor_dolar/
│   ├── __main__.py        # entry point: python -m monitor_dolar
│   ├── config.py          # reads and validates the configuration (.env)
│   ├── logging_setup.py   # logs to the console and to a rotating file
│   ├── http_client.py     # HTTP session with timeout and retries
│   ├── db.py              # SQLite schema and inserts
│   ├── historico.py       # keeps the daily history up to date
│   └── fuentes/           # "sources"
│       ├── modelo.py      # common formats: Cotizacion ("rate") and CotizacionDiaria ("daily rate")
│       ├── dolarapi.py    # DolarApi → Cotizacion
│       └── argentinadatos.py  # ArgentinaDatos → CotizacionDiaria
├── tests/                 # pytest, no network access needed
├── .github/workflows/     # runs the tests on GitHub
├── Dockerfile
├── docker-compose.yml
├── crontab                # schedule used by supercronic
├── .env.example           # configuration template
├── requirements.txt       # runtime dependencies
└── requirements-dev.txt   # + pytest
```

## How to run it

### With Docker (recommended)

Requires Docker with Compose.

```bash
git clone https://github.com/maxsalibe/monitor-dolar.git
cd monitor-dolar
cp .env.example .env
docker compose up -d --build
```

The container keeps running and executes the pipeline on the schedule in [`crontab`](crontab). The database and the log are stored in the project's `data/` and `logs/` folders, so they survive even if the container is removed.

```bash
docker compose logs -f                                       # follow the log
docker compose exec monitor-dolar python -m monitor_dolar    # run it now
docker compose down                                          # stop (data is kept)
```

> On a Linux server, `data/` and `logs/` must be writable by the user with UID 1000, which is the one the container uses: `sudo chown -R 1000:1000 data logs`.

### With Python

Requires Python 3.11 or later.

```bash
python -m venv .venv
source .venv/bin/activate          # on Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env
python -m monitor_dolar
```

The program doesn't depend on Docker: to schedule it without Docker, use the system's cron or Windows Task Scheduler.

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | A source failed, or there was an unexpected error (logged with its traceback) |
| `2` | Invalid configuration; nothing was queried |

## Configuration

Settings come from environment variables or from a `.env` file (see [`.env.example`](.env.example)). If a variable is set in both places, the environment variable wins, so Docker or cron can override a value without editing the file.

| Variable | Default | Description |
|---|---|---|
| `DB_PATH` | `data/cotizaciones.db` | Database path. Relative paths are resolved from the project root. |
| `DOLARAPI_BASE_URL` | `https://dolarapi.com/v1` | DolarApi base URL. |
| `ARGENTINADATOS_BASE_URL` | `https://api.argentinadatos.com/v1` | ArgentinaDatos base URL. |
| `HTTP_TIMEOUT` | `10` | Maximum seconds to wait per request. |
| `HTTP_MAX_RETRIES` | `3` | Retries on network errors, 429, and 5xx. |
| `HTTP_BACKOFF_FACTOR` | `1` | Backoff factor between retries (0 s, 2 s, 4 s…). `Retry-After` is honored up to 60 s. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. |
| `LOG_PATH` | `logs/monitor_dolar.log` | Log file. Rotates at 1 MB and keeps the 5 previous files. |

If a value is invalid, the program doesn't start, and the message says which variable to fix.

## Data

Two tables. `cotizaciones` ("rates") stores the value at the moment of each query:

| Column | Type | Description |
|---|---|---|
| `id` | INTEGER | Auto-assigned key |
| `fecha_consulta` | TEXT | When the rate was queried (ISO 8601, UTC) |
| `fuente` | TEXT | Source of the data: `dolarapi` |
| `tipo` | TEXT | Dollar type (see the [table above](#why-several-dollar-rates)) |
| `compra` | REAL | Buy price in pesos; `NULL` if the source doesn't report it |
| `venta` | REAL | Sell price in pesos; `NULL` if the source doesn't report it |
| `fecha_actualizacion` | TEXT | When the source last updated the rate (ISO 8601, UTC) |

`UNIQUE (fecha_consulta, tipo, fuente)` prevents duplicates if a run is repeated. A `CHECK` requires at least one of the two prices.

Each run records every rate at that moment, even if it hasn't changed. To keep only actual changes, filter by `fecha_actualizacion`.

`historico` ("history") stores one value per day:

| Column | Type | Description |
|---|---|---|
| `id` | INTEGER | Auto-assigned key |
| `fecha` | TEXT | The day (`YYYY-MM-DD`) |
| `fuente` | TEXT | Source of the data: `argentinadatos` |
| `tipo` | TEXT | Same names as above, plus `solidario`, a rate that was discontinued in 2023 |
| `compra` | REAL | Buy price in pesos, or `NULL` |
| `venta` | REAL | Sell price in pesos, or `NULL` |

`UNIQUE (fecha, tipo, fuente)` keeps one row per day. If the source corrects a past value, the row is updated the next time the history is downloaded.

### Sample queries

Latest rate of each type:

```sql
SELECT tipo, compra, venta, fecha_actualizacion
FROM cotizaciones
WHERE fecha_consulta = (SELECT MAX(fecha_consulta) FROM cotizaciones)
ORDER BY venta;
```

Gap between the blue and official rates at each query time (`brecha_pct`, in percent):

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

Daily change of the blue rate over the last week (`variacion_pct`, in percent):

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

The tests don't depend on the network or on the real database or `.env`:

- **HTTP client:** tested against a local HTTP server started by the test itself, to verify that retries really happen. urllib3 performs them underneath `requests`, so mocking `requests` would skip them.
- **DolarApi and ArgentinaDatos:** use excerpts of real responses, plus items broken in different ways.
- **SQLite and entry point:** use temporary databases and logs, and fake sources.

GitHub Actions runs them on every pull request and every change to `main`, with Python 3.11 and 3.12.

## Design decisions

- **Sources are isolated from the rest.** Each one translates its API into a common format, and the rest of the pipeline only knows that format. Adding another source of current rates means adding a file in `fuentes/` and an entry in `FUENTES` (`__main__.py`).
- **Two tables, because they answer different questions.** `cotizaciones` records what each rate was at the moment of a query; `historico`, what it was on a given day.
- **The history is downloaded only when a day is missing.** The API returns the full series (about 3 MB), so downloading it on every hourly run would be wasteful.
- **Data is validated on the way in.** The common formats reject non-positive prices, and query times without a time zone. An invalid item is logged and discarded without stopping the rest; if no valid items are left, the source fails.
- **One failing source doesn't stop the others.** Its error is logged and the program continues; the exit code reports that something failed.
- **Retries only where they help.** Network errors, 429, and 5xx are retried with exponential backoff, honoring `Retry-After` up to 60 seconds. If an API asks for a longer wait, the request fails and the next run tries again. A 404 or a 400 is not retried. Every request has a timeout.
- **Dates in UTC, stored as ISO text.** SQLite has no date type; with a fixed format, sorting the text is the same as sorting the dates.
- **Prices as `float`.** `Decimal` would be more precise for money, but SQLite doesn't support it natively, and this project only records rates with two decimals, with no cumulative calculations.
- **Few dependencies.** `requests` and `python-dotenv`; everything else is the standard library (`sqlite3`, `logging`, `dataclasses`).
- **Docker.**
  - `python:3.12-slim` image running as an unprivileged user.
  - `.dockerignore` works as an allowlist, so a `.env` or a file with secrets doesn't end up in the image by accident.
  - [supercronic](https://github.com/aptible/supercronic) instead of classic cron: it passes environment variables through, shows output in `docker logs`, and shuts down cleanly. The binary is verified against its SHA-256 when downloaded.

## Known limitations

- The image downloads the **amd64** supercronic binary. On ARM servers (such as AWS Graviton or Apple Silicon), change the URL and checksum in the `Dockerfile`.
- SQLite is enough for a single process that writes once an hour. For several concurrent writers or large volumes, a client-server database such as PostgreSQL would be a better fit.
- **The history contains an error from the source.** The `mayorista` rate stays at 366.45 from the December 2023 devaluation until January 10, 2024, while the official rate was already above 800. The data is stored as published, so a chart of that period shows a false jump.

## Next steps

- **Daily summary with a language model.** An optional step that takes the day's rates and writes a plain-language summary: changes, gaps between rates, and highlights.
- **Grafana dashboard** showing how each rate has changed over time.

## How it was built

I developed this project with [Claude Code](https://claude.com/claude-code) as a coding assistant, following a way of working I set from the start:

- **I defined the scope and the order.** The agent proposed the structure and each step, but didn't move forward without my approval.
- **Decisions came with explanations.** The agent presented the main alternatives and their trade-offs (for example, `float` versus `Decimal`, or supercronic versus cron). I asked for explanations of whatever I didn't understand, including the Dockerfile, line by line.
- **Everything was checked against the real thing.** The HTTP client was tested against the real API and a local server, the image was built and run, and the SQL queries in this README were run on real data.
- **Traceable history.** Commits organized by step, and pull requests from the Docker stage onward. The commits credit the agent as co-author.

## License

[MIT](LICENSE)

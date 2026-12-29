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
7. Optionally, [an agent](#ask-the-agent) answers questions about the stored data in plain language.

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
│   ├── agente/            # "agent": answers questions about the history
│   │   ├── bucle.py       # the loop between the model and the tools
│   │   └── herramientas.py  # what the model can ask for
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
├── requirements-agente.txt  # + the agent's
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

## Ask the agent

An optional agent answers questions in plain language about the stored history, using [Claude](https://platform.claude.com/docs/en/home). It needs an Anthropic API key, which is paid; the pipeline works without it.

```bash
pip install -r requirements-agente.txt    # already included in requirements-dev.txt
# set ANTHROPIC_API_KEY in .env, and run the pipeline at least once
python -m monitor_dolar.agente "your question"
```

It answers in Spanish:

```console
$ python -m monitor_dolar.agente "¿Qué diferencia había entre el blue y el oficial el 10 de enero de 2024?"
  [Herramienta consultar_cotizaciones {"tipo": "blue", "desde": "2024-01-10", "hasta": "2024-01-10"}]
  [Herramienta consultar_cotizaciones {"tipo": "oficial", "desde": "2024-01-10", "hasta": "2024-01-10"}]
El 10 de enero de 2024, el blue estaba $315,50 por encima del oficial a la venta, una brecha de alrededor del 37,8%.
[...]
(2 pasos, 2255 tokens de entrada, 390 de salida)
```

**How it works.** The model never touches the database: it can only ask for one of the tools below.

```mermaid
flowchart LR
    pregunta["question"] --> modelo["Claude"]
    modelo -- "asks for a tool" --> programa["program<br/>validates and runs it"]
    programa -- "fixed SQL,<br/>read-only" --> base[("SQLite")]
    programa -- "result" --> modelo
    modelo -- "has what it needs" --> respuesta["answer"]
```

| Tool | What it returns |
|---|---|
| `consultar_cotizaciones` | Daily prices of one dollar type between two dates (up to 92 days) |
| `buscar_ultima_fecha` | The last date a price was below or above a given value |

- **It can't change the data.** The database is opened read-only, and the SQL is written in the code. The model only chooses the dollar type, dates, and values, which are validated before use.
- **It can't loop forever.** There is a limit of 8 calls to the model per question.
- **It can recover from its own mistakes.** If it asks for something invalid, it gets the error back and can correct the request.
- **It says how fresh the data is.** Every result includes the last date available.

### A failure and its fix

*"When was the last time the MEP rate was below 1,200 pesos?"* got the right answer, but at 11 times the cost of a simple question. The only tool returned raw daily prices, so the model had to read a year and a half of them to find one date. Adding `buscar_ultima_fecha` moved the search to SQL:

| | Before | After |
|---|---|---|
| Database queries | 7 | 2 |
| Input tokens | 39,973 | 4,710 |
| Cost (Claude Opus 5.6) | US$ 0.19 | US$ 0.03 |
| Answer | Correct | Correct |

This is one run of one question on each side. A set of questions with known answers, to measure changes more reliably, is the next step.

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
| `ANTHROPIC_API_KEY` | | Claude API key. Only the agent uses it. |
| `AGENTE_MODELO` | `claude-opus-5-6` | Claude model the agent uses. |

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
- **Agent:** uses the real Anthropic library against a simulated API, so the tests cost nothing and also check what is sent.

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
- **The agent's loop is written by hand.** Anthropic's library can run it, but writing it makes it possible to stop midway, for example to ask a person for approval.
- **Few dependencies.** `requests` and `python-dotenv`, plus `anthropic` only for the agent; everything else is the standard library (`sqlite3`, `logging`, `dataclasses`).
- **Docker.**
  - `python:3.12-slim` image running as an unprivileged user.
  - `.dockerignore` works as an allowlist, so a `.env` or a file with secrets doesn't end up in the image by accident.
  - [supercronic](https://github.com/aptible/supercronic) instead of classic cron: it passes environment variables through, shows output in `docker logs`, and shuts down cleanly. The binary is verified against its SHA-256 when downloaded.

## Known limitations

- The image downloads the **amd64** supercronic binary. On ARM servers (such as AWS Graviton or Apple Silicon), change the URL and checksum in the `Dockerfile`.
- SQLite is enough for a single process that writes once an hour. For several concurrent writers or large volumes, a client-server database such as PostgreSQL would be a better fit.
- **The history contains errors from the source: rates that stay frozen for weeks.** `mayorista` stays at 366.45 from the December 2023 devaluation until January 10, 2024, while the official rate was already above 800, and it freezes again for 50 and 71 days during 2024. `cripto` doesn't change for 47 days in October and November 2025, nor `bolsa` for 16 days in December 2025. The data is stored as published, and nothing flags it yet.
- The agent only knows the daily history, not the values of the moment, and doesn't remember previous questions.

## Next steps

- **Evaluate the agent** with a set of questions with known answers, measuring accuracy and cost, and use it to compare models.
- **Detect frozen rates** and mark them as doubtful, so the agent can warn about them.
- **Daily summary with a language model.** An optional step that takes the day's rates and writes a plain-language summary: changes, gaps between rates, and highlights.
- **Grafana dashboard** showing how each rate has changed over time.

## How it was built

I developed this project with [Claude Code](https://claude.com/claude-code) as a coding assistant, following a way of working I set from the start:

- **I defined the scope and the order.** Claude Code proposed the structure and each step, but didn't move forward without my approval.
- **Decisions came with explanations.** It presented the main alternatives and their trade-offs (for example, `float` versus `Decimal`, or supercronic versus cron). I asked for explanations of whatever I didn't understand, including the Dockerfile, line by line.
- **Everything was checked against the real thing.** The HTTP client was tested against the real API and a local server, the image was built and run, and the SQL queries in this README were run on real data.
- **Traceable history.** Commits organized by step, and pull requests from the Docker stage onward. The commits credit Claude as co-author.

## License

[MIT](LICENSE)

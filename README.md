# Kandilli

[![CI](https://github.com/curiousignite/kandilli/actions/workflows/ci.yml/badge.svg)](https://github.com/curiousignite/kandilli/actions/workflows/ci.yml)

Earthquake monitor and REST API for Türkiye. It collects reports from
[AFAD](https://deprem.afad.gov.tr/event-service) and the
[Kandilli Observatory](http://www.koeri.boun.edu.tr/scripts/lst0.asp), stores them in
PostgreSQL, and sends push alerts through [ntfy](https://ntfy.sh).

> [!WARNING]
> This is a hobby project, not an early-warning system. Alerts arrive only after the sources
> publish an earthquake. Follow AFAD for official information.

## How it works

```
AFAD (JSON API) ─────┐
                     ├─> monitor ──> PostgreSQL ──> REST API (FastAPI)
Kandilli (web page) ─┘      └──────> ntfy push alerts
```

- **One alert per earthquake.** The two sources report the same event with slightly different
  times and positions. Reports within 60 seconds and 1 degree of each other count as one, unless
  the new one is at least 0.5 magnitude stronger.
- **Failures are isolated.** If one source is down, the other still works. If ntfy is down, the
  alert is retried on the next poll, for up to an hour after the earthquake.
- **Revisions are applied.** The last 6 hours are re-read on every poll, so an earthquake revised
  above the threshold still triggers an alert.

## Run it

Requires Docker with Compose.

```sh
cp .env.example .env   # then set POSTGRES_PASSWORD and, optionally, NTFY_URL
docker compose up -d --build
```

The API is at <http://localhost:8000>, with interactive documentation at
<http://localhost:8000/docs>.

| Setting | Default | Meaning |
|---|---|---|
| `POSTGRES_PASSWORD` | required | Database password, letters and digits only |
| `NTFY_URL` | empty | Full ntfy topic URL. If empty, alerts are only logged |
| `ALERT_MAGNITUDE` | `4.0` | Smallest magnitude that triggers an alert |
| `POLL_SECONDS` | `60` | Time between polls, at least 10 |

## API

| Endpoint | Description |
|---|---|
| `GET /earthquakes` | Newest first. Filters: `min_magnitude`, `since`, `until`, `source`, `limit`, `offset` |
| `GET /earthquakes/{id}` | One report |
| `GET /health` | Checks the database connection |

```sh
curl "http://localhost:8000/earthquakes?min_magnitude=4&since=2026-12-01T00:00:00Z"
```

`since` and `until` need a time zone. The list contains each source's own report, so the same
earthquake can appear once per source.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
export TEST_DATABASE_URL=postgresql://user:password@localhost/kandilli_test
pytest
ruff check . && ruff format --check .
```

Tests wipe the `earthquakes` table in `TEST_DATABASE_URL`, so use a separate database. Without
that variable, the database tests are skipped.

## Known limitation

Kandilli does not publish event IDs, so its reports are identified by their time. If Kandilli
revises the time of an earthquake, it is stored as a second report.

"""Read-only REST API over the stored earthquakes."""

import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import AwareDatetime, BaseModel

from kandilli import db

COLUMNS = """id, source, occurred_at, magnitude, magnitude_type,
             latitude, longitude, depth_km, location"""


class EarthquakeOut(BaseModel):
    id: int
    source: Literal["afad", "kandilli"]
    occurred_at: AwareDatetime
    magnitude: float
    magnitude_type: str
    latitude: float
    longitude: float
    depth_km: float
    location: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        kwargs={"row_factory": dict_row},
        check=ConnectionPool.check_connection,
        timeout=5,
    ) as pool:
        with pool.connection(timeout=30) as conn:
            db.init_schema(conn)
        app.state.pool = pool
        yield


app = FastAPI(title="Kandilli Earthquake API", version="2.0.0", lifespan=lifespan)


def get_conn(request: Request):
    try:
        with request.app.state.pool.connection() as conn:
            yield conn
    except (PoolTimeout, psycopg.OperationalError) as error:
        raise HTTPException(503, "Database unavailable") from error


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


@app.get("/health")
def health(conn: Conn) -> dict[str, str]:
    conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/earthquakes")
def list_earthquakes(
    conn: Conn,
    min_magnitude: Annotated[float, Query(ge=0, le=10)] = 0,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    source: Literal["afad", "kandilli"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[EarthquakeOut]:
    """List reports, newest first. Both sources may report the same earthquake."""
    return conn.execute(
        f"""
        SELECT {COLUMNS} FROM earthquakes
        WHERE magnitude >= %(min_magnitude)s
          AND (%(since)s::timestamptz IS NULL OR occurred_at >= %(since)s)
          AND (%(until)s::timestamptz IS NULL OR occurred_at <= %(until)s)
          AND (%(source)s::text IS NULL OR source = %(source)s)
        ORDER BY occurred_at DESC, id DESC
        LIMIT %(limit)s OFFSET %(offset)s
        """,
        {
            "min_magnitude": min_magnitude,
            "since": since,
            "until": until,
            "source": source,
            "limit": limit,
            "offset": offset,
        },
    ).fetchall()


@app.get("/earthquakes/{earthquake_id}")
def get_earthquake(conn: Conn, earthquake_id: int) -> EarthquakeOut:
    row = conn.execute(
        f"SELECT {COLUMNS} FROM earthquakes WHERE id = %s", (earthquake_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Earthquake not found")
    return row

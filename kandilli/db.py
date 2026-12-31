"""PostgreSQL storage."""

from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime, timedelta
from importlib.resources import files

import psycopg

from kandilli.sources import Earthquake

# Reports this close together are treated as the same earthquake, because AFAD and
# Kandilli locate the same event at slightly different times and coordinates.
SAME_EVENT_SECONDS = 60
SAME_EVENT_DEGREES = 1.0
# A nearby report this much stronger than the last alert is worth a new one: it is either
# a larger second shock or a significant upward revision.
REALERT_MAGNITUDE_STEP = 0.5


def init_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        # The API and the monitor may start together; let one create the schema at a time.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('kandilli-schema'))")
        conn.execute(files("kandilli").joinpath("schema.sql").read_text())


def save(conn: psycopg.Connection, earthquakes: Iterable[Earthquake]) -> None:
    """Insert new reports and apply revisions to ones we already have."""
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO earthquakes (source, source_id, occurred_at, magnitude, magnitude_type,
                                     latitude, longitude, depth_km, location)
            VALUES (%(source)s, %(source_id)s, %(occurred_at)s, %(magnitude)s, %(magnitude_type)s,
                    %(latitude)s, %(longitude)s, %(depth_km)s, %(location)s)
            ON CONFLICT (source, source_id) DO UPDATE SET
                occurred_at = EXCLUDED.occurred_at,
                magnitude = EXCLUDED.magnitude,
                magnitude_type = EXCLUDED.magnitude_type,
                latitude = EXCLUDED.latitude,
                longitude = EXCLUDED.longitude,
                depth_km = EXCLUDED.depth_km,
                location = EXCLUDED.location
            """,
            [asdict(e) for e in earthquakes],
        )


def next_alert(
    conn: psycopg.Connection, now: datetime, max_age: timedelta, min_magnitude: float
) -> dict | None:
    """Return the strongest recent earthquake that nobody has been alerted about yet."""
    return conn.execute(
        """
        SELECT id, occurred_at, magnitude, location
        FROM earthquakes e
        WHERE magnitude >= %(min_magnitude)s
          AND occurred_at >= %(oldest)s
          AND NOT EXISTS (
              SELECT 1 FROM earthquakes sent
              WHERE sent.alerted_magnitude > e.magnitude - %(step)s::numeric
                AND sent.occurred_at BETWEEN e.occurred_at - %(window)s
                                       AND e.occurred_at + %(window)s
                AND abs(sent.latitude - e.latitude) <= %(degrees)s
                AND abs(sent.longitude - e.longitude) <= %(degrees)s
          )
        ORDER BY magnitude DESC, id
        LIMIT 1
        """,
        {
            "min_magnitude": min_magnitude,
            "oldest": now - max_age,
            "step": REALERT_MAGNITUDE_STEP,
            "window": timedelta(seconds=SAME_EVENT_SECONDS),
            "degrees": SAME_EVENT_DEGREES,
        },
    ).fetchone()


def mark_alerted(conn: psycopg.Connection, earthquake_id: int) -> None:
    conn.execute(
        "UPDATE earthquakes SET alerted_magnitude = magnitude WHERE id = %s", (earthquake_id,)
    )

"""Poll both sources, store what they report, and send push alerts through ntfy."""

import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import psycopg
from psycopg.rows import dict_row

from kandilli import db
from kandilli.sources import TURKEY, fetch_afad, fetch_kandilli

log = logging.getLogger(__name__)

# Re-read a few hours on every poll to pick up late reports and revisions.
LOOKBACK = timedelta(hours=6)
# Do not alert for older earthquakes, e.g. on first start or after an outage.
ALERT_MAX_AGE = timedelta(hours=1)


@dataclass(frozen=True)
class Settings:
    database_url: str
    ntfy_url: str | None
    alert_magnitude: float
    poll_seconds: float

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            database_url=os.environ["DATABASE_URL"],
            ntfy_url=os.environ.get("NTFY_URL") or None,
            alert_magnitude=float(os.environ.get("ALERT_MAGNITUDE", "4.0")),
            poll_seconds=float(os.environ.get("POLL_SECONDS", "60")),
        )
        if settings.poll_seconds < 10:
            raise ValueError("POLL_SECONDS must be at least 10, to avoid overloading the sources")
        return settings


def collect(conn: psycopg.Connection, client: httpx.Client, now: datetime) -> None:
    """Store the latest reports. One source failing must not stop the other."""
    for fetch in (fetch_afad, fetch_kandilli):
        try:
            earthquakes = fetch(client, now - LOOKBACK, now)
        except (httpx.HTTPError, ValueError) as error:
            log.error("%s failed: %r", fetch.__name__, error)
            continue
        db.save(conn, earthquakes)


def send_alerts(
    conn: psycopg.Connection, client: httpx.Client, now: datetime, settings: Settings
) -> None:
    while quake := db.next_alert(conn, now, ALERT_MAX_AGE, settings.alert_magnitude):
        local_time = quake["occurred_at"].astimezone(TURKEY).strftime("%H:%M:%S")
        message = f"{local_time} - {quake['location']}: {quake['magnitude']} büyüklüğünde deprem"
        log.warning("ALERT %s", message)
        if settings.ntfy_url:
            try:
                client.post(
                    settings.ntfy_url,
                    content=message.encode(),
                    headers={"Title": "Deprem", "Priority": "urgent", "Tags": "warning"},
                ).raise_for_status()
            except httpx.HTTPError as error:
                log.error("ntfy failed, will retry on the next poll: %r", error)
                return
        db.mark_alerted(conn, quake["id"])


def poll(client: httpx.Client, settings: Settings) -> None:
    now = datetime.now(UTC)
    # A connection per poll means a database restart only costs us one cycle.
    with psycopg.connect(
        settings.database_url, autocommit=True, row_factory=dict_row, connect_timeout=10
    ) as conn:
        db.init_schema(conn)
        collect(conn, client, now)
        send_alerts(conn, client, now, settings)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()
    log.info("Monitoring started, alerting from magnitude %s", settings.alert_magnitude)
    with httpx.Client(timeout=20, follow_redirects=True) as client:
        while True:
            try:
                poll(client, settings)
            except psycopg.OperationalError as error:
                log.error("Database unavailable: %s", error)
            time.sleep(settings.poll_seconds)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

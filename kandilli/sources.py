"""Fetch and parse earthquakes from AFAD and the Kandilli Observatory."""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

import httpx

log = logging.getLogger(__name__)

AFAD_URL = "https://deprem.afad.gov.tr/apiv2/event/filter"
KANDILLI_URL = "http://www.koeri.boun.edu.tr/scripts/lst0.asp"

# Kandilli publishes Turkish local time (UTC+3 all year); AFAD publishes UTC.
TURKEY = timezone(timedelta(hours=3))

KANDILLI_ROW = re.compile(
    r"(?P<time>\d{4}\.\d{2}\.\d{2}\s+\d{2}:\d{2}:\d{2})\s+"
    r"(?P<lat>-?[\d.]+)\s+(?P<lon>-?[\d.]+)\s+(?P<depth>-?[\d.]+)\s+"
    r"(?P<md>-\.-|[\d.]+)\s+(?P<ml>-\.-|[\d.]+)\s+(?P<mw>-\.-|[\d.]+)\s+"
    r"(?P<location>.+?)(?:\s{2,}.*)?$"
)


@dataclass(frozen=True)
class Earthquake:
    source: str
    source_id: str
    occurred_at: datetime
    magnitude: float
    magnitude_type: str
    latitude: float
    longitude: float
    depth_km: float
    location: str


def fetch_afad(client: httpx.Client, since: datetime, until: datetime) -> list[Earthquake]:
    params = {
        "start": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        "end": until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
    }
    response = client.get(AFAD_URL, params=params)
    response.raise_for_status()
    return parse_afad(response.json())


def parse_afad(events: list[dict]) -> list[Earthquake]:
    if not isinstance(events, list):
        raise ValueError("AFAD response is not a list")
    earthquakes = []
    for event in events:
        try:
            place = [event.get("neighborhood"), event["location"]]
            earthquakes.append(
                Earthquake(
                    source="afad",
                    source_id=str(event["eventID"]),
                    occurred_at=datetime.fromisoformat(event["date"]).replace(tzinfo=UTC),
                    magnitude=float(event["magnitude"]),
                    magnitude_type=event["type"].upper(),
                    latitude=float(event["latitude"]),
                    longitude=float(event["longitude"]),
                    depth_km=float(event["depth"]),
                    location=", ".join(part for part in place if part),
                )
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            log.warning("Skipping malformed AFAD event: %r", event)
    return earthquakes


def fetch_kandilli(client: httpx.Client, since: datetime, until: datetime) -> list[Earthquake]:
    response = client.get(KANDILLI_URL)
    response.raise_for_status()
    # The page is windows-1254 but does not say so in its headers.
    earthquakes = parse_kandilli(response.content.decode("windows-1254", errors="replace"))
    return [e for e in earthquakes if since <= e.occurred_at <= until]


def parse_kandilli(html: str) -> list[Earthquake]:
    table = re.search(r"<pre>(.*?)</pre>", html, flags=re.DOTALL | re.IGNORECASE)
    if table is None:
        raise ValueError("Kandilli page has no <pre> table")
    earthquakes = []
    for line in table[1].splitlines():
        if not re.match(r"\d{4}\.\d{2}\.\d{2}\s", line):
            continue  # headings
        try:
            earthquakes.append(_parse_kandilli_row(line.rstrip()))
        except ValueError:
            log.warning("Skipping malformed Kandilli row: %r", line)
    if not earthquakes:
        raise ValueError("Kandilli table has no readable rows")
    return earthquakes


def _parse_kandilli_row(line: str) -> Earthquake:
    row = KANDILLI_ROW.match(line)
    if row is None:
        raise ValueError("unexpected row format")
    # Moment magnitude is the most reliable for large earthquakes, so prefer it.
    for column in ("mw", "ml", "md"):
        if row[column] != "-.-":
            magnitude, magnitude_type = float(row[column]), column.upper()
            break
    else:
        raise ValueError("row has no magnitude")
    occurred_at = datetime.strptime(" ".join(row["time"].split()), "%Y.%m.%d %H:%M:%S")
    return Earthquake(
        source="kandilli",
        source_id=occurred_at.isoformat(),  # Kandilli has no event IDs
        occurred_at=occurred_at.replace(tzinfo=TURKEY),
        magnitude=magnitude,
        magnitude_type=magnitude_type,
        latitude=float(row["lat"]),
        longitude=float(row["lon"]),
        depth_km=float(row["depth"]),
        location=row["location"],
    )

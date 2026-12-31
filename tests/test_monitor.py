from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from kandilli import db
from kandilli.monitor import Settings, collect, send_alerts
from kandilli.sources import Earthquake

NOW = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
SETTINGS = Settings("unused", "http://ntfy.test/quakes", alert_magnitude=4.0, poll_seconds=60)
AFAD = Earthquake(
    source="afad",
    source_id="1",
    occurred_at=NOW - timedelta(minutes=5),
    magnitude=4.6,
    magnitude_type="MW",
    latitude=38.90,
    longitude=27.82,
    depth_km=7,
    location="Akhisar (Manisa)",
)
KANDILLI = replace(
    AFAD,
    source="kandilli",
    occurred_at=AFAD.occurred_at - timedelta(seconds=2),
    magnitude=4.5,
    latitude=38.89,
    longitude=27.80,
)


class Ntfy:
    def __init__(self):
        self.status = 200
        self.messages = []
        self.client = httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request):
        if self.status == 200:
            self.messages.append(request.content.decode())
        return httpx.Response(self.status)


@pytest.fixture
def ntfy():
    return Ntfy()


def run(conn, ntfy, *quakes, now=NOW):
    db.save(conn, quakes)
    send_alerts(conn, ntfy.client, now, SETTINGS)


def test_same_earthquake_alerts_once_across_polls_and_sources(conn, ntfy):
    run(conn, ntfy, AFAD)
    run(conn, ntfy, AFAD, KANDILLI)
    run(conn, ntfy, AFAD, KANDILLI)
    assert ntfy.messages == ["08:55:00 - Akhisar (Manisa): 4.6 büyüklüğünde deprem"]


def test_different_place_or_time_is_a_different_earthquake(conn, ntfy):
    elsewhere = replace(AFAD, source_id="2", latitude=36.0)
    later = replace(AFAD, source_id="3", occurred_at=AFAD.occurred_at + timedelta(minutes=2))
    run(conn, ntfy, AFAD, elsewhere, later)
    assert len(ntfy.messages) == 3


def test_much_stronger_second_shock_is_not_suppressed(conn, ntfy):
    run(conn, ntfy, AFAD)
    run(conn, ntfy, replace(AFAD, source_id="2", magnitude=7.1))
    assert len(ntfy.messages) == 2


def test_revision_above_threshold_or_much_stronger_alerts(conn, ntfy):
    run(conn, ntfy, replace(AFAD, magnitude=3.9))
    assert ntfy.messages == []
    for magnitude, expected in [(4.0, 1), (4.4, 1), (4.5, 2)]:
        run(conn, ntfy, replace(AFAD, magnitude=magnitude))
        assert len(ntfy.messages) == expected
    assert conn.execute("SELECT count(*) AS n FROM earthquakes").fetchone()["n"] == 1


def test_old_earthquakes_are_stored_but_not_alerted(conn, ntfy):
    run(conn, ntfy, replace(AFAD, occurred_at=NOW - timedelta(hours=2)))
    assert ntfy.messages == []


def test_failed_notification_is_retried(conn, ntfy):
    ntfy.status = 500
    run(conn, ntfy, AFAD)
    ntfy.status = 200
    run(conn, ntfy, AFAD)
    assert len(ntfy.messages) == 1


@pytest.mark.parametrize(
    "afad", [httpx.Response(503), httpx.Response(200, text="<html>error</html>"), None]
)
def test_one_source_failing_does_not_stop_the_other(conn, afad):
    row = "2026.12.31 08:55:00  38.8922  27.8007  14.7  -.-  4.5  -.-   AKHISAR (MANISA)    x"

    def handler(request):
        if "afad" not in request.url.host:
            return httpx.Response(200, text=f"<pre>\n{row}\n</pre>")
        if afad is None:
            raise httpx.ReadTimeout("timed out")
        return afad

    collect(conn, httpx.Client(transport=httpx.MockTransport(handler)), NOW)
    rows = conn.execute("SELECT source FROM earthquakes").fetchall()
    assert rows == [{"source": "kandilli"}]

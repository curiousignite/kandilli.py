from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_monitor import AFAD, KANDILLI

from kandilli import db
from kandilli.api import app


@pytest.fixture
def client(database_url, conn, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", database_url)
    small = replace(
        AFAD, source_id="2", magnitude=1.5, occurred_at=AFAD.occurred_at - timedelta(days=1)
    )
    db.save(conn, [AFAD, KANDILLI, small])
    with TestClient(app) as test_client:
        yield test_client


def magnitudes(response):
    assert response.status_code == 200, response.text
    return [quake["magnitude"] for quake in response.json()]


def test_lists_newest_first(client):
    assert magnitudes(client.get("/earthquakes")) == [4.6, 4.5, 1.5]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"min_magnitude": 4.6}, [4.6]),
        ({"source": "kandilli"}, [4.5]),
        ({"since": "2026-12-31T00:00:00Z"}, [4.6, 4.5]),
        ({"until": "2026-12-31T03:00:00+03:00"}, [1.5]),
        ({"limit": 1, "offset": 1}, [4.5]),
    ],
)
def test_filters(client, params, expected):
    assert magnitudes(client.get("/earthquakes", params=params)) == expected


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 501}, {"source": "usgs"}, {"since": "2026-12-31T00:00:00"}],
)
def test_invalid_filters_are_rejected(client, params):
    assert client.get("/earthquakes", params=params).status_code == 422


def test_get_one(client):
    quake = client.get("/earthquakes").json()[0]
    assert client.get(f"/earthquakes/{quake['id']}").json() == quake
    assert client.get("/earthquakes/999999").status_code == 404


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}

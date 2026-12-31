import os

import psycopg
import pytest
from psycopg.rows import dict_row

from kandilli import db


@pytest.fixture
def database_url():
    """An empty database. Uses its own variable because the table is wiped for every test."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS earthquakes")
        db.init_schema(conn)
    return url


@pytest.fixture
def conn(database_url):
    with psycopg.connect(database_url, autocommit=True, row_factory=dict_row) as connection:
        yield connection

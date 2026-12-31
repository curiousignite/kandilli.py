from datetime import UTC, datetime

import httpx
import pytest

from kandilli.sources import fetch_afad, fetch_kandilli, parse_afad, parse_kandilli

ROW = (
    "2026.12.31 00:02:00  38.8922   27.8007       14.7      {md}  {ml}  {mw}   "
    "DOGUCA-AKHISAR (MANISA)                           İlksel"
)
AFAD_EVENT = {
    "eventID": "739704",
    "location": "Akhisar (Manisa)",
    "latitude": "38.89633",
    "longitude": "27.82167",
    "depth": "7",
    "type": "MW",
    "magnitude": "4.6",
    "neighborhood": "Hürriyet",
    "date": "2026-12-31T05:20:15",
}


def page(*rows):
    return "<html><pre>\nTarih  Saat\n---------- --------\n" + "\r\n".join(rows) + "\n</pre></html>"


def row(md="-.-", ml="-.-", mw="-.-"):
    return ROW.format(md=md, ml=ml, mw=mw)


def test_kandilli_row_is_parsed_with_turkish_time_converted_to_utc():
    [quake] = parse_kandilli(page(row(ml="3.7")))
    assert quake.occurred_at == datetime(2026, 12, 30, 21, 2, tzinfo=UTC)
    assert (quake.magnitude, quake.magnitude_type) == (3.7, "ML")
    assert (quake.latitude, quake.longitude, quake.depth_km) == (38.8922, 27.8007, 14.7)
    assert quake.location == "DOGUCA-AKHISAR (MANISA)"


def test_kandilli_prefers_moment_magnitude_and_accepts_missing_ml():
    quakes = parse_kandilli(page(row(ml="4.4", mw="4.8"), row(md="3.1")))
    assert [(q.magnitude, q.magnitude_type) for q in quakes] == [(4.8, "MW"), (3.1, "MD")]


def test_kandilli_skips_bad_rows_but_keeps_good_ones():
    assert len(parse_kandilli(page("2026.12.31 garbage", row(), row(ml="2.0")))) == 1


@pytest.mark.parametrize("html", ["<html>maintenance</html>", page("nothing here")])
def test_kandilli_rejects_pages_without_data(html):
    with pytest.raises(ValueError):
        parse_kandilli(html)


def test_kandilli_finds_quake_just_after_midnight_and_decodes_turkish_letters():
    html = page(row(ml="5.0").replace("DOGUCA", "DOĞUCA")).encode("windows-1254")
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html))
    )
    [quake] = fetch_kandilli(
        client,
        datetime(2026, 12, 30, 20, 50, tzinfo=UTC),  # 23:50 in Türkiye
        datetime(2026, 12, 30, 21, 5, tzinfo=UTC),  # 00:05 in Türkiye
    )
    assert quake.location == "DOĞUCA-AKHISAR (MANISA)"


def test_afad_is_queried_in_utc_without_a_magnitude_type_filter():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=[AFAD_EVENT])

    turkey = datetime.fromisoformat
    client = httpx.Client(transport=httpx.MockTransport(handler))
    [quake] = fetch_afad(
        client, turkey("2026-12-31T08:00:00+03:00"), turkey("2026-12-31T09:00:00+03:00")
    )
    assert dict(requests[0].url.params) == {
        "start": "2026-12-31T05:00:00",
        "end": "2026-12-31T06:00:00",
    }
    assert quake.occurred_at == datetime(2026, 12, 31, 5, 20, 15, tzinfo=UTC)
    assert quake.location == "Hürriyet, Akhisar (Manisa)"


def test_afad_skips_malformed_events_and_allows_missing_neighborhood():
    quakes = parse_afad([{"eventID": "1"}, None, AFAD_EVENT | {"neighborhood": None}])
    assert [q.location for q in quakes] == ["Akhisar (Manisa)"]


def test_afad_rejects_error_payload():
    with pytest.raises(ValueError):
        parse_afad({"error": "unavailable"})

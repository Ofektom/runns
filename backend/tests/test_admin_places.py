"""Admin Places (Part B): roads as lines, hide and unhide, the duplicate warning, re-import
rules, roles and the audit log; and that search, the pin label and the street line use them."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.catalog import osm, places
from app.catalog.maps import GeoPoint
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.orders.street import nearest_named_road
from tests.conftest import db_exec
from tests.factories import SignedIn, make_admin, sign_in

# A ~1.1 km road running east along latitude 5.03.
AKPABIO = [{"lat": 5.03, "lng": 7.92}, {"lat": 5.03, "lng": 7.925}, {"lat": 5.03, "lng": 7.93}]


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    await session.commit()


async def _admin(client: httpx.AsyncClient, session: AsyncSession, role: AdminRole) -> SignedIn:
    email = f"{role.value}@example.com"
    _, secret = await make_admin(session, email, role)
    return await sign_in(client, email, secret)


async def _add(client: httpx.AsyncClient, who: SignedIn, **body: Any) -> httpx.Response:
    payload = {"name": "Akpabio Street", "kind": "road", "points": AKPABIO, **body}
    return await client.post("/v1/admin/places", json=payload, headers=who.headers)


async def test_an_admin_road_is_found_along_its_whole_length(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    r = await _add(client, ops)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["geometry"]["type"] == "LineString"
    assert len(body["geometry"]["coordinates"]) == 3
    assert (round(body["lat"], 4), round(body["lng"], 4)) == (5.03, 7.925)  # the middle of the line
    assert body["source"] == "admin"
    assert body["admin_locked"] is True

    # Search from near the east end finds it right there, not at its middle.
    hits = await places.search(session, "akpabio", GeoPoint(5.0301, 7.9299))
    assert hits[0].name == "Akpabio Street"
    assert hits[0].distance_m is not None
    assert hits[0].distance_m < 20
    # The street line and the pin label match at both ends.
    for lng in (7.9201, 7.9299):
        assert await nearest_named_road(session, GeoPoint(5.0305, lng), 150) == "Akpabio Street"
        near = await places.reverse(session, GeoPoint(5.0305, lng), radius_m=150)
        assert near is not None
        assert near.name == "Akpabio Street"
    # The customer's search endpoint finds it too.
    r = await client.get("/v1/places/search", params={"q": "akpabio"})
    assert r.status_code == 200
    assert r.json()[0]["name"] == "Akpabio Street"

    audit = db_exec("SELECT action, after->'geometry'->>'type' FROM audit_log WHERE action LIKE 'place.%%'")
    assert audit == [("place.added", "LineString")]


async def test_the_shape_rules(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    one = await _add(client, ops, points=AKPABIO[:1])
    assert (one.status_code, one.json()["code"]) == (422, "bad_shape")
    too_many = [{"lat": 5.03, "lng": 7.92 + i * 0.0001} for i in range(51)]
    assert (await _add(client, ops, points=too_many)).json()["code"] == "bad_shape"
    vague = [{**AKPABIO[0], "accuracy_m": 45}, AKPABIO[1]]
    assert (await _add(client, ops, points=vague)).json()["code"] == "gps_inaccurate"
    two_pins = await _add(client, ops, name="St Luke's Church", kind="landmark", points=AKPABIO[:2])
    assert two_pins.json()["code"] == "bad_shape"
    church = await _add(client, ops, name="St Luke's Church", kind="landmark", points=AKPABIO[:1])
    assert church.json()["geometry"]["type"] == "Point"


async def test_the_duplicate_warning_and_hide_it_and_save_mine(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    first = (await _add(client, ops)).json()
    nearby = [{"lat": 5.0302, "lng": 7.921}, {"lat": 5.0302, "lng": 7.926}]
    check = await client.post(
        "/v1/admin/places/check-duplicate", json={"name": "Akpabio St", "points": nearby}, headers=ops.headers
    )
    assert [d["name"] for d in check.json()] == ["Akpabio Street"]
    assert check.json()[0]["distance_m"] < 50

    refused = await _add(client, ops, name="Akpabio St", points=nearby)
    assert refused.status_code == 409
    assert refused.json()["code"] == "possible_duplicate"
    assert refused.json()["matches"][0]["id"] == first["id"]

    saved = await _add(client, ops, name="Akpabio St", points=nearby, hide_place_id=first["id"])
    assert saved.status_code == 201
    assert db_exec("SELECT name, hidden FROM places ORDER BY created_at") == [
        ("Akpabio Street", True),
        ("Akpabio St", False),
    ]
    assert [h.name for h in await places.search(session, "akpabio", None)] == ["Akpabio St"]

    anyway = await _add(client, ops, name="Akpabio Street", points=nearby, confirm_duplicate=True)
    assert anyway.status_code == 201


async def test_osm_places_are_hidden_not_edited_and_a_reimport_keeps_that(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    doc = {
        "elements": [
            {
                "type": "way",
                "id": 10,
                "geometry": [{"lat": 5.02, "lon": 7.93}, {"lat": 5.021, "lon": 7.94}],
                "tags": {"highway": "primary", "name": "Oron Road"},
            },
            {"type": "node", "id": 11, "lat": 5.01, "lon": 7.9, "tags": {"amenity": "bar", "name": "Joe's Bar"}},
        ]
    }
    report = await places.import_osm_places(session, osm.parse_elements(doc))
    await session.commit()
    assert report.added == 2
    oron, bar = (r[0] for r in db_exec("SELECT id FROM places ORDER BY name DESC"))
    assert db_exec("SELECT ST_GeometryType(geom) FROM places WHERE id = %s", oron) == [("ST_LineString",)]

    edit = await client.patch(f"/v1/admin/places/{oron}", json={"name": "Oron Rd"}, headers=ops.headers)
    assert (edit.status_code, edit.json()["code"]) == (403, "osm_place")
    hidden = await client.post(f"/v1/admin/places/{bar}/hide", json={"reason": "Closed"}, headers=ops.headers)
    assert hidden.json()["hidden"] is True

    doc["elements"][0]["tags"]["name"] = "Oron Road (new)"
    again = await places.import_osm_places(session, osm.parse_elements(doc))
    await session.commit()
    assert (again.added, again.updated) == (0, 2)
    assert db_exec("SELECT name, hidden FROM places ORDER BY name") == [
        ("Joe's Bar", True),  # never un-hidden by an import
        ("Oron Road (new)", False),
    ]
    assert await places.search(session, "joe", None) == []

    unhidden = await client.post(f"/v1/admin/places/{bar}/unhide", headers=ops.headers)
    assert unhidden.json()["hidden"] is False
    actions = [a for (a,) in db_exec("SELECT action FROM audit_log WHERE action LIKE 'place.%%' ORDER BY created_at")]
    assert actions == ["place.hidden", "place.unhidden"]


async def test_an_admin_edit_survives_a_reimport(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    added = (await _add(client, ops)).json()
    moved = [{"lat": 5.031, "lng": 7.92}, {"lat": 5.031, "lng": 7.935}]
    r = await client.patch(f"/v1/admin/places/{added['id']}", json={"points": moved}, headers=ops.headers)
    assert r.json()["geometry"]["coordinates"][1] == [7.935, 5.031]
    to_area = await client.patch(f"/v1/admin/places/{added['id']}", json={"kind": "area"}, headers=ops.headers)
    assert to_area.json()["code"] == "shape_needed"
    before, after = db_exec(
        "SELECT before->'geometry'->'coordinates', after->'geometry'->'coordinates' "
        "FROM audit_log WHERE action = 'place.edited'"
    )[0]
    assert before != after

    # A locked OSM row is never touched by an import.
    db_exec("UPDATE places SET source = 'osm', osm_id = 'way/99', name = 'Mine' WHERE id = %s", added["id"])
    doc = {
        "elements": [
            {"type": "way", "id": 99, "center": {"lat": 5.0, "lon": 7.9}, "tags": {"highway": "x", "name": "Theirs"}}
        ]
    }
    report = await places.import_osm_places(session, osm.parse_elements(doc))
    assert (report.updated, report.unchanged) == (0, 1)
    assert db_exec("SELECT name FROM places") == [("Mine",)]


async def test_view_only_roles_can_list_but_not_change(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    added = (await _add(client, ops)).json()
    finance = await _admin(client, session, AdminRole.finance)
    listed = await client.get("/v1/admin/places", params={"show": "road"}, headers=finance.headers)
    assert listed.status_code == 200
    assert [p["name"] for p in listed.json()["items"]] == ["Akpabio Street"]
    assert listed.json()["counts"]["road"] == 1
    assert listed.json()["counts"]["admin"] == 1
    assert (await _add(client, finance)).status_code == 403
    hide = await client.post(f"/v1/admin/places/{added['id']}/hide", headers=finance.headers)
    assert hide.status_code == 403
    assert (await client.get("/v1/admin/places")).status_code == 401


def test_the_middle_of_a_line_is_halfway_along_it() -> None:
    line = [GeoPoint(5.0, 7.0), GeoPoint(5.0, 7.001), GeoPoint(5.0, 7.004)]
    middle = osm.line_middle(line)
    assert round(middle.lng, 4) == 7.002
    assert osm.line_length_m(line) == pytest.approx(443, abs=2)

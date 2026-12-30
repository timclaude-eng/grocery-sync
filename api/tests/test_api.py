from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest

from app.db import SessionLocal
from app.models import Product, Store
from app.seed import PRODUCTS, STORES, seed

RICE = "2000000000015"
BOK_CHOY = "2000000000060"


def movement(client, barcode=RICE, **changes):
    product_id = client.get(f"/products/{barcode}").json()["id"]
    return {
        "id": str(uuid4()),
        "store_id": 1,
        "product_id": product_id,
        "quantity": "24",
        "type": "received",
        "created_at": "2026-01-15T09:30:00-06:00",
    } | changes


def stock(client, store_id=1):
    lines = client.get(f"/stores/{store_id}/stock").json()
    return {line["name_en"]: Decimal(line["quantity"]) for line in lines}


def test_lookup_returns_both_names(client):
    body = client.get(f"/products/{RICE}").json()
    assert body["name_en"] == "Jasmine Rice 25 lb"
    assert body["name_zh"] == "茉莉香米 25磅"


def test_catalogue_lists_every_barcode(client):
    lines = client.get("/products").json()
    assert [line["barcode"] for line in lines] == [code for code, *_ in PRODUCTS]
    assert lines[0]["name_zh"] == "茉莉香米 25磅"


def test_unknown_barcode(client):
    assert client.get("/products/999").status_code == 404


def test_receiving_24_raises_stock_by_24(client):
    assert stock(client) == {}
    assert client.post("/stock-movements", json=movement(client)).status_code == 201
    assert stock(client) == {"Jasmine Rice 25 lb": 24}


def test_stock_is_the_sum_of_movements(client):
    for quantity, kind in [("24", "received"), ("-2", "sold"), ("-1", "damaged")]:
        body = movement(client, quantity=quantity, type=kind)
        assert client.post("/stock-movements", json=body).status_code == 201
    assert stock(client) == {"Jasmine Rice 25 lb": 21}


def test_same_movement_twice_counts_once(client):
    body = movement(client)
    first = client.post("/stock-movements", json=body)
    second = client.post("/stock-movements", json=body)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json() == second.json()
    assert stock(client) == {"Jasmine Rice 25 lb": 24}


def test_simultaneous_retries_count_once(client):
    body = movement(client)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(
            lambda _: client.post("/stock-movements", json=body).status_code, range(8)
        ))
    assert sorted(codes) == [200] * 7 + [201]
    assert stock(client) == {"Jasmine Rice 25 lb": 24}


def test_reusing_an_id_for_different_data_is_rejected(client):
    body = movement(client)
    client.post("/stock-movements", json=body)
    assert client.post("/stock-movements", json=body | {"quantity": "50"}).status_code == 409
    assert stock(client) == {"Jasmine Rice 25 lb": 24}


def test_stores_have_separate_stock(client):
    client.post("/stock-movements", json=movement(client))
    client.post("/stock-movements", json=movement(client, store_id=2, quantity="5"))
    assert stock(client, 1) == {"Jasmine Rice 25 lb": 24}
    assert stock(client, 2) == {"Jasmine Rice 25 lb": 5}


def test_weighed_products_are_exact(client):
    for quantity, kind in [("10.1", "received"), ("-0.35", "sold")]:
        client.post(
            "/stock-movements", json=movement(client, BOK_CHOY, quantity=quantity, type=kind)
        )
    assert stock(client) == {"Bok Choy": Decimal("9.75")}


@pytest.mark.parametrize("changes", [
    {"quantity": "0"},
    {"quantity": "-5"},
    {"quantity": "5", "type": "sold"},
    {"quantity": "1.5"},
    {"quantity": "1.2345"},
    {"type": "stolen"},
    {"created_at": "2026-01-15T09:30:00"},
])
def test_invalid_movements_are_rejected(client, changes):
    assert client.post("/stock-movements", json=movement(client, **changes)).status_code == 422
    assert stock(client) == {}


def test_unknown_store_and_product(client):
    assert client.post("/stock-movements", json=movement(client, store_id=99)).status_code == 404
    assert client.post("/stock-movements", json=movement(client, product_id=99)).status_code == 404
    assert client.get("/stores/99/stock").status_code == 404


def test_seeding_twice_adds_nothing(client):
    with SessionLocal() as session:
        seed(session)
        assert session.query(Store).count() == len(STORES)
        assert session.query(Product).count() == len(PRODUCTS)

from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.db import SessionLocal
from app.demo import add_demo_sales
from app.models import Product
from app.reports import REPORT_TIMEZONE
from app.seed import PRODUCTS, STORES

ZONE = ZoneInfo(REPORT_TIMEZONE)
RICE_ID = 1


def at(days_ago, hour=12, minute=0):
    day = datetime.now(ZONE).date() - timedelta(days=days_ago)
    return datetime.combine(day, time(hour, minute), ZONE).isoformat()


def record(client, quantity, kind, when, store_id=1, product_id=RICE_ID):
    response = client.post("/stock-movements", json={
        "id": str(uuid4()), "store_id": store_id, "product_id": product_id,
        "quantity": quantity, "type": kind, "created_at": when,
    })
    assert response.status_code == 201


def rice_line(client, store_id=1):
    return next(line for line in client.get("/reports/stock").json()
                if (line["store_id"], line["product_id"]) == (store_id, RICE_ID))


def test_stores_show_when_they_were_last_heard_from(client):
    record(client, "5", "received", at(3), store_id=2)
    stores = {store["name"]: store["last_recorded_at"] for store in client.get("/stores").json()}
    assert list(stores) == STORES
    assert stores["Downtown"] is None and stores["Westside"] is not None


def test_stock_report_lists_carried_products_without_movements(client):
    assert len(client.get("/reports/stock").json()) == len(STORES) * len(PRODUCTS)
    line = rice_line(client)
    assert (Decimal(line["quantity"]), Decimal(line["reorder_level"])) == (0, 20)


def test_stock_report_includes_products_without_a_reorder_level(client):
    with SessionLocal() as session:
        product = Product(name_en="Rice Paper", name_zh="米纸", unit_type="each")
        session.add(product)
        session.commit()
    record(client, "7", "received", at(1), product_id=product.id)
    lines = [x for x in client.get("/reports/stock").json() if x["product_id"] == product.id]
    assert [(x["store_id"], Decimal(x["quantity"]), x["reorder_level"]) for x in lines] == [
        (1, 7, None)
    ]


def test_recent_sales_cover_the_last_7_full_days(client):
    record(client, "100", "received", at(20))
    record(client, "-1", "sold", at(8, 23, 59))
    record(client, "-10", "sold", at(7, 0, 0))
    record(client, "-20", "sold", at(1, 23, 59))
    record(client, "-2", "sold", at(0, 0, 0))
    record(client, "-5", "damaged", at(2))
    line = rice_line(client)
    assert Decimal(line["sold_last_7_days"]) == 30
    assert Decimal(line["quantity"]) == 62


def test_daily_sales_use_central_time_and_fill_empty_days(client):
    # 23:30 Central is already the next day in UTC.
    record(client, "-3", "sold", at(2, 23, 30))
    record(client, "-4", "sold", at(2, 9), store_id=2)
    rows = client.get(f"/reports/daily-sales?product_id={RICE_ID}&days=3").json()
    today = datetime.now(ZONE).date()
    days = [str(today - timedelta(days=n)) for n in (3, 2, 1)]
    assert len(rows) == 3 * len(STORES)
    sold = {(r["day"], r["store_id"]): Decimal(r["quantity"]) for r in rows}
    assert sold == {(d, s): 0 for d in days for s in (1, 2, 3)} | {
        (days[1], 1): 3, (days[1], 2): 4,
    }


@pytest.mark.parametrize("query, code", [
    ("product_id=999", 404), ("product_id=1&days=0", 422), ("product_id=1&days=91", 422),
])
def test_bad_sales_requests(client, query, code):
    assert client.get(f"/reports/daily-sales?{query}").status_code == code


def test_demo_sales_are_believable_and_only_added_once(client):
    with SessionLocal() as session:
        assert add_demo_sales(session) > 700
        assert add_demo_sales(session) == 0
    assert all(Decimal(line["quantity"]) >= 0 for line in client.get("/reports/stock").json())
    rows = client.get(f"/reports/daily-sales?product_id={RICE_ID}&days=30").json()
    assert all(Decimal(row["quantity"]) > 0 for row in rows)


def test_dashboard_page_is_served(client):
    assert "Headquarters" in client.get("/").text
    for name in ("dashboard.js", "style.css"):
        assert client.get(f"/dashboard/{name}").status_code == 200

"""Simulated sales and deliveries, so the dashboard has something to show.

Covers the last 30 full days. Running it again on a later day adds only the days
that are missing.
"""

from datetime import datetime, time
from decimal import Decimal
from random import Random
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Product, ReorderLevel, StockMovement, Store
from .reports import REPORT_TIMEZONE, full_days

STORE_SIZE = [1.4, 1.0, 0.65]  # Busier and quieter stores.


def add_demo_sales(session: Session) -> int:
    """Return the number of movements added."""
    zone = ZoneInfo(REPORT_TIMEZONE)
    days, _ = full_days(30)
    existing = set(session.scalars(select(StockMovement.id)))
    on_hand = {
        (store, product): quantity
        for store, product, quantity in session.execute(
            select(StockMovement.store_id, StockMovement.product_id,
                   func.sum(StockMovement.quantity))
            .group_by(StockMovement.store_id, StockMovement.product_id)
        )
    }
    carried = session.execute(
        select(Store.id, Product.id, Product.unit_type, ReorderLevel.quantity)
        .join(ReorderLevel, ReorderLevel.store_id == Store.id)
        .join(Product, Product.id == ReorderLevel.product_id)
        .order_by(Store.id, Product.id)
    ).all()

    added = 0
    for store, product, unit, level in carried:
        stock = on_hand.get((store, product), Decimal(0))
        for day in days:
            # The same day always gives the same ids and the same random numbers.
            key = f"grocery-sync-demo/{day}/{store}/{product}"
            random = Random(key)
            ids = {kind: uuid5(NAMESPACE_URL, f"{key}/{kind}") for kind in ("received", "sold")}
            if existing.intersection(ids.values()):
                continue

            def add(kind: str, quantity: Decimal, hour: int) -> None:
                session.add(StockMovement(
                    id=ids[kind], store_id=store, product_id=product, quantity=quantity,
                    type=kind, created_at=datetime.combine(day, time(hour), zone),
                ))

            # Deliveries do not always come the day stock runs low.
            if stock <= 0 or (stock <= level and random.random() < 0.35):
                delivery = level * 4 - min(stock, 0)
                add("received", delivery, 8)
                stock += delivery
                added += 1

            weekend = 1.5 if day.weekday() >= 5 else 1.0
            size = STORE_SIZE[(store - 1) % len(STORE_SIZE)]
            wanted = float(level) / 4 * size * weekend * random.uniform(0.6, 1.4)
            step = Decimal(1) if unit == "each" else Decimal("0.1")
            sold = min(stock, max(step, Decimal(wanted).quantize(step)))
            if sold > 0:
                add("sold", -sold, 18)
                stock -= sold
                added += 1
    session.commit()
    return added

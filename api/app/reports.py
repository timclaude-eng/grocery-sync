"""Read-only figures for the headquarters dashboard."""

from datetime import date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ARRAY, DateTime, and_, bindparam, case, func, or_, select, true
from sqlalchemy.orm import Session

from .db import get_session
from .models import Product, ReorderLevel, StockMovement, Store
from .schemas import DailySales, StockReportLine, StoreOut

# One company-wide definition of "a day", whatever each store's own time zone.
REPORT_TIMEZONE = "America/Chicago"

router = APIRouter(tags=["reports"])
SessionDep = Annotated[Session, Depends(get_session)]


def full_days(count: int) -> tuple[list[date], list[datetime]]:
    """The last `count` complete days, and the midnights that separate them.

    There is one more midnight than there are days: the last one ends the last day.

    Today is left out: a half-finished day looks like a drop in sales.
    """
    zone = ZoneInfo(REPORT_TIMEZONE)
    today = datetime.now(zone).date()
    days = [today - timedelta(days=n) for n in range(count, 0, -1)]
    return days, [datetime.combine(day, time.min, zone) for day in [*days, today]]


@router.get("/stores", response_model=list[StoreOut])
def get_stores(session: SessionDep) -> list[StoreOut]:
    rows = session.execute(
        select(Store.id, Store.name, func.max(StockMovement.recorded_at).label("last_recorded_at"))
        .outerjoin(StockMovement, StockMovement.store_id == Store.id)
        .group_by(Store.id)
        .order_by(Store.id)
    )
    return [StoreOut(**row._mapping) for row in rows]


@router.get("/reports/stock", response_model=list[StockReportLine])
def get_stock_report(session: SessionDep) -> list[StockReportLine]:
    """Every product a store carries: one with a reorder level or any movement."""
    _, midnights = full_days(7)
    sold_recently = and_(
        StockMovement.type == "sold",
        StockMovement.created_at >= midnights[0],
        StockMovement.created_at < midnights[-1],
    )
    totals = (
        select(
            StockMovement.store_id,
            StockMovement.product_id,
            func.sum(StockMovement.quantity).label("quantity"),
            func.sum(case((sold_recently, -StockMovement.quantity), else_=0)).label("sold"),
        )
        .group_by(StockMovement.store_id, StockMovement.product_id)
        .subquery()
    )
    rows = session.execute(
        select(
            Store.id.label("store_id"),
            Product.id.label("product_id"),
            Product.name_en,
            Product.name_zh,
            Product.unit_type,
            func.coalesce(totals.c.quantity, 0).label("quantity"),
            ReorderLevel.quantity.label("reorder_level"),
            func.coalesce(totals.c.sold, 0).label("sold_last_7_days"),
        )
        .select_from(Store)
        .join(Product, true())
        .outerjoin(
            ReorderLevel,
            and_(ReorderLevel.store_id == Store.id, ReorderLevel.product_id == Product.id),
        )
        .outerjoin(
            totals, and_(totals.c.store_id == Store.id, totals.c.product_id == Product.id)
        )
        .where(or_(ReorderLevel.quantity.is_not(None), totals.c.quantity.is_not(None)))
        .order_by(Product.name_en, Product.id, Store.id)
    )
    return [StockReportLine(**row._mapping) for row in rows]


@router.get("/reports/daily-sales", response_model=list[DailySales])
def get_daily_sales(
    product_id: int, session: SessionDep, days: Annotated[int, Query(ge=1, le=90)] = 14
) -> list[DailySales]:
    """Quantity sold per store per day. Days without sales are returned as zero."""
    if session.get(Product, product_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    wanted, midnights = full_days(days)
    # Which gap between midnights a sale falls in, counting from 1. Python works out
    # the midnights because not every PostgreSQL install knows time zone names.
    day = func.width_bucket(
        StockMovement.created_at,
        bindparam("midnights", midnights, type_=ARRAY(DateTime(timezone=True))),
    ).label("day")
    rows = session.execute(
        select(day, StockMovement.store_id, -func.sum(StockMovement.quantity))
        .where(
            StockMovement.product_id == product_id,
            StockMovement.type == "sold",
            StockMovement.created_at >= midnights[0],
            StockMovement.created_at < midnights[-1],
        )
        .group_by(day, StockMovement.store_id)
    )
    sold = {(wanted[row[0] - 1], row[1]): row[2] for row in rows}
    store_ids = session.scalars(select(Store.id).order_by(Store.id)).all()
    return [
        DailySales(day=d, store_id=s, quantity=sold.get((d, s), 0))
        for d in wanted for s in store_ids
    ]

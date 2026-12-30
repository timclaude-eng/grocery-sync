"""The API used by stores, plus the headquarters dashboard.

Reports for the dashboard are in reports.py.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .db import Base, engine, get_session
from .models import Barcode, Product, StockMovement, Store
from .reports import router as reports_router
from .schemas import CatalogueLine, MovementIn, MovementOut, ProductOut, StockLine


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Creates missing tables only; it does not change existing ones.
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="Grocery Sync API", lifespan=lifespan)
app.include_router(reports_router)
app.mount(
    "/dashboard",
    StaticFiles(directory=Path(__file__).parent / "dashboard", html=True),
    name="dashboard",
)
SessionDep = Annotated[Session, Depends(get_session)]


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse("/dashboard/")


@app.get("/products", response_model=list[CatalogueLine])
def get_catalogue(session: SessionDep) -> list[CatalogueLine]:
    """Every barcode, so that a store can look up products while offline."""
    rows = session.execute(
        select(
            Barcode.barcode,
            Product.id.label("product_id"),
            Product.name_en,
            Product.name_zh,
            Product.unit_type,
        )
        .join(Product, Product.id == Barcode.product_id)
        .order_by(Barcode.barcode)
    )
    return [CatalogueLine(**row._mapping) for row in rows]


@app.get("/products/{barcode}", response_model=ProductOut)
def get_product(barcode: str, session: SessionDep) -> Product:
    product = session.scalar(
        select(Product).join(Barcode, Barcode.product_id == Product.id)
        .where(Barcode.barcode == barcode)
    )
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Barcode not found")
    return product


@app.post(
    "/stock-movements",
    response_model=MovementOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": MovementOut, "description": "Already recorded; nothing changed"},
        404: {"description": "Unknown store or product"},
        409: {"description": "This id was already used for a different movement"},
    },
)
def record_movement(body: MovementIn, response: Response, session: SessionDep) -> StockMovement:
    if session.get(Store, body.store_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Store not found")
    product = session.get(Product, body.product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    if product.unit_type == "each" and body.quantity % 1 != 0:
        raise HTTPException(
            422, "This product is counted in whole units"
        )

    # PostgreSQL decides whether the id is new. Checking first in Python would
    # let two simultaneous retries both see "not there yet".
    inserted_id = session.scalar(
        insert(StockMovement)
        .values(**body.model_dump())
        .on_conflict_do_nothing(index_elements=[StockMovement.id])
        .returning(StockMovement.id)
    )
    session.commit()
    movement = session.get_one(StockMovement, body.id)

    if inserted_id is None:
        if any(getattr(movement, name) != value for name, value in body.model_dump().items()):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This id was already used for a different movement"
            )
        response.status_code = status.HTTP_200_OK
    return movement


@app.get("/stores/{store_id}/stock", response_model=list[StockLine])
def get_stock(store_id: int, session: SessionDep) -> list[StockLine]:
    """Products with at least one movement at this store.

    A quantity can be negative, for example when a sale syncs before its delivery.
    """
    if session.get(Store, store_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Store not found")
    rows = session.execute(
        select(
            Product.id.label("product_id"),
            Product.name_en,
            Product.name_zh,
            Product.unit_type,
            func.sum(StockMovement.quantity).label("quantity"),
        )
        .join(StockMovement, StockMovement.product_id == Product.id)
        .where(StockMovement.store_id == store_id)
        .group_by(Product.id)
        .order_by(Product.name_en)
    )
    return [StockLine(**row._mapping) for row in rows]

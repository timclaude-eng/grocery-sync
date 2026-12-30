"""Shapes of the JSON the API accepts and returns."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name_en: str
    name_zh: str
    unit_type: str


class CatalogueLine(BaseModel):
    """One barcode and its product. A product with two barcodes appears twice."""

    barcode: str
    product_id: int
    name_en: str
    name_zh: str
    unit_type: str


class MovementIn(BaseModel):
    id: UUID
    store_id: int
    product_id: int
    quantity: Decimal = Field(max_digits=12, decimal_places=3)
    type: Literal["received", "sold", "damaged", "adjustment"]
    created_at: AwareDatetime

    @model_validator(mode="after")
    def check_sign(self) -> "MovementIn":
        if self.quantity == 0:
            raise ValueError("quantity cannot be zero")
        if self.type == "received" and self.quantity < 0:
            raise ValueError("received quantity must be positive")
        if self.type in ("sold", "damaged") and self.quantity > 0:
            raise ValueError(f"{self.type} quantity must be negative")
        return self


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: int
    product_id: int
    quantity: Decimal
    type: str
    created_at: datetime
    recorded_at: datetime


class StockLine(BaseModel):
    product_id: int
    name_en: str
    name_zh: str
    unit_type: str
    quantity: Decimal


class StoreOut(BaseModel):
    id: int
    name: str
    # When this server last received a movement from the store.
    last_recorded_at: datetime | None


class StockReportLine(BaseModel):
    store_id: int
    product_id: int
    name_en: str
    name_zh: str
    unit_type: str
    quantity: Decimal
    reorder_level: Decimal | None
    sold_last_7_days: Decimal


class DailySales(BaseModel):
    day: date
    store_id: int
    quantity: Decimal

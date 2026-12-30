"""Database tables.

There is no "current stock" column. Stock is the sum of stock_movements, so
two stores working offline never overwrite each other's totals.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("unit_type IN ('each', 'lb')", name="ck_product_unit"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name_en: Mapped[str] = mapped_column(String(200))
    name_zh: Mapped[str] = mapped_column(String(200))
    unit_type: Mapped[str] = mapped_column(String(10))


class Barcode(Base):
    """Separate from products because one product can have several barcodes."""

    __tablename__ = "barcodes"

    # Text, not a number: barcodes can start with zero.
    barcode: Mapped[str] = mapped_column(String(32), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)


class User(Base):
    """Staff records. Login is not implemented yet."""

    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('clerk', 'manager', 'hq')", name="ck_user_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    # Headquarters staff do not belong to one store.
    store_id: Mapped[int | None] = mapped_column(ForeignKey("stores.id"))
    role: Mapped[str] = mapped_column(String(20))


class ReorderLevel(Base):
    """At or below this quantity, headquarters should reorder for the store."""

    __tablename__ = "reorder_levels"
    __table_args__ = (CheckConstraint("quantity >= 0", name="ck_reorder_level"),)

    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))


class StockMovement(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint(
            "(type = 'received' AND quantity > 0)"
            " OR (type IN ('sold', 'damaged') AND quantity < 0)"
            " OR (type = 'adjustment' AND quantity <> 0)",
            name="ck_movement_type_and_sign",
        ),
        Index("ix_movement_store_product", "store_id", "product_id"),
    )

    # Chosen by the sender, so a retry carries the same id.
    id: Mapped[UUID] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    # Exact decimal, because some products are sold by weight.
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    type: Mapped[str] = mapped_column(String(20))
    # When it happened in the store, and when this server heard about it.
    # These differ when a store has been offline.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

"""Talks to the central API. Contains no user interface code."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx


class Rejected(Exception):
    """The server understood the request and refused it. Sending it again will not help."""


class NoAnswer(Exception):
    """No usable answer, so the request may or may not have been saved. Try again later."""


@dataclass(frozen=True)
class Product:
    id: int
    name_en: str
    name_zh: str
    unit_type: str


@dataclass(frozen=True)
class CatalogueLine:
    barcode: str
    product: Product


@dataclass(frozen=True)
class StockLine:
    product_id: int
    name_en: str
    name_zh: str
    unit_type: str
    quantity: Decimal


@dataclass(frozen=True)
class Movement:
    """Created once, then sent as many times as needed with the same id."""

    id: UUID
    store_id: int
    product_id: int
    quantity: Decimal
    type: str
    created_at: datetime

    @classmethod
    def received(cls, store_id: int, product_id: int, quantity: Decimal) -> "Movement":
        return cls(uuid4(), store_id, product_id, quantity, "received", datetime.now(timezone.utc))


class ApiClient:
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=5, transport=transport)

    def get_store_ids(self) -> set[int]:
        return {store["id"] for store in self._request("GET", "/stores")}

    def find_product(self, barcode: str) -> Product:
        data = self._request("GET", f"/products/{quote(barcode, safe='')}")
        return Product(data["id"], data["name_en"], data["name_zh"], data["unit_type"])

    def get_catalogue(self) -> list[CatalogueLine]:
        return [
            CatalogueLine(
                x["barcode"], Product(x["product_id"], x["name_en"], x["name_zh"], x["unit_type"])
            )
            for x in self._request("GET", "/products")
        ]

    def send_movement(self, movement: Movement) -> None:
        self._request("POST", "/stock-movements", json={
            "id": str(movement.id),
            "store_id": movement.store_id,
            "product_id": movement.product_id,
            "quantity": str(movement.quantity),
            "type": movement.type,
            "created_at": movement.created_at.isoformat(),
        })

    def get_stock(self, store_id: int) -> list[StockLine]:
        return [
            StockLine(
                x["product_id"], x["name_en"], x["name_zh"], x["unit_type"], Decimal(x["quantity"])
            )
            for x in self._request("GET", f"/stores/{store_id}/stock")
        ]

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, **kwargs):
        try:
            response = self._http.request(method, path, **kwargs)
            if response.is_success:
                return response.json()
            # Only these mean "this entry is wrong". Others, such as 429 (too many
            # requests), say nothing about the entry itself.
            refused = response.status_code in (404, 409, 422)
            detail = response.json().get("detail") if refused else None
        except (httpx.TransportError, ValueError) as error:
            raise NoAnswer("Cannot reach the server") from error
        if refused:
            # Validation errors arrive as a list, which is not useful to staff.
            raise Rejected(detail if isinstance(detail, str) else "The server rejected this entry")
        raise NoAnswer("The server had a problem")

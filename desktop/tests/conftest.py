import os

# Run without opening windows on the desktop.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal

import pytest
from PySide6.QtWidgets import QApplication

from store_app.api_client import CatalogueLine, NoAnswer, Product, Rejected, StockLine
from store_app.local_store import LocalStore

RICE = Product(1, "Jasmine Rice 25 lb", "茉莉香米 25磅", "each")
BOK_CHOY = Product(2, "Bok Choy", "小白菜", "lb")


class FakeServer:
    """Behaves like the real API: a movement id is only stored once."""

    def __init__(self):
        self.products = {"111": RICE, "222": BOK_CHOY}
        self.saved = {}
        self.sent_ids = []
        self.online = True
        self.lose_replies = 0  # save the movement, but the reply never arrives
        self.refuse = set()  # product ids

    def _check(self):
        if not self.online:
            raise NoAnswer("Cannot reach the server")

    def find_product(self, barcode):
        self._check()
        if barcode not in self.products:
            raise Rejected("Barcode not found")
        return self.products[barcode]

    def get_store_ids(self):
        self._check()
        return {1, 2, 3}

    def get_catalogue(self):
        self._check()
        return [CatalogueLine(code, product) for code, product in self.products.items()]

    def send_movement(self, movement):
        self._check()
        self.sent_ids.append(movement.id)
        if movement.product_id in self.refuse:
            raise Rejected("Product not found")
        self.saved.setdefault(movement.id, movement)
        if self.lose_replies:
            self.lose_replies -= 1
            raise NoAnswer("Cannot reach the server")

    def get_stock(self, store_id):
        self._check()
        totals = {}
        for m in self.saved.values():
            totals[m.product_id] = totals.get(m.product_id, Decimal(0)) + m.quantity
        return [
            StockLine(p.id, p.name_en, p.name_zh, p.unit_type, totals[p.id])
            for p in self.products.values() if p.id in totals
        ]


@pytest.fixture(scope="session")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def server():
    return FakeServer()


@pytest.fixture
def store(tmp_path):
    local = LocalStore(tmp_path / "store.db")
    yield local
    local.close()

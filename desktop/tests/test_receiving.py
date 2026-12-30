import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from store_app.api_client import Product
from store_app.receiving import ReceivingWindow

from .conftest import RICE


def wait_for(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        QTest.qWait(5)


def open_window(server, store):
    w = ReceivingWindow(server, store, store_id=1, sync_every_ms=50)
    w.show()
    return w


def close_window(w):
    w.close()
    w.wait_for_workers()


@pytest.fixture
def window(qt_app, server, store):
    w = open_window(server, store)
    wait_for(lambda: w.status.text() == "Online. Everything is sent.")
    yield w
    close_window(w)


def go_offline(window, server):
    server.online = False
    wait_for(lambda: window.status.text().startswith("Offline"))


def scan(window, code="111"):
    window.barcode.clear()
    QTest.keyClicks(window.barcode, code)
    QTest.keyClick(window.barcode, Qt.Key.Key_Return)
    wait_for(lambda: window.message.text() != "Looking up...")


def enter_quantity(window, text):
    window.quantity.clear()
    QTest.keyClicks(window.quantity, text)
    QTest.keyClick(window.quantity, Qt.Key.Key_Return)


def test_scan_then_receive(window, server):
    scan(window)
    assert "茉莉香米" in window.product_label.text()
    enter_quantity(window, "24")
    assert window.message.text() == "Received 24 x Jasmine Rice 25 lb"
    assert window.stock_table.item(0, 2).text() == "24"
    # Ready for the next scan.
    assert window.barcode.text() == "" and not window.receive_button.isEnabled()
    wait_for(lambda: len(server.saved) == 1)
    wait_for(lambda: window.status.text() == "Online. Everything is sent.")
    assert window.stock_table.item(0, 2).text() == "24"


def test_receiving_offline_then_reconnecting(window, server):
    go_offline(window, server)
    for quantity in ("24", "6"):
        scan(window)
        enter_quantity(window, quantity)
        assert window.message.text().startswith("Received")
    assert "2 deliveries saved here, waiting to send" in window.status.text()
    assert window.stock_table.item(0, 2).text() == "30"
    assert server.saved == {}

    server.online = True
    wait_for(lambda: window.status.text() == "Online. Everything is sent.")
    assert len(server.saved) == 2
    assert window.stock_table.item(0, 2).text() == "30"


def test_closing_offline_loses_nothing(qt_app, server, store):
    first = open_window(server, store)
    wait_for(lambda: first.status.text() == "Online. Everything is sent.")
    go_offline(first, server)
    scan(first)
    enter_quantity(first, "24")
    close_window(first)

    server.online = True
    second = open_window(server, store)
    wait_for(lambda: second.status.text() == "Online. Everything is sent.")
    assert [m.quantity for m in server.saved.values()] == [24]
    close_window(second)


def test_unknown_barcode(window):
    scan(window, "999")
    assert window.message.text() == "Barcode not found"
    assert window.barcode.isEnabled() and not window.receive_button.isEnabled()


def test_unknown_barcode_offline(window, server):
    go_offline(window, server)
    scan(window, "999")
    assert "not saved on this computer" in window.message.text()


def test_new_product_is_fetched_then_remembered(window, server, store):
    server.products["333"] = Product(3, "Rice Paper", "米纸", "each")
    scan(window, "333")
    assert "Rice Paper" in window.product_label.text()
    assert store.find_product("333").name_en == "Rice Paper"


def test_editing_the_barcode_drops_the_product(window):
    scan(window)
    QTest.keyClicks(window.barcode, "2")
    assert not window.receive_button.isEnabled()


def test_barcode_scanned_into_quantity_is_not_saved(window, server, store):
    scan(window)
    enter_quantity(window, "2000000000022")
    assert "Did you scan a barcode" in window.message.text()
    assert store.stock() == [] and server.saved == {}


def test_refused_delivery_is_shown(window, server):
    server.refuse = {RICE.id}
    scan(window)
    enter_quantity(window, "24")
    wait_for(lambda: "1 delivery refused by the server" in window.status.text())
    assert window.review_button.isVisible()
    assert window.stock_table.rowCount() == 0

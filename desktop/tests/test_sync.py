from decimal import Decimal

from store_app.api_client import Movement
from store_app.local_store import LocalStore
from store_app.sync import Syncer

from .conftest import BOK_CHOY, RICE


def receive(store, product, quantity):
    movement = Movement.received(1, product.id, Decimal(quantity))
    store.add_movement(movement)
    return movement


def stock(store):
    return {line.name_en: line.quantity for line in store.stock()}


def test_offline_deliveries_are_counted_then_sent_in_order(server, store):
    syncer = Syncer(server, store, 1)
    assert syncer.run().online
    server.online = False
    first = receive(store, RICE, "24")
    second = receive(store, BOK_CHOY, "10.1")

    assert not syncer.run().online
    assert store.pending_count() == 2
    assert stock(store) == {"Jasmine Rice 25 lb": 24, "Bok Choy": Decimal("10.1")}

    server.online = True
    assert syncer.run().online
    assert server.sent_ids == [first.id, second.id]
    assert store.pending_count() == 0
    assert stock(store) == {"Jasmine Rice 25 lb": 24, "Bok Choy": Decimal("10.1")}


def test_lost_reply_counts_once_everywhere(server, store):
    syncer = Syncer(server, store, 1)
    syncer.run()
    movement = receive(store, RICE, "24")
    server.lose_replies = 1

    assert not syncer.run().online
    assert store.pending_count() == 1
    assert stock(store) == {"Jasmine Rice 25 lb": 24}

    assert syncer.run().online
    assert server.sent_ids == [movement.id, movement.id]
    assert stock(store) == {"Jasmine Rice 25 lb": 24}
    assert {x.name_en: x.quantity for x in server.get_stock(1)} == {"Jasmine Rice 25 lb": 24}


def test_connection_lost_between_sending_and_refreshing_stock(server, store):
    syncer = Syncer(server, store, 1)
    syncer.run()
    receive(store, RICE, "24")
    real = server.get_stock
    server.get_stock = lambda _: server._check()
    send = server.send_movement

    def send_then_disconnect(movement):
        send(movement)
        server.online = False

    server.send_movement = send_then_disconnect
    assert not syncer.run().online
    assert store.pending_count() == 0
    assert stock(store) == {"Jasmine Rice 25 lb": 24}

    server.online, server.get_stock = True, real
    syncer.run()
    assert stock(store) == {"Jasmine Rice 25 lb": 24}


def test_delivery_recorded_while_stock_downloads_is_kept(server, store):
    syncer = Syncer(server, store, 1)
    syncer.run()
    real = server.get_stock

    def receive_meanwhile(store_id):
        lines = real(store_id)
        receive(store, RICE, "5")
        return lines

    server.get_stock = receive_meanwhile
    syncer.run()
    assert store.pending_count() == 1
    assert stock(store) == {"Jasmine Rice 25 lb": 5}


def test_refused_entry_is_set_aside_and_can_be_sent_again(server, store):
    syncer = Syncer(server, store, 1)
    syncer.run()
    server.refuse = {RICE.id}
    receive(store, RICE, "24")
    receive(store, BOK_CHOY, "2")

    assert syncer.run().online
    assert stock(store) == {"Bok Choy": 2}
    assert [entry.error for entry in store.rejected()] == ["Product not found"]

    server.refuse = set()
    store.retry_rejected()
    syncer.run()
    assert store.rejected() == []
    assert stock(store) == {"Jasmine Rice 25 lb": 24, "Bok Choy": 2}


def test_everything_survives_a_restart(server, tmp_path):
    path = tmp_path / "restart.db"
    before = LocalStore(path)
    Syncer(server, before, 1).run()
    movement = receive(before, BOK_CHOY, "10.125")
    before.close()

    after = LocalStore(path)
    assert after.find_product("111") == RICE
    assert after.next_pending() == movement
    assert stock(after) == {"Bok Choy": Decimal("10.125")}
    after.close()


def test_other_stations_deliveries_appear(server, store):
    syncer = Syncer(server, store, 1)
    syncer.run()
    elsewhere = Movement.received(1, RICE.id, Decimal(3))
    server.saved[elsewhere.id] = elsewhere
    syncer.run()
    assert stock(store) == {"Jasmine Rice 25 lb": 3}

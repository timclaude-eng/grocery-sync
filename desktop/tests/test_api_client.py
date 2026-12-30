import json
from decimal import Decimal

import httpx
import pytest

from store_app.api_client import ApiClient, Movement, NoAnswer, Rejected


def client(handler):
    return ApiClient("http://test", transport=httpx.MockTransport(handler))


def timeout(request):
    raise httpx.ReadTimeout("too slow", request=request)


def test_rejection_carries_the_server_message():
    api = client(lambda _: httpx.Response(404, json={"detail": "Barcode not found"}))
    with pytest.raises(Rejected, match="Barcode not found"):
        api.find_product("1")


@pytest.mark.parametrize("handler", [
    timeout,
    lambda _: httpx.Response(500, text="oops"),
    lambda _: httpx.Response(429, json={"detail": "Too many requests"}),
    lambda _: httpx.Response(200, text="<html>not the API</html>"),
])
def test_unclear_outcomes_are_no_answer(handler):
    with pytest.raises(NoAnswer):
        client(handler).find_product("1")


def test_movement_is_sent_exactly():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(201, json={})

    movement = Movement.received(1, 7, Decimal("10.1"))
    api = client(handler)
    api.send_movement(movement)
    api.send_movement(movement)
    assert sent[0] == sent[1]
    assert sent[0]["quantity"] == "10.1"
    assert sent[0]["created_at"].endswith("+00:00")

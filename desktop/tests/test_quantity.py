from decimal import Decimal

import pytest

from store_app.quantity import format_quantity, parse_quantity


@pytest.mark.parametrize("text, unit, expected", [
    ("24", "each", "24"), (" 24 ", "each", "24"), ("10.125", "lb", "10.125"),
])
def test_valid(text, unit, expected):
    assert parse_quantity(text, unit) == Decimal(expected)


@pytest.mark.parametrize("text, unit", [
    ("", "each"), ("abc", "each"), ("-5", "each"), ("0", "each"), ("1.5", "each"),
    ("1.2345", "lb"), ("1e3", "lb"), ("NaN", "lb"), ("2000000000022", "each"),
])
def test_invalid(text, unit):
    with pytest.raises(ValueError):
        parse_quantity(text, unit)


@pytest.mark.parametrize("value, shown", [("24.000", "24"), ("20", "20"), ("9.750", "9.75")])
def test_format(value, shown):
    assert format_quantity(Decimal(value)) == shown

"""Reading and showing quantities. Decimal keeps weights exact."""

import re
from decimal import Decimal

MAX_QUANTITY = 9999


def parse_quantity(text: str, unit_type: str) -> Decimal:
    """Return a valid quantity, or raise ValueError with a message for staff."""
    text = text.strip()
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", text):
        raise ValueError("Enter a quantity, such as 24")
    quantity = Decimal(text)
    if quantity > MAX_QUANTITY:
        # A scanner types like a keyboard, so scanning with the cursor in this
        # box enters a barcode as the quantity.
        raise ValueError(f"Quantity is over {MAX_QUANTITY}. Did you scan a barcode here?")
    if quantity == 0:
        raise ValueError("Quantity must be more than zero")
    if unit_type == "each" and quantity % 1 != 0:
        raise ValueError("This product is counted in whole units")
    if quantity != round(quantity, 3):
        raise ValueError("Use at most 3 decimal places")
    return quantity


def format_quantity(quantity: Decimal) -> str:
    """24.000 becomes 24, and 9.750 becomes 9.75."""
    return f"{quantity.normalize():f}"

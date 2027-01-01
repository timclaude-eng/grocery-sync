"""A stand-in for a real POS: writes one day of made-up sales as a CSV file.

    python -m pos_import.mock_pos --store 1

The same store and date always give the same file. Each file also has one return
and one unknown barcode, to show how those are handled.
"""

import argparse
import csv
from datetime import date, datetime, time, timedelta
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo

from .__main__ import DEFAULT_TIMEZONE, default_folder

# barcode, description, sold by weight
ITEMS = [
    ("2000000000015", "Jasmine Rice 25 lb 茉莉香米", False),
    ("2000000000022", "Light Soy Sauce 500 ml 生抽", False),
    ("2000000000039", "Frozen Pork Dumplings 2 lb 冷冻猪肉水饺", False),
    ("2000000000046", "Firm Tofu 14 oz 老豆腐", False),
    ("2000000000053", "Instant Noodles 5-pack 方便面", False),
    ("2000000000060", "Bok Choy 小白菜", True),
    ("2000000000077", "Napa Cabbage 大白菜", True),
    ("2000000000084", "Fresh Ginger 生姜", True),
]
HEADER = [
    "register", "receipt_no", "line_no", "sold_at", "barcode", "description", "quantity",
]


def make_sales(store_id: int, day: date, receipts: int = 25) -> list[list[str]]:
    random = Random(f"mock-pos/{store_id}/{day}")
    minutes = sorted(random.sample(range(13 * 60), receipts))  # Open 8:00 to 21:00.
    rows = []
    for receipt, minute in enumerate(minutes, start=1):
        sold_at = datetime.combine(day, time(8)) + timedelta(minutes=minute)
        basket = random.sample(ITEMS, random.randint(1, 4))
        for line, (barcode, description, weighed) in enumerate(basket, start=1):
            quantity = f"{random.uniform(0.3, 3):.2f}" if weighed else str(random.randint(1, 2))
            rows.append([
                str(random.randint(1, 2)) if line == 1 else rows[-1][0],
                f"{receipt:04}", str(line), sold_at.isoformat(" "), barcode, description, quantity,
            ])
    closing = datetime.combine(day, time(21, 5)).isoformat(" ")
    rows.append(["1", "0901", "1", closing, ITEMS[1][0], ITEMS[1][1], "-1"])
    rows.append(["1", "0902", "1", closing, "2999999999994", "New item, not set up yet", "1"])
    return rows


def main() -> None:
    yesterday = datetime.now(ZoneInfo(DEFAULT_TIMEZONE)).date() - timedelta(days=1)
    parser = argparse.ArgumentParser(description="Write a made-up POS sales file.")
    parser.add_argument("--store", type=int, default=1)
    parser.add_argument("--date", type=date.fromisoformat, default=yesterday,
                        help="day to simulate, such as 2026-01-15 (default: yesterday)")
    parser.add_argument("--folder", type=Path, help="POS folder (default: the importer's)")
    args = parser.parse_args()

    inbox = (args.folder or default_folder(args.store)) / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    path = inbox / f"sales-{args.date}.csv"
    rows = make_sales(args.store, args.date)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {path}")


if __name__ == "__main__":
    main()

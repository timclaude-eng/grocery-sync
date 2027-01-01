import csv
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from pos_import.importer import PosImporter
from pos_import.mock_pos import HEADER, make_sales
from store_app.api_client import NoAnswer, Product, Rejected

from .conftest import BOK_CHOY, RICE

HEAD = "register,receipt_no,line_no,sold_at,barcode,quantity\n"
RICE_ROW = "1,0001,1,2026-01-15 09:30:00,111,2\n"
BOK_CHOY_ROW = "1,0001,2,2026-01-15 09:30:00,222,1.25\n"


@pytest.fixture
def importer(server, tmp_path):
    return PosImporter(server, 1, tmp_path, ZoneInfo("America/Chicago"), settle_seconds=0)


def drop(importer, text, name="sales.csv", encoding="utf-8"):
    (importer.inbox / name).write_text(text, encoding=encoding)


def names(folder):
    return sorted(path.name for path in folder.iterdir())


def problem_rows(importer, name="sales.csv"):
    with (importer.problems / name).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def test_sales_become_movements(importer, server):
    drop(importer, HEAD + RICE_ROW + BOK_CHOY_ROW)
    [result] = importer.run()
    assert (result.imported, result.returns, result.problems) == (2, 0, [])
    rice, bok_choy = server.saved.values()
    assert (rice.product_id, rice.quantity, rice.type) == (RICE.id, -2, "sold")
    assert (bok_choy.product_id, bok_choy.quantity) == (BOK_CHOY.id, Decimal("-1.25"))
    assert rice.created_at.isoformat() == "2026-01-15T09:30:00-06:00"
    assert names(importer.inbox) == [] and names(importer.done) == ["sales.csv"]


def test_importing_the_same_sales_again_counts_once(importer, server):
    drop(importer, HEAD + RICE_ROW)
    importer.run()
    drop(importer, HEAD + RICE_ROW + BOK_CHOY_ROW)  # A later export that overlaps.
    importer.run()
    assert len(server.sent_ids) == 3 and len(server.saved) == 2
    assert names(importer.done) == ["sales (2).csv", "sales.csv"]


def test_connection_lost_halfway_then_retried(importer, server):
    drop(importer, HEAD + RICE_ROW + BOK_CHOY_ROW)
    server.lose_replies = 1
    with pytest.raises(NoAnswer):
        importer.run()
    assert names(importer.inbox) == ["sales.csv"] and names(importer.done) == []
    [result] = importer.run()
    assert result.imported == 2 and len(server.saved) == 2


def test_same_receipt_number_elsewhere_is_a_different_sale(importer, server, tmp_path):
    drop(importer, HEAD + RICE_ROW
         + RICE_ROW.replace("1,0001", "2,0001", 1)  # another register
         + RICE_ROW.replace("01-15", "01-16"))  # another day
    importer.run()
    other = PosImporter(server, 2, tmp_path / "2", ZoneInfo("America/Chicago"), settle_seconds=0)
    drop(other, HEAD + RICE_ROW)
    other.run()
    assert len(server.saved) == 4


def test_bad_rows_are_set_aside_and_can_be_fixed(importer, server):
    drop(importer, HEAD + RICE_ROW + "1,0002,1,2026-01-15 10:00:00,333,1\n")
    [result] = importer.run()
    assert result.imported == 1
    assert result.problems == ["row 3: unknown barcode 333"]
    assert [row["error"] for row in problem_rows(importer)] == ["unknown barcode 333"]

    # Headquarters adds the product, and the file goes back in the inbox.
    server.products["333"] = Product(3, "Rice Paper", "米纸", "each")
    (importer.problems / "sales.csv").rename(importer.inbox / "sales.csv")
    [result] = importer.run()
    assert (result.imported, result.problems) == (1, [])
    assert len(server.saved) == 2 and names(importer.problems) == []


@pytest.mark.parametrize("row, reason", [
    ("1,0001,1,yesterday,111,2\n", "sold_at is not a date and time"),
    ("1,0001,1,2026-01-15 09:30:00,111,two\n", "quantity is not a valid number"),
    ("1,0001,1,2026-01-15 09:30:00,111,1.2345\n", "quantity is not a valid number"),
    ("1,0001,1,2026-01-15 09:30:00,111,0\n", "quantity is zero"),
    ("1,,1,2026-01-15 09:30:00,111,1\n", "empty: receipt_no"),
    ("1,0001,1\n", "empty: sold_at, barcode, quantity"),
])
def test_invalid_rows(importer, server, row, reason):
    drop(importer, HEAD + row + BOK_CHOY_ROW)
    [result] = importer.run()
    assert result.problems == [f"row 2: {reason}"]
    assert result.imported == 1


def test_row_refused_by_the_server_does_not_block_the_rest(importer, server):
    server.refuse = {RICE.id}
    drop(importer, HEAD + RICE_ROW + BOK_CHOY_ROW)
    [result] = importer.run()
    assert (result.imported, len(result.problems)) == (1, 1)


def test_returns_do_not_go_back_into_stock(importer, server):
    drop(importer, HEAD + RICE_ROW.replace(",2\n", ",-2\n"))
    [result] = importer.run()
    assert (result.imported, result.returns, server.saved) == (0, 1, {})


def test_file_in_the_wrong_format_is_moved_aside(importer, server):
    drop(importer, "a,b\n1,2\n", name="other.csv")
    drop(importer, HEAD + RICE_ROW)
    first, second = importer.run()
    assert first.problems[0].startswith("missing columns") and second.imported == 1
    assert names(importer.problems) == ["other.csv"]


def test_chinese_windows_encoding_is_accepted(importer, server):
    drop(importer, HEAD.replace("quantity", "quantity,description")
         + RICE_ROW.replace("\n", ",茉莉香米\n"), encoding="gbk")
    [result] = importer.run()
    assert (result.imported, result.problems) == (1, [])


def test_a_file_still_being_written_is_left_alone(server, tmp_path):
    importer = PosImporter(server, 1, tmp_path, ZoneInfo("America/Chicago"))
    drop(importer, HEAD + RICE_ROW)
    assert importer.run() == []
    assert names(importer.inbox) == ["sales.csv"]


def test_unknown_store_leaves_files_alone(server, tmp_path):
    importer = PosImporter(server, 99, tmp_path, ZoneInfo("America/Chicago"), settle_seconds=0)
    drop(importer, HEAD + RICE_ROW)
    with pytest.raises(Rejected, match="Store 99"):
        importer.run()
    assert names(importer.inbox) == ["sales.csv"]


def test_mock_pos_is_repeatable_and_lines_are_unique():
    rows = make_sales(1, date(2026, 1, 15))
    assert rows == make_sales(1, date(2026, 1, 15)) != make_sales(2, date(2026, 1, 15))
    keys = [tuple(row[HEADER.index(c)] for c in ("register", "receipt_no", "line_no"))
            for row in rows]
    assert len(set(keys)) == len(rows)

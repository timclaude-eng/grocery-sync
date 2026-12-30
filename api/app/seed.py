"""Sample stores, staff and products. Safe to run more than once.

Run with: python -m app.seed
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import Base, SessionLocal, engine
from .models import Barcode, Product, ReorderLevel, Store, User

STORES = ["Downtown", "Westside", "Lakeview"]

# Made-up barcodes with valid EAN-13 check digits. Codes starting with 2 are
# reserved for in-store use, so they cannot match a real packaged product.
# The last value is the reorder level, used for every store.
PRODUCTS = [
    ("2000000000015", "Jasmine Rice 25 lb", "茉莉香米 25磅", "each", 20),
    ("2000000000022", "Light Soy Sauce 500 ml", "生抽 500毫升", "each", 15),
    ("2000000000039", "Frozen Pork Dumplings 2 lb", "冷冻猪肉水饺 2磅", "each", 20),
    ("2000000000046", "Firm Tofu 14 oz", "老豆腐 14盎司", "each", 25),
    ("2000000000053", "Instant Noodles 5-pack", "方便面 5包装", "each", 30),
    ("2000000000060", "Bok Choy", "小白菜", "lb", 25),
    ("2000000000077", "Napa Cabbage", "大白菜", "lb", 30),
    ("2000000000084", "Fresh Ginger", "生姜", "lb", 8),
]


def seed(session: Session) -> None:
    for name in STORES:
        if session.scalar(select(Store).where(Store.name == name)) is None:
            session.add(Store(name=name))
    session.flush()

    if session.scalar(select(func.count()).select_from(User)) == 0:
        downtown = session.scalars(select(Store).where(Store.name == "Downtown")).one()
        session.add_all([
            User(name="Sample Clerk", store_id=downtown.id, role="clerk"),
            User(name="Sample HQ User", store_id=None, role="hq"),
        ])

    store_ids = session.scalars(select(Store.id).where(Store.name.in_(STORES))).all()
    for code, name_en, name_zh, unit_type, reorder_level in PRODUCTS:
        barcode = session.get(Barcode, code)
        if barcode is None:
            product = Product(name_en=name_en, name_zh=name_zh, unit_type=unit_type)
            session.add(product)
            session.flush()
            barcode = Barcode(barcode=code, product_id=product.id)
            session.add(barcode)
            session.flush()
        for store_id in store_ids:
            if session.get(ReorderLevel, (store_id, barcode.product_id)) is None:
                session.add(ReorderLevel(
                    store_id=store_id, product_id=barcode.product_id, quantity=reorder_level
                ))
    session.commit()


if __name__ == "__main__":
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
    print("Sample data ready.")

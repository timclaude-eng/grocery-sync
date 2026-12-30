"""Run the API with its own local PostgreSQL. No Docker needed.

Data is kept between runs in the folder printed at startup.
"""

import argparse
import os
from pathlib import Path

import pgserver
import uvicorn

# A short path outside the project: PostgreSQL's nested files can go over the
# Windows path length limit inside a deeply nested folder.
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "grocery-sync-db"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the API with a local database.")
    parser.add_argument("--demo", action="store_true", help="add 30 days of simulated sales")
    args = parser.parse_args()

    server = pgserver.get_server(DATA_DIR)
    os.environ["DATABASE_URL"] = server.get_uri().replace("postgresql://", "postgresql+psycopg://")

    # Imported here because the app reads DATABASE_URL when it is imported.
    from app.db import Base, SessionLocal, engine
    from app.demo import add_demo_sales
    from app.main import app
    from app.seed import seed

    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        seed(session)
        if args.demo:
            print(f"Simulated movements added: {add_demo_sales(session)}")

    print(f"Database files: {DATA_DIR}")
    print("Dashboard: http://127.0.0.1:8000/dashboard/")
    print("API:       http://127.0.0.1:8000/docs (Ctrl+C to stop)")
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()

"""Import waiting POS files: python -m pos_import --store 1 [--watch]"""

import argparse
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from store_app.api_client import ApiClient, NoAnswer, Rejected

from .importer import FileResult, PosImporter

DEFAULT_TIMEZONE = "America/Chicago"
WATCH_SECONDS = 10


def default_folder(store_id: int) -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return base / "grocery-sync-pos" / f"store-{store_id}"


def report(result: FileResult) -> None:
    print(f"{result.name}: sales imported: {result.imported}, "
          f"returns skipped: {result.returns}, problems: {len(result.problems)}")
    for problem in result.problems:
        print(f"  {problem}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Import POS sales files for one store.")
    parser.add_argument("--store", type=int, default=1, help="store id (default: 1)")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="address of the central API")
    parser.add_argument("--folder", type=Path, help="folder that holds the inbox")
    parser.add_argument("--timezone", type=ZoneInfo, default=ZoneInfo(DEFAULT_TIMEZONE),
                        help=f"the store's time zone (default: {DEFAULT_TIMEZONE})")
    parser.add_argument("--watch", action="store_true", help="keep running and check for new files")
    args = parser.parse_args()

    client = ApiClient(args.api)
    importer = PosImporter(client, args.store, args.folder or default_folder(args.store),
                           args.timezone)
    print(f"Inbox: {importer.inbox}")
    try:
        while True:
            code = 0
            try:
                results = importer.run()
                for result in results:
                    report(result)
                if not results and not args.watch:
                    print("No files ready. A new file is picked up after 5 seconds.")
            except NoAnswer as error:
                print(f"{error}. Files stay in the inbox and will be tried again.")
                code = 1
            except Rejected as error:
                print(f"Cannot import: {error}")
                return 1
            except OSError as error:  # For example, the POS still has the file open.
                print(f"File problem, will be tried again: {error}")
                code = 1
            if not args.watch:
                return code
            time.sleep(WATCH_SECONDS)
    except KeyboardInterrupt:
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())

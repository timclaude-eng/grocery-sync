# Grocery Sync

Inventory for a fictional multi-store Asian grocery chain. This is a portfolio
project, and all of its data is made up.

![Headquarters dashboard with reorder alerts, daily sales and stock for three stores](docs/images/dashboard.png)

The store app during an outage. Deliveries are saved on the store computer and sent
when the connection returns:

![Store app offline, with two deliveries waiting to send](docs/images/store-app-offline.png)

**Working now**

- A central API that looks up products by barcode, records stock movements, and
  reports current stock for each store.
- A Windows desktop app for receiving stock with a barcode scanner.
- Offline sync: stores keep receiving during an outage, and deliveries are sent
  when the connection returns.
- POS import: sales files from a store's POS become stock movements.
- A headquarters web dashboard: what to reorder, daily sales, and stock by store.

```text
Store app (PySide6)                       Central API (FastAPI)      Dashboard
  saves to SQLite  -- sends when online -->  PostgreSQL  <-- reads --  (browser)
                                                 ^
POS sales files (CSV)  -- POS import ------------+
```

## Run the API

You need Python 3.12. Docker is optional.

```powershell
cd api
py -3.12 -m venv "$env:LOCALAPPDATA\grocery-sync-venv"
$py = "$env:LOCALAPPDATA\grocery-sync-venv\Scripts\python.exe"
& $py -m pip install -r requirements-dev.txt
& $py run_local.py --demo
```

- Dashboard: http://127.0.0.1:8000/dashboard/
- API: http://127.0.0.1:8000/docs

`--demo` adds 30 days of simulated sales and deliveries, so the dashboard has
something to show. Run it again on a later day to add the missing days. Leave it out
to start with no stock.

The virtual environment and database files (`%LOCALAPPDATA%\grocery-sync-db`)
live outside the project because deeply nested folders can exceed the Windows
path length limit.

### With Docker instead

Install the packages as above first, then from the project folder:

```powershell
docker compose up -d
cd api
& $py -m app.seed   # stores and products only, no simulated sales
& $py -m uvicorn app.main:app
```

## Run the store app

Keep the API running. In a second PowerShell window, from the project folder:

```powershell
cd desktop
$py = "$env:LOCALAPPDATA\grocery-sync-venv\Scripts\python.exe"
& $py -m pip install -r requirements-dev.txt
& $py -m store_app --store 1
```

Scan or type a barcode such as `2000000000015`, press Enter, type a quantity, and
press Enter again. USB scanners that act as a keyboard and send Enter should work
without setup.

The first start needs a connection, to download the product list. After that,
receiving works offline. Local data is kept in `%LOCALAPPDATA%\grocery-sync-store`.

### See offline sync work

1. Receive something, then stop the API with Ctrl+C.
2. Receive two more deliveries. The app shows them as waiting to send.
3. Close the app and open it again. They are still there.
4. Start the API. Within about 10 seconds they are sent, each counted once.

## Import POS sales

There is no real POS here, so `mock_pos` writes a made-up sales file for yesterday.
With the API running, from the `desktop` folder:

```powershell
& $py -m pos_import.mock_pos --store 1
& $py -m pos_import --store 1 --watch
```

The importer checks for new files every 10 seconds; press Ctrl+C to stop it. Leave out
`--watch` to run once, for example from Windows Task Scheduler. Its folders are in
`%LOCALAPPDATA%\grocery-sync-pos\store-1`:

| Folder | Contents |
|---|---|
| `inbox` | Files waiting to be imported |
| `done` | Files that were fully processed |
| `problems` | Rows that could not be imported, with the reason |

The mock file has one unknown barcode on purpose, so you will see one problem. To
import a problem row, add the missing product, then move the file back to `inbox`. If
you need to edit it, use a text editor: Excel can turn long barcodes into `2E+12`.

## Test it

From the `api` folder, then again from `desktop`, with `$py` set as above:

```powershell
& $py -m pytest
```

API tests use a temporary PostgreSQL server, separate from your local data.
Desktop tests use a fake server and do not open any windows.

## Endpoints

| Request | Purpose |
|---|---|
| `GET /products` | Full product list, for offline use |
| `GET /products/{barcode}` | Look up a product |
| `POST /stock-movements` | Record a stock change |
| `GET /stores/{store_id}/stock` | Current stock at a store |
| `GET /stores` | Stores, and when each last sent an update |
| `GET /reports/stock` | Stock, reorder level and recent sales, for every store |
| `GET /reports/daily-sales` | One product's sales per store per day |

Example movement:

```json
{
  "id": "7b0c2a52-6a53-4a0e-9d0e-0d4d7f6f3f10",
  "store_id": 1,
  "product_id": 1,
  "quantity": "24",
  "type": "received",
  "created_at": "2026-01-15T09:30:00-06:00"
}
```

`received` is positive, `sold` and `damaged` are negative, and `adjustment` can
be either. Quantities are returned as text, such as `"24.000"`, to keep them exact.

## Design decisions

**Stock is calculated, not stored.** Each change is its own row, and current
stock is the sum. Two offline stores never overwrite each other's totals, and
there is a history of every change.

**The sender chooses the movement ID.** If a store loses its connection before
seeing the reply, it can safely send the same movement again. The first request
returns 201 and a repeat returns 200 without counting twice. Reusing an ID for
different data returns 409.

**The database handles duplicates.** The API uses `INSERT ... ON CONFLICT DO
NOTHING`. Checking for the ID first in Python would fail when two retries arrive
together.

**Stock can go negative.** A sale may sync before its delivery does. Rejecting
it would lose a real sale.

**Save locally first, send second.** The store app writes each delivery to a SQLite
file before anything else, then sends it in the background. This is known as the
outbox pattern. If no reply arrives, the entry stays and is sent again with the
same ID, so it counts once.

**Stock on screen = the server's last total + entries it does not include yet.** The
app asks for a new total only after every send has been answered. It saves that total
and clears the sent entries in one transaction, so nothing is counted twice or
missed, even if the app stops halfway.

**There are no edit conflicts to resolve.** Stores only add movements, and additions
give the same total in any order.

**A refused entry does not block the others.** It is set aside, left out of stock,
and shown for review. It is never deleted silently.

**Network calls run in the background.** The window stays responsive on a slow
connection.

**POS files can be imported twice safely.** Each sale's movement ID is worked out from
the store, date, register, receipt and line number. The same sale always gets the same
ID, so the API ignores repeats. A file leaves the inbox only after every row has been
answered, so an outage halfway just means sending the file again.

**One bad row does not stop a file.** It goes to `problems` with the reason, and the
rest are imported.

**Returns do not go back into stock.** Returned groceries often cannot be sold again,
so the importer counts them but leaves the decision to staff.

**Sales reports use full days in one time zone.** Days start at midnight US Central.
Today is left out, because a half-finished day looks like a drop in sales.

**The dashboard uses plain HTML, CSS and JavaScript.** It is one read-only page, so it
needs no build step. A larger site with forms and many pages would justify a
framework such as React.

**Two timestamps.** `created_at` is when it happened in the store, and
`recorded_at` is when the server received it.

## Known limits

- Unsent deliveries exist only on the store computer, so a failed disk would lose
  them.
- Sending stops at the first server error (5xx) and starts again from the same entry.
  An entry that always causes one would hold up those behind it.
- Every sync downloads the store's full stock list. A large chain would send only
  the changes.
- The sales chart shows up to three stores. More would need a store picker or small
  separate charts.
- The POS file format is made up. A real POS would need its own version of
  `sales_file.py`.
- POS rows are sent one at a time. A very busy store would need a bulk endpoint.
- There are no prices, so reports show quantities rather than money.
- No login yet. Anyone who can reach the API can change stock, so run it only on
  your own computer.
- Tables are created at startup. Changing existing tables will need a migration
  tool such as Alembic.
- Stock is summed on every request. With a long history, it would need periodic
  snapshots.

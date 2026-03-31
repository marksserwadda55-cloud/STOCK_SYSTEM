# Stock System ERP

`Stock System ERP` is a desktop inventory, sales, and business tracking system built with `CustomTkinter` and `SQLite`.

It is designed for small to medium businesses that need to:

- track stock
- sell items quickly from a POS screen
- manage customers and loyalty points
- monitor debts, expenses, and profit
- work across more than one branch
- keep business records backed up locally

The desktop app works on local data. It also includes an optional secure cloud API for syncing selected records such as sales, purchases, and expenses.

The newer cloud layer is designed for SaaS-style use, where multiple businesses can use one API while keeping their data separated by tenant.

## What This System Does

In simple terms, this system helps you run daily shop operations from one place.

- You can add products, restock them, and see what is running low.
- You can sell items by barcode and automatically reduce stock.
- You can register customers, reward them with points, and track credit sales.
- You can monitor money coming in, money going out, and what customers still owe.
- You can manage branches, move stock between locations, and review business performance.

## Main Features

### Sales and Customer Management

#### POS Terminal

The POS screen is where sales happen.

- Scan or type a barcode to sell an item.
- Stock is reduced automatically after each sale.
- You can choose payment methods such as cash, mobile money, card, store credit, or credit.
- Credit sales require a customer name so the debt can be tracked properly.
- Loyalty points can be earned and redeemed during a sale.
- Customer details can be captured during checkout.

#### Debtors Ledger

This section shows customers who bought on credit and still owe money.

- View each debtor's total credit sales, payments made, and outstanding balance.
- Record debt payments when a customer pays back.
- Keep accounts receivable organized in one place.

#### Loyalty Members

This section stores customer profiles.

- Save customer name, phone number, and email.
- Track loyalty points automatically.
- See total amount spent and last visit date.
- Update customer information when it changes.

#### Marketing Queue

This helps you follow up with inactive customers.

- Generate a list of customers who have not visited recently.
- Prepare simple re-engagement messages.
- Mark pending marketing messages as sent after follow-up.

### Stock and Purchasing

#### Inventory Grid

This is the main stock list.

- Search by product name, barcode, or category.
- Filter stock by branch.
- See quantity, cost price, and selling price.
- Low-stock items are highlighted so they stand out quickly.

#### Buy / Add Stock

This is used when new stock arrives.

- Add new products or restock existing ones.
- Record quantity received, supplier name, unit cost, and retail price.
- Save procurement notes and payment method.
- Increase stock in the selected branch automatically.

#### Purchase Orders

This helps you plan stock purchases before receiving items.

- Create draft purchase orders.
- Approve purchase orders.
- Receive purchase orders and move them into active stock.
- Auto-draft orders for low-stock items.

#### Supplier Marketplace

This stores supplier price offers for comparison.

- Save supplier names, contacts, and quoted prices.
- Mark featured suppliers.
- See the best available quote for a product.
- Use saved quotes to make better buying decisions.

#### Inventory Transfers

This is for moving stock between branches or warehouses.

- Create a transfer from one location to another.
- Mark transfers as shipped and then received.
- Keep a clear record of stock movement between locations.

#### AI Forecasting

This uses recent sales history to estimate future stock needs.

- Reviews recent product sales.
- Predicts likely stock demand for the next 7 days.
- Flags items that may need restocking soon.
- Creates alerts when the system sees a likely shortage.

#### Branch Overview

This gives a quick view of multi-branch performance.

- Compare revenue by branch.
- Compare expenses by branch.
- See receivables per branch.

### Financial Tracking

#### Log Expense

Use this to record business expenses.

- Save expense category, amount, and note.
- Attach each expense to a branch.
- Large expenses can trigger alerts.

#### Executive Report

This is a high-level financial summary for admins.

- View revenue, cost of goods sold, expenses, receivables, and payables.
- See true net profit based on recorded data.
- Review charts for revenue, costs, and expenses.

#### Revenue Analytics

This shows sales trends in a visual way.

- View payment distribution.
- Track daily revenue trends over time.

#### Tax Ready PDF

This creates a simple PDF summary for reporting.

- Export revenue, cost of goods sold, expenses, debt collections, and net profit.
- Include an expense breakdown by category.

#### Owner Feed

This is a management alert view.

- See business alerts in one place.
- Review low-stock warnings and important activity.
- Export a JSON owner snapshot with branch and stock summary data.

#### SaaS Executive Dashboard

This is a cloud-facing KPI dashboard for business owners.

- Tracks `GMV` which means the total value of all recorded sales.
- Calculates `inventory turnover` to show how quickly stock is moving.
- Calculates `shrinkage rate` by comparing system stock with physical count records.
- Summarizes GMV by branch so owners can compare locations quickly.
- Includes an activity heatmap so owners can see which hours and days are busiest.

### Admin Tools

#### Cloud Security

This connects the desktop app to the secure API.

- Save the cloud API URL.
- Save the tenant code for the business you want to log into.
- Log in with a secure token-based session.
- Test protected API access.
- Sync selected sales, purchases, and expenses to the API.
- Store cloud session details such as tenant, plan, and expiry locally for reuse.

#### Branches

This is where branch records are managed.

- Create and store branch names and locations.
- Use branches in stock, sales, expenses, and reports.

#### Audit Trail

This keeps a history of important actions.

- Records actions such as sales, stock changes, expenses, debt payments, and resets.
- Helps with traceability and accountability.

#### White Label

This lets you customize the app's look.

- Change the business name.
- Change the theme color.
- Add a logo for login and sidebar branding.

#### Staff Access

This manages user accounts and roles.

- Create staff logins.
- Assign `admin`, `user`, or `cashier` roles.
- Control who can access sensitive tools.

#### Bulk Import

This is the fastest way to load many products at once.

- Import stock from `Excel` or `CSV`.
- Minimum required columns are `barcode` and `name`.
- Optional columns include `category`, `quantity`, `cost_price`, and `retail_price`.

#### Bulk Export

This saves business data for reporting or backup use.

- Export inventory to `Excel` or `CSV`.
- When exporting to Excel, the workbook can include inventory, sales, purchases, and expenses.

#### Hard Reset

This clears business operating data.

- It now creates an automatic backup before clearing data.
- It requires you to type `RESET` before the wipe is allowed to continue.
- It clears business records more completely, including transfers, purchase orders, audit history, branches, warehouses, and pending sync queue data.
- After the reset, the app rebuilds the default system structure such as the main branch.
- Use it only when you intentionally want a full business reset.

#### Logout and Backup

When the user logs out, the system creates a backup copy of the database automatically.

#### Offline-First Cloud Sync

This keeps the POS useful even when cloud connectivity is unavailable.

- Sales, purchases, and expenses are still saved locally first.
- If cloud sync fails, the event is added to a local pending sync queue instead of being lost.
- The app retries pending sync items in the background every 30 seconds once the cloud session is active again.
- This makes the desktop app local-first and cloud-synced.

#### Sync Monitor

This gives admins a direct view of cloud sync health inside the desktop app.

- Shows the local pending cloud queue.
- Shows the last sync error for each pending event.
- Lets you trigger a manual retry instead of waiting for the background cycle.

#### Cloud KPI

This opens the cloud executive dashboard from the desktop app.

- Pulls tenant KPI data from the secure API.
- Shows GMV by branch.
- Shows the cloud activity heatmap.

## User Roles

The app supports three roles:

- `admin`: full access to sales, stock, reports, branches, staff tools, branding, cloud settings, and reset functions
- `user`: access to daily operations such as stock, purchasing, transfers, forecasting, expenses, and branch-level working tools
- `cashier`: focused access for selling, customer handling, debt tracking, and inventory viewing

## How Data Is Stored

The system uses `SQLite` for local storage.

Main data areas include:

- users
- products
- inventory levels by branch
- customers
- sales
- purchases
- suppliers and supplier quotes
- expenses
- debt payments
- marketing queue
- owner alerts
- audit logs
- pending cloud sync queue
- branches, warehouses, transfers, and purchase orders

## Project Files

Important files and folders in this repository:

```text
STOCK_SYSTEM/
|-- actions.py            # Desktop app entry point
|-- cloud_api.py          # Optional secure API
|-- cloud_client.py       # Client used by the desktop app to talk to the API
|-- README.md             # Project guide
|-- requirements.txt      # Python dependencies
|-- .env.example          # Example API environment settings
|-- inventory.db          # Main local database (created/updated by the app)
|-- backups/              # Automatic database backups
|-- reports/              # Exported reports such as Excel, PDF, and JSON files
|-- receipts/             # Receipt-related output/storage
`-- vault_reports/        # Additional report output/storage
```

## Getting Started

### 1. Install dependencies

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Run the desktop app

```powershell
python actions.py
```

On first launch, the app creates the database structure if it does not already exist.

### 3. Default admin login

```text
Username: admin
Password: admin123
Role: admin
```

Change the default password before using the system in a real business environment.

## Optional Secure Cloud API

The cloud API is optional. It is useful when you want protected endpoints for inventory access and syncing selected business activity.

The current cloud API now includes a multi-tenant SaaS foundation. Each tenant represents one business, and authenticated users are scoped to that tenant so one company does not read another company's data through the API.

### Run locally with Uvicorn

```powershell
copy .env.example .env
uvicorn cloud_api:app --host 0.0.0.0 --port 8000
```

### Run with Docker Compose

```powershell
copy .env.example .env
docker compose up --build
```

### What the API provides

- `/health` for a simple health check
- `/ready` to confirm database and secret-key readiness
- `/tenants/register` to create a new tenant and its first admin
- `/login` for token-based authentication
- `/tenant/me` for tenant profile, limits, and usage
- `/tenant/status` for current tenant activity and usage health
- protected inventory, sales, purchase, and expense endpoints
- tenant-scoped user management and role-based permission checks
- `/dashboard/executive` for SaaS KPI reporting
- `/analytics/activity-heatmap` for time-based sales activity analysis
- `/inventory/physical-counts` for recording physical stock counts used in shrinkage reporting
- `/tenant/api-key/rotate` and `/integrations/inventory` for API-key based integrations
- `/ops/tenants/status` for provider-level tenant health monitoring with `X-Ops-Key`
- rate limiting on login, read, and write routes

### SaaS Notes

- Tenant isolation is enforced in the API and JWT claims.
- The current repository still uses `SQLite` in development.
- PostgreSQL Row-Level Security is not active in this local SQLite setup.
- If you want database-level tenant walls, deploy the cloud API on PostgreSQL and add RLS policies there.
- The ops monitoring route needs `ERP_OPS_DASHBOARD_KEY` set in the environment before it will work.

## Notes

- The app is branch-aware, so many actions depend on the currently selected branch.
- Low-stock items are highlighted when quantity is `5` or less.
- Backups are created on logout.
- Hard reset now creates a backup before wiping data.
- Cloud sync failures are queued locally and retried in the background.
- Reports and exports are saved into project folders such as `reports/`.

## Modules Used

### Desktop Application (`actions.py`)

| Module | Purpose |
|---|---|
| `customtkinter` | Modern themed GUI framework for the desktop app |
| `tkinter` (Canvas, Scrollbar, filedialog, messagebox) | Core GUI widgets and dialogs |
| `matplotlib` | Charts and graphs for financial reports and forecasting |
| `matplotlib.backends.backend_tkagg` | Embeds matplotlib charts inside the Tkinter window |
| `matplotlib.backends.backend_pdf` | Exports charts and reports to PDF |
| `pandas` | Data analysis, SQL query results as DataFrames, Excel export |
| `openpyxl` | Excel file reading and writing for bulk import and export |
| `sqlite3` | Local database storage |
| `json` | Serializing audit logs, cloud sync payloads, and owner snapshots |
| `os` | File and directory operations |
| `shutil` | Database backup file copying |
| `datetime` | Timestamps for sales, purchases, expenses, and backups |
| `uuid` | Generating unique transfer IDs |
| `PIL` (Pillow) | Loading and displaying logo images in the sidebar and login screen |

### Cloud API (`cloud_api.py`)

| Module | Purpose |
|---|---|
| `fastapi` | Web framework for the REST API |
| `uvicorn` | ASGI server to run the FastAPI app |
| `pydantic` | Request body validation and data models |
| `python-jose` (`jose`) | JWT token creation and verification |
| `bcrypt` | Password hashing and verification |
| `sqlite3` | Database storage for the API |
| `logging` | Structured JSON request and event logging |
| `json` | JSON serialization for API responses and logs |
| `os` | Environment variable access |
| `re` | Slug generation for tenant codes |
| `secrets` | Secure API key generation |
| `uuid` | Tenant and record ID generation |
| `time` | Rate limiting window tracking |
| `collections` (defaultdict, deque) | In-memory rate limit buckets |
| `datetime` | Token expiry and timestamp handling |
| `pathlib` | Resolving the `.env` file path |
| `typing` | Type hints for function signatures |
| `contextlib` | Lifespan context manager for startup logic |

### Cloud Client (`cloud_client.py`)

| Module | Purpose |
|---|---|
| `json` | Encoding and decoding API request and response bodies |
| `datetime` | Token expiry comparison |
| `urllib` (request, error, parse) | Making HTTP requests to the cloud API without third-party dependencies |

### Database Utility (`database.py`)

| Module | Purpose |
|---|---|
| `sqlite3` | Creating the initial database and core tables |

### Database Repair (`repair_db.py`)

| Module | Purpose |
|---|---|
| `sqlite3` | Inspecting and patching the users table schema |

## Summary

This project is more than a stock list. It combines inventory control, sales, purchasing, customer management, debt tracking, financial reporting, branch operations, and optional cloud protection in one desktop system.

If you want a simple way to understand it, think of it as a local business control center for stock, sales, customers, and money.

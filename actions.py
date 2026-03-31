import json
import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from uuid import uuid4

import customtkinter as ctk
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from tkinter import Canvas, Scrollbar, filedialog, messagebox

from cloud_client import SecureCloudClient

try:
    from PIL import Image
except Exception:
    Image = None


DB_NAME = "inventory.db"
BACKUP_PATH = "backups"
REPORTS_PATH = "reports"
SALE_PAYMENT_METHODS = ["CASH", "M-MONEY", "VISA", "STORE CREDIT", "CREDIT"]
PURCHASE_PAYMENT_METHODS = ["CASH", "M-MONEY", "VISA", "STORE CREDIT", "CREDIT BUY"]
DEBT_PAYMENT_METHODS = ["CASH", "M-MONEY", "VISA", "STORE CREDIT"]
LIQUID_PAYMENT_METHODS = {"CASH", "M-MONEY", "VISA"}
DEFAULT_THEME_COLOR = "#d4af37"
POINTS_PER_TEN_DOLLARS = 1
POINT_REDEMPTION_VALUE = 0.10


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)


def get_connection():
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def perform_backup():
    ensure_dir(BACKUP_PATH)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_file = os.path.join(BACKUP_PATH, f"backup_{timestamp}.db")
    try:
        shutil.copy2(DB_NAME, backup_file)
        return backup_file
    except Exception:
        return ""


def get_table_columns(conn, table_name):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def add_column_if_missing(conn, table_name, column_name, column_def):
    if column_name not in get_table_columns(conn, table_name):
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}")


def get_setting(conn, key, default_value=""):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row and row[0] is not None else default_value


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def sync_product_total(conn, product_id):
    total = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM inventory_levels WHERE product_id=?",
        (product_id,),
    ).fetchone()[0]
    conn.execute("UPDATE products SET quantity=? WHERE id=?", (int(total or 0), product_id))


def ensure_db_schema():
    with get_connection() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "username TEXT PRIMARY KEY, "
            "password TEXT, "
            "role TEXT DEFAULT 'cashier')"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings ("
            "key TEXT PRIMARY KEY, "
            "value TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS branches ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT UNIQUE, "
            "location TEXT, "
            "is_active INTEGER DEFAULT 1)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS products ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "barcode TEXT UNIQUE, "
            "name TEXT, "
            "category TEXT, "
            "quantity INTEGER DEFAULT 0, "
            "price REAL DEFAULT 0, "
            "cost_price REAL DEFAULT 0, "
            "retail_price REAL DEFAULT 0, "
            "supplier_id INTEGER DEFAULT 0)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS inventory_levels ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "product_id INTEGER, "
            "branch_id INTEGER, "
            "quantity INTEGER DEFAULT 0, "
            "UNIQUE(product_id, branch_id))"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS customers ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT, "
            "phone TEXT, "
            "email TEXT, "
            "points INTEGER DEFAULT 0, "
            "total_spent REAL DEFAULT 0, "
            "registration_date TEXT, "
            "last_visit TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sales ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "product_id INTEGER, "
            "customer_id INTEGER, "
            "branch_id INTEGER, "
            "qty_sold INTEGER DEFAULT 1, "
            "total_revenue REAL DEFAULT 0, "
            "total_cost REAL DEFAULT 0, "
            "payment_type TEXT DEFAULT 'CASH', "
            "customer_name TEXT, "
            "sale_date TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS purchases ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "product_id INTEGER, "
            "barcode TEXT, "
            "product_name TEXT, "
            "qty_added INTEGER, "
            "unit_cost REAL, "
            "total_cost REAL, "
            "payment_type TEXT, "
            "supplier_name TEXT, "
            "notes TEXT, "
            "purchase_date TEXT, "
            "branch_id INTEGER)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS suppliers ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT UNIQUE, "
            "contact TEXT, "
            "balance_owed REAL DEFAULT 0, "
            "featured INTEGER DEFAULT 0)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS supplier_quotes ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "supplier_id INTEGER, "
            "product_name TEXT, "
            "unit_price REAL, "
            "featured INTEGER DEFAULT 0, "
            "updated_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS expenses ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "category TEXT, "
            "amount REAL, "
            "note TEXT, "
            "expense_date TEXT, "
            "branch_id INTEGER)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS debt_payments ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "customer_name TEXT, "
            "amount REAL, "
            "payment_type TEXT, "
            "payment_date TEXT, "
            "note TEXT, "
            "branch_id INTEGER)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS marketing_queue ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "customer_id INTEGER, "
            "customer_name TEXT, "
            "phone TEXT, "
            "email TEXT, "
            "message TEXT, "
            "status TEXT DEFAULT 'PENDING', "
            "created_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS owner_alerts ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "severity TEXT, "
            "message TEXT, "
            "branch_id INTEGER, "
            "created_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS audit_logs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "actor_username TEXT, "
            "action TEXT, "
            "table_name TEXT, "
            "record_id TEXT, "
            "old_value TEXT, "
            "new_value TEXT, "
            "reason TEXT, "
            "created_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS pending_cloud_sync ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "event_type TEXT, "
            "payload_json TEXT, "
            "created_at TEXT, "
            "last_error TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS warehouses ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT UNIQUE, "
            "location_type TEXT, "
            "linked_branch_id INTEGER UNIQUE)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS inventory_transfers ("
            "id TEXT PRIMARY KEY, "
            "product_id INTEGER, "
            "quantity INTEGER, "
            "from_warehouse_id INTEGER, "
            "to_warehouse_id INTEGER, "
            "transit_warehouse_id INTEGER, "
            "status TEXT DEFAULT 'PENDING', "
            "created_by TEXT, "
            "shipped_by TEXT, "
            "received_by TEXT, "
            "note TEXT, "
            "created_at TEXT, "
            "shipped_at TEXT, "
            "received_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS purchase_orders ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "barcode TEXT, "
            "product_name TEXT, "
            "category TEXT, "
            "supplier_name TEXT, "
            "quantity INTEGER, "
            "unit_cost REAL, "
            "total_cost REAL, "
            "payment_type TEXT DEFAULT 'CREDIT BUY', "
            "warehouse_id INTEGER, "
            "status TEXT DEFAULT 'DRAFT', "
            "notes TEXT, "
            "created_by TEXT, "
            "approved_by TEXT, "
            "received_by TEXT, "
            "created_at TEXT, "
            "approved_at TEXT, "
            "received_at TEXT)"
        )

        add_column_if_missing(conn, "products", "barcode", "TEXT")
        add_column_if_missing(conn, "products", "name", "TEXT")
        add_column_if_missing(conn, "products", "category", "TEXT")
        add_column_if_missing(conn, "products", "quantity", "INTEGER DEFAULT 0")
        add_column_if_missing(conn, "products", "price", "REAL DEFAULT 0")
        add_column_if_missing(conn, "products", "cost_price", "REAL DEFAULT 0")
        add_column_if_missing(conn, "products", "retail_price", "REAL DEFAULT 0")
        add_column_if_missing(conn, "products", "supplier_id", "INTEGER DEFAULT 0")

        add_column_if_missing(conn, "customers", "phone", "TEXT")
        add_column_if_missing(conn, "customers", "email", "TEXT")
        add_column_if_missing(conn, "customers", "points", "INTEGER DEFAULT 0")
        add_column_if_missing(conn, "customers", "total_spent", "REAL DEFAULT 0")
        add_column_if_missing(conn, "customers", "registration_date", "TEXT")
        add_column_if_missing(conn, "customers", "last_visit", "TEXT")

        add_column_if_missing(conn, "sales", "customer_id", "INTEGER")
        add_column_if_missing(conn, "sales", "branch_id", "INTEGER")
        add_column_if_missing(conn, "sales", "qty_sold", "INTEGER DEFAULT 1")
        add_column_if_missing(conn, "sales", "total_revenue", "REAL DEFAULT 0")
        add_column_if_missing(conn, "sales", "total_cost", "REAL DEFAULT 0")
        add_column_if_missing(conn, "sales", "payment_type", "TEXT DEFAULT 'CASH'")
        add_column_if_missing(conn, "sales", "customer_name", "TEXT")
        add_column_if_missing(conn, "sales", "sale_date", "TEXT")

        add_column_if_missing(conn, "purchases", "branch_id", "INTEGER")
        add_column_if_missing(conn, "suppliers", "featured", "INTEGER DEFAULT 0")
        add_column_if_missing(conn, "inventory_transfers", "note", "TEXT")

        conn.execute(
            "INSERT OR IGNORE INTO users (username, password, role) VALUES ('admin', 'admin123', 'admin')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO branches (id, name, location, is_active) VALUES (1, 'Main Branch', 'HQ', 1)"
        )
        set_setting(conn, "business_name", get_setting(conn, "business_name", "Stock System"))
        set_setting(conn, "theme_color", get_setting(conn, "theme_color", DEFAULT_THEME_COLOR))
        set_setting(conn, "logo_path", get_setting(conn, "logo_path", ""))

        default_branch_id = conn.execute(
            "SELECT id FROM branches WHERE is_active=1 ORDER BY id LIMIT 1"
        ).fetchone()[0]

        for branch_id, branch_name in conn.execute(
            "SELECT id, name FROM branches WHERE is_active=1"
        ).fetchall():
            conn.execute(
                "INSERT OR IGNORE INTO warehouses (id, name, location_type, linked_branch_id) VALUES (?, ?, 'RETAIL', ?)",
                (branch_id, branch_name, branch_id),
            )
        conn.execute(
            "INSERT OR IGNORE INTO warehouses (name, location_type, linked_branch_id) VALUES ('In Transit', 'TRANSIT', NULL)"
        )

        if conn.execute("SELECT COUNT(*) FROM inventory_levels").fetchone()[0] == 0:
            products = conn.execute("SELECT id, COALESCE(quantity, 0) FROM products").fetchall()
            for product_id, quantity in products:
                conn.execute(
                    "INSERT OR IGNORE INTO inventory_levels (product_id, branch_id, quantity) VALUES (?, ?, ?)",
                    (product_id, default_branch_id, int(quantity or 0)),
                )

        conn.execute("UPDATE sales SET branch_id=? WHERE branch_id IS NULL", (default_branch_id,))
        conn.execute("UPDATE purchases SET branch_id=? WHERE branch_id IS NULL", (default_branch_id,))
        conn.execute("UPDATE expenses SET branch_id=? WHERE branch_id IS NULL", (default_branch_id,))
        conn.execute("UPDATE debt_payments SET branch_id=? WHERE branch_id IS NULL", (default_branch_id,))

        for product_id, in conn.execute("SELECT id FROM products").fetchall():
            sync_product_total(conn, product_id)

        conn.commit()


def forecast_series(values, future_days):
    cleaned = [float(v or 0) for v in values]
    if not cleaned:
        return 0.0, 0.0, 0.0
    average = sum(cleaned) / len(cleaned)
    if len(cleaned) == 1:
        return average * future_days, average, 0.0

    n = len(cleaned)
    x_mean = (n - 1) / 2
    y_mean = average
    numerator = sum((idx - x_mean) * (value - y_mean) for idx, value in enumerate(cleaned))
    denominator = sum((idx - x_mean) ** 2 for idx in range(n))
    slope = numerator / denominator if denominator else 0.0
    intercept = y_mean - (slope * x_mean)
    future_total = 0.0
    for offset in range(future_days):
        forecast_value = intercept + slope * (n + offset)
        future_total += max(forecast_value, 0.0)
    return future_total, average, slope


def json_dump(value):
    return json.dumps(value, default=str, ensure_ascii=True)


class StockSystemApp(ctk.CTk):
    def __init__(self, user, role, login_window):
        super().__init__()
        self.current_user = user
        self.role = role
        self.login_window = login_window
        self.brand_image = None
        self.sidebar = None
        self.work = None
        self.branch_var = ctk.StringVar(value="")
        self.search_var = ctk.StringVar(value="")
        self.branch_selector = None
        self.brand_label = None
        self.table_headers = ["BARCODE", "NAME", "CATEGORY", "QUANTITY", "COST", "RETAIL"]
        self.load_branding()
        self.load_cloud_client()

        self.title(f"{self.business_name} v80 - {self.current_user.upper()}")
        self.geometry("1650x940")
        self.configure(fg_color="#0a0a0a")
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.build_sidebar()
        self.build_workspace()
        self.search_var.trace_add("write", self.search_inventory)
        self.refresh_inventory()
        self.schedule_cloud_sync()

    def load_branding(self):
        with get_connection() as conn:
            self.business_name = get_setting(conn, "business_name", "Stock System")
            self.theme_color = get_setting(conn, "theme_color", DEFAULT_THEME_COLOR) or DEFAULT_THEME_COLOR
            self.logo_path = get_setting(conn, "logo_path", "")

    def load_cloud_client(self):
        with get_connection() as conn:
            api_url = get_setting(conn, "cloud_api_url", "")
            token = get_setting(conn, "cloud_token", "")
            token_expiry = get_setting(conn, "cloud_token_expiry", "")
            username = get_setting(conn, "cloud_username", "")
            role = get_setting(conn, "cloud_role", "")
            tenant_code = get_setting(conn, "cloud_tenant_code", "")
            tenant_id = get_setting(conn, "cloud_tenant_id", "")
            business_name = get_setting(conn, "cloud_business_name", "")
            plan_type = get_setting(conn, "cloud_plan_type", "")
        self.cloud_client = SecureCloudClient(
            api_url=api_url,
            token=token,
            token_expiry=token_expiry,
            username=username,
            role=role,
            tenant_code=tenant_code,
            tenant_id=tenant_id,
            business_name=business_name,
            plan_type=plan_type,
        )

    def persist_cloud_session(self):
        with get_connection() as conn:
            set_setting(conn, "cloud_api_url", self.cloud_client.api_url)
            set_setting(conn, "cloud_token", self.cloud_client.token or "")
            set_setting(conn, "cloud_token_expiry", self.cloud_client.token_expiry or "")
            set_setting(conn, "cloud_username", self.cloud_client.username or "")
            set_setting(conn, "cloud_role", self.cloud_client.role or "")
            set_setting(conn, "cloud_tenant_code", self.cloud_client.tenant_code or "")
            set_setting(conn, "cloud_tenant_id", self.cloud_client.tenant_id or "")
            set_setting(conn, "cloud_business_name", self.cloud_client.business_name or "")
            set_setting(conn, "cloud_plan_type", self.cloud_client.plan_type or "")
            conn.commit()

    def try_cloud_login(self, username, password, silent=True):
        if not self.cloud_client.api_url:
            return False
        try:
            self.cloud_client.login(username, password, tenant_code=self.cloud_client.tenant_code)
            self.persist_cloud_session()
            return True
        except Exception as exc:
            if not silent:
                messagebox.showerror("Cloud Login", str(exc))
            return False

    def queue_cloud_event(self, event_type, payload, error_message=""):
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO pending_cloud_sync (event_type, payload_json, created_at, last_error) "
                "VALUES (?, ?, ?, ?)",
                (event_type, json.dumps(payload), now_str(), error_message or None),
            )
            conn.commit()

    def process_pending_cloud_sync(self):
        if not self.cloud_client.api_url or not self.cloud_client.is_authenticated():
            return
        try:
            self.cloud_client.fetch_ready()
        except Exception:
            return

        with get_connection() as conn:
            rows = conn.execute(
                "SELECT id, event_type, payload_json FROM pending_cloud_sync ORDER BY id ASC LIMIT 50"
            ).fetchall()

        for sync_id, event_type, payload_json in rows:
            try:
                payload = json.loads(payload_json or "{}")
                if event_type == "sale":
                    self.cloud_client.post_sale(payload)
                elif event_type == "purchase":
                    self.cloud_client.post_purchase(payload)
                elif event_type == "expense":
                    self.cloud_client.post_expense(payload)
                else:
                    raise RuntimeError(f"Unsupported sync event: {event_type}")
            except Exception as exc:
                with get_connection() as conn:
                    conn.execute(
                        "UPDATE pending_cloud_sync SET last_error=? WHERE id=?",
                        (str(exc), sync_id),
                    )
                    conn.commit()
                return

            with get_connection() as conn:
                conn.execute("DELETE FROM pending_cloud_sync WHERE id=?", (sync_id,))
                conn.commit()

    def schedule_cloud_sync(self):
        """Schedule cloud sync with proper cleanup handling"""
        if not hasattr(self, '_sync_active'):
            self._sync_active = True
        
        def _runner():
            if not self._sync_active:  # Stop syncing if logout started
                return
            try:
                self.process_pending_cloud_sync()
            except Exception as e:
                self.create_alert(f"Cloud sync error: {str(e)}", severity="WARN")
            finally:
                if self._sync_active:  # Only reschedule if still active
                    self.after(30000, _runner)

        self.after(30000, _runner)

    def sync_cloud_event(self, event_type, payload):
        if not self.cloud_client.api_url:
            return
        if not self.cloud_client.is_authenticated():
            self.queue_cloud_event(event_type, payload, "Cloud session is not authenticated.")
            return
        try:
            if event_type == "sale":
                self.cloud_client.post_sale(payload)
            elif event_type == "purchase":
                self.cloud_client.post_purchase(payload)
            elif event_type == "expense":
                self.cloud_client.post_expense(payload)
        except Exception as exc:
            self.queue_cloud_event(event_type, payload, str(exc))
            self.create_alert(
                f"Cloud sync failed for {event_type}: {exc}",
                severity="WARN",
                branch_id=payload.get("branch_id"),
            )

    def run_query(self, query, params=()):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            conn.commit()
            return cursor.fetchall()

    def fetch_dataframe(self, query, params=()):
        with get_connection() as conn:
            return pd.read_sql_query(query, conn, params=params)

    def build_sidebar(self):
        if self.sidebar is not None:
            self.sidebar.destroy()

        self.sidebar = ctk.CTkScrollableFrame(self, width=300, corner_radius=0, fg_color="#111111")
        self.sidebar.grid(row=0, column=0, sticky="nsew")

        if self.logo_path and os.path.exists(self.logo_path) and Image is not None:
            try:
                image = Image.open(self.logo_path)
                image.thumbnail((110, 110))
                self.brand_image = ctk.CTkImage(light_image=image, dark_image=image, size=image.size)
                ctk.CTkLabel(self.sidebar, text="", image=self.brand_image).pack(pady=(25, 10))
            except Exception:
                self.brand_image = None

        self.brand_label = ctk.CTkLabel(
            self.sidebar,
            text=self.business_name.upper(),
            font=("Georgia", 26, "bold"),
            text_color=self.theme_color,
        )
        self.brand_label.pack(pady=(20, 30))

    def add_section(self, text):
        ctk.CTkLabel(
            self.sidebar,
            text=text,
            text_color="#7f8c8d",
            font=("Arial", 11, "bold"),
        ).pack(pady=(18, 6))

    def add_nav(self, text, command, color):
        ctk.CTkButton(
            self.sidebar,
            text=text,
            command=command,
            fg_color=color if color else "transparent",
            hover_color="#2a2a2a",
            border_width=1 if not color else 0,
            border_color=self.theme_color,
            height=42,
        ).pack(fill="x", padx=18, pady=5)

    def build_sidebar(self):
        self.sidebar = ctk.CTkFrame(self, fg_color="#0f0f0f", width=280, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(0, weight=1)
        self.sidebar.grid_propagate(False)

        # Brand area
        brand_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_frame.pack(fill="x", padx=18, pady=(18, 0))

        if self.logo_path and os.path.exists(self.logo_path):
            try:
                from PIL import Image
                img = Image.open(self.logo_path)
                img = img.resize((180, 60), Image.Resampling.LANCZOS)
                self.brand_image = ctk.CTkImage(img)
                self.brand_label = ctk.CTkLabel(brand_frame, image=self.brand_image)
            except Exception:
                self.brand_image = None
                self.brand_label = ctk.CTkLabel(
                    brand_frame,
                    text=self.business_name.upper(),
                    font=("Georgia", 26, "bold"),
                    text_color=self.theme_color,
                )
        else:
            self.brand_image = None
            self.brand_label = ctk.CTkLabel(
                brand_frame,
                text=self.business_name.upper(),
                font=("Georgia", 26, "bold"),
                text_color=self.theme_color,
            )
        self.brand_label.pack(pady=(20, 30))

        self.add_section("SALES & CRM")
        self.add_nav("POS Terminal", self.open_pos, "#2ecc71")
        self.add_nav("Debtors Ledger", self.show_debtors, "#f39c12")
        self.add_nav("Loyalty Members", self.manage_customers, None)
        self.add_nav("Marketing Queue", self.show_marketing_queue, None)

        self.add_section("STOCK & AI")
        self.add_nav("Inventory Grid", self.refresh_inventory, None)
        if self.role in {"admin", "user"}:
            self.add_nav("Buy / Add Stock", self.add_stock_ui, "#3498db")
            self.add_nav("Purchase Orders", self.manage_purchase_orders_ui, None)
            self.add_nav("Inventory Transfers", self.manage_inventory_transfers_ui, None)
            self.add_nav("Supplier Marketplace", self.open_supplier_marketplace, None)
            self.add_nav("AI Forecasting", self.run_ai_forecast, "#9b59b6")
            self.add_nav("Branch Overview", self.show_branch_overview, None)

        self.add_section("FINANCIALS")
        if self.role in {"admin", "user"}:
            self.add_nav("Log Expense", self.add_expense_ui, "#e74c3c")
        if self.role == "admin":
            self.add_nav("Executive Report", self.show_financials, "#16a085")
            self.add_nav("Revenue Analytics", self.show_advanced_analytics, None)
            self.add_nav("Tax Ready PDF", self.export_tax_pdf, None)
            self.add_nav("Owner Feed", self.show_owner_feed, None)

        if self.role == "admin":
            self.add_section("ADMIN")
            self.add_nav("Cloud Security", self.manage_cloud_security_ui, None)
            self.add_nav("Cloud KPI", self.show_cloud_exec_dashboard, None)
            self.add_nav("Sync Monitor", self.show_sync_monitor, None)
            self.add_nav("Branches", self.manage_branches_ui, None)
            self.add_nav("Audit Trail", self.show_audit_logs, None)
            self.add_nav("White Label", self.manage_branding_ui, None)
            self.add_nav("Staff Access", self.manage_users_ui, None)
            self.add_nav("Bulk Import", self.bulk_import, None)
            self.add_nav("Bulk Export", self.bulk_export, None)
            self.add_nav("Hard Reset", self.hard_reset_ui, "#5a1b1b")

        self.add_nav("Logout & Backup", self.logout, "#c0392b")
        
        # Emergency force logout button (hidden unless needed)
        self.emergency_logout_btn = ctk.CTkButton(
            self.sidebar,
            text="🚨 Force Logout",
            command=self.emergency_logout,
            fg_color="#e74c3c",
            hover_color="#c0392b",
            height=32,
            text_color="white",
            font=("Arial", 10, "bold")
        )
        # Initially hide emergency button
        # self.emergency_logout_btn.pack(fill="x", padx=18, pady=2)

    def build_workspace(self):
        if self.work is not None:
            self.work.destroy()

        self.work = ctk.CTkFrame(self, fg_color="transparent")
        self.work.grid(row=0, column=1, padx=28, pady=28, sticky="nsew")
        self.work.grid_columnconfigure(0, weight=1)
        self.work.grid_rowconfigure(1, weight=1)

        top_bar = ctk.CTkFrame(self.work, fg_color="transparent")
        top_bar.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        top_bar.grid_columnconfigure(0, weight=1)

        ctk.CTkEntry(
            top_bar,
            textvariable=self.search_var,
            placeholder_text="Search stock by name or barcode...",
            width=700,
            height=48,
            border_color=self.theme_color,
            fg_color="#1a1a1a",
        ).grid(row=0, column=0, sticky="w")

        branch_names = self.get_branch_names(include_all=True)
        if not self.branch_var.get():
            self.branch_var.set(branch_names[0] if branch_names else "Main Branch")
        self.branch_selector = ctk.CTkOptionMenu(
            top_bar,
            values=branch_names,
            variable=self.branch_var,
            command=lambda _value: self.refresh_inventory(),
            fg_color="#1a1a1a",
            button_color=self.theme_color,
            button_hover_color=self.theme_color,
            width=240,
        )
        self.branch_selector.grid(row=0, column=1, padx=(18, 0), sticky="e")

        self.table_container = ctk.CTkFrame(
            self.work,
            fg_color="#161616",
            corner_radius=15,
            border_width=1,
            border_color="#2c3e50",
        )
        self.table_container.grid(row=1, column=0, sticky="nsew")

        self.canvas = Canvas(self.table_container, bg="#161616", highlightthickness=0)
        self.v_scroll = Scrollbar(self.table_container, orient="vertical", command=self.canvas.yview, width=18)
        self.h_scroll = Scrollbar(self.table_container, orient="horizontal", command=self.canvas.xview)
        self.scrollable_frame = ctk.CTkFrame(self.canvas, fg_color="transparent")
        self.scrollable_frame.bind(
            "<Configure>",
            lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        self.canvas.configure(xscrollcommand=self.h_scroll.set, yscrollcommand=self.v_scroll.set)

        self.v_scroll.pack(side="right", fill="y")
        self.h_scroll.pack(side="bottom", fill="x")
        self.canvas.pack(side="left", fill="both", expand=True)

    def close_all_popups(self):
        """Close any open popup windows to prevent background issues"""
        if not hasattr(self, 'current_windows'):
            return
            
        for window in self.current_windows[:]:
            try:
                if window and hasattr(window, 'winfo_exists') and window.winfo_exists():
                    window.destroy()
            except Exception as e:
                # Silently ignore errors during cleanup
                pass
        self.current_windows.clear()

    def switch_view(self, view_type, original_command):
        """Switch between different views smoothly without popups"""
        self.build_workspace(view_type)

    def refresh_workspace_view(self):
        """Refresh the current workspace view"""
        self.build_workspace(self.current_view)

    def refresh_branch_selector(self):
        if self.branch_selector is None:
            return
        names = self.get_branch_names(include_all=True)
        self.branch_selector.configure(values=names)
        if self.branch_var.get() not in names:
            self.branch_var.set(names[0])

    def get_selected_branch_id(self, allow_all=False):
        branch_name = self.branch_var.get().strip()
        if branch_name == "All Branches":
            if allow_all:
                return None
            messagebox.showerror("Branch Required", "Select a specific branch for this action.")
            return None
        row = self.run_query("SELECT id FROM branches WHERE name=?", (branch_name,))
        if row:
            return row[0][0]
        messagebox.showerror("Branch Error", "Selected branch was not found.")

    def get_branch_names(self, include_all=False):
        branches = self.run_query(
            "SELECT name FROM branches WHERE is_active=1 ORDER BY id"
        )
        names = [row[0] for row in branches] or ["Main Branch"]
        return ["All Branches"] + names if include_all else names

    def create_alert(self, message, severity="INFO", branch_id=None):
        self.run_query(
            "INSERT INTO audit_logs (actor_username, action, table_name, record_id, old_value, new_value, reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                self.current_user,
                action,
                table_name,
                str(record_id or ""),
                json_dump(old_value) if old_value is not None else None,
                json_dump(new_value) if new_value is not None else None,
                reason or None,
                now_str(),
            ),
        )

    def get_warehouse_rows(self, include_transit=True):
        query = (
            "SELECT id, name, location_type, COALESCE(linked_branch_id, 0) "
            "FROM warehouses"
        )
        params = []
        if not include_transit:
            query += " WHERE location_type <> 'TRANSIT'"
        query += " ORDER BY id"
        return self.run_query(query, tuple(params))

    def get_transit_warehouse_id(self):
        row = self.run_query(
            "SELECT id FROM warehouses WHERE location_type='TRANSIT' ORDER BY id LIMIT 1"
        )
        return row[0][0] if row else None

    def get_warehouse_name_map(self, include_transit=True):
        return {row[1]: row[0] for row in self.get_warehouse_rows(include_transit=include_transit)}

    def get_warehouse_display_names(self, include_transit=True):
        return [row[1] for row in self.get_warehouse_rows(include_transit=include_transit)]

    def get_inventory_rows(self, search_text=""):
        like = f"%{search_text}%"
        branch_id = self.get_selected_branch_id(allow_all=True)
        if branch_id is None:
            return self.run_query(
                "SELECT id, COALESCE(barcode, ''), COALESCE(name, ''), COALESCE(category, ''), "
                "COALESCE(quantity, 0), COALESCE(cost_price, 0), COALESCE(retail_price, COALESCE(price, 0)) "
                "FROM products "
                "WHERE COALESCE(name, '') LIKE ? OR COALESCE(barcode, '') LIKE ? OR COALESCE(category, '') LIKE ? "
                "ORDER BY COALESCE(quantity, 0) ASC, name ASC",
                (like, like, like),
            )
        return self.run_query(
            "SELECT p.id, COALESCE(p.barcode, ''), COALESCE(p.name, ''), COALESCE(p.category, ''), "
            "COALESCE(il.quantity, 0), COALESCE(p.cost_price, 0), COALESCE(p.retail_price, COALESCE(p.price, 0)) "
            "FROM products p "
            "LEFT JOIN inventory_levels il ON il.product_id = p.id AND il.branch_id = ? "
            "WHERE COALESCE(p.name, '') LIKE ? OR COALESCE(p.barcode, '') LIKE ? OR COALESCE(p.category, '') LIKE ? "
            "ORDER BY COALESCE(il.quantity, 0) ASC, p.name ASC",
            (branch_id, like, like, like),
        )

    def render_inventory_rows(self, rows):
        for widget in self.scrollable_frame.winfo_children():
            widget.destroy()

        header = ctk.CTkFrame(self.scrollable_frame, fg_color=self.theme_color, corner_radius=0, height=46)
        header.pack(fill="x", pady=(0, 3))
        for label in self.table_headers:
            ctk.CTkLabel(
                header,
                text=label,
                width=170,
                height=46,
                text_color="black",
                font=("Arial", 12, "bold"),
            ).pack(side="left", padx=1)

        for _product_id, barcode, name, category, quantity, cost_price, retail_price in rows:
            qty_int = int(quantity or 0)
            is_low = qty_int <= 5
            row = ctk.CTkFrame(
                self.scrollable_frame,
                fg_color="#2c1010" if is_low else "#1e1e1e",
                height=42,
            )
            row.pack(fill="x", pady=1)
            values = [
                barcode,
                name,
                category,
                qty_int,
                f"{float(cost_price or 0):,.2f}",
                f"{float(retail_price or 0):,.2f}",
            ]
            for value in values:
                ctk.CTkLabel(
                    row,
                    text=str(value),
                    width=170,
                    height=42,
                    text_color="#ff7675" if is_low else "#ecf0f1",
                ).pack(side="left", padx=1)

    def refresh_inventory(self):
        self.render_inventory_rows(self.get_inventory_rows(self.search_var.get().strip()))

    def search_inventory(self, *_args):
        self.refresh_inventory()

    def get_debtors(self):
        """Get all debtors with outstanding balances"""
        return self.run_query(
            "SELECT DISTINCT c.name, c.phone, c.email, "
            "COALESCE(SUM(s.total_revenue), 0) - COALESCE(SUM(dp.amount), 0) as outstanding "
            "FROM customers c "
            "JOIN sales s ON c.id = s.customer_id "
            "LEFT JOIN debt_payments dp ON c.name = dp.customer_name "
            "WHERE s.payment_type = 'CREDIT' "
            "GROUP BY c.id, c.name, c.phone, c.email "
            "HAVING outstanding > 0 "
            "ORDER BY outstanding DESC"
        )

    def ensure_inventory_row(self, conn, product_id, branch_id):
        conn.execute(
            "INSERT OR IGNORE INTO inventory_levels (product_id, branch_id, quantity) VALUES (?, ?, 0)",
            (product_id, branch_id),
        )

    def adjust_inventory(self, conn, product_id, branch_id, delta):
        self.ensure_inventory_row(conn, product_id, branch_id)
        conn.execute(
            "UPDATE inventory_levels SET quantity = quantity + ? WHERE product_id=? AND branch_id=?",
            (int(delta), product_id, branch_id),
        )
        sync_product_total(conn, product_id)

    def upsert_customer(self, conn, name, phone, email=""):
        clean_name = name.strip() if name else ""
        clean_phone = phone.strip() if phone else ""
        clean_email = email.strip() if email else ""
        row = None
        if clean_phone:
            row = conn.execute(
                "SELECT id, COALESCE(name, ''), COALESCE(points, 0) FROM customers WHERE phone=?",
                (clean_phone,),
            ).fetchone()
        if row is None and clean_name:
            row = conn.execute(
                "SELECT id, COALESCE(name, ''), COALESCE(points, 0) FROM customers WHERE name=? ORDER BY id LIMIT 1",
                (clean_name,),
            ).fetchone()
        if row:
            customer_id, existing_name, points = row
            conn.execute(
                "UPDATE customers SET name=?, phone=COALESCE(NULLIF(?, ''), phone), "
                "email=COALESCE(NULLIF(?, ''), email) WHERE id=?",
                (clean_name or existing_name, clean_phone, clean_email, customer_id),
            )
            return customer_id, clean_name or existing_name, int(points or 0)

        if not clean_name and not clean_phone:
            return None, "", 0

        conn.execute(
            "INSERT INTO customers (name, phone, email, points, total_spent, registration_date, last_visit) "
            "VALUES (?, ?, ?, 0, 0, ?, ?)",
            (clean_name or "Customer", clean_phone or None, clean_email or None, today_str(), today_str()),
        )
        customer_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        return customer_id, clean_name or "Customer", 0

    def upsert_product(self, conn, barcode, name, category, cost_price, retail_price, supplier_id=0):
        existing = conn.execute(
            "SELECT id FROM products WHERE barcode=?",
            (barcode,),
        ).fetchone()
        if existing:
            product_id = existing[0]
            conn.execute(
                "UPDATE products SET name=?, category=?, cost_price=?, retail_price=?, price=?, supplier_id=? WHERE id=?",
                (name, category, cost_price, retail_price, retail_price, supplier_id, product_id),
            )
            return product_id

        conn.execute(
            "INSERT INTO products (barcode, name, category, quantity, price, cost_price, retail_price, supplier_id) "
            "VALUES (?, ?, ?, 0, ?, ?, ?, ?)",
            (barcode, name, category, retail_price, cost_price, retail_price, supplier_id),
        )
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def get_best_supplier_quote(self, product_name):
        if not product_name.strip():
            return None
        rows = self.run_query(
            "SELECT s.name, q.unit_price, q.featured "
            "FROM supplier_quotes q "
            "LEFT JOIN suppliers s ON s.id = q.supplier_id "
            "WHERE LOWER(q.product_name) = LOWER(?) "
            "ORDER BY q.unit_price ASC, q.featured DESC",
            (product_name.strip(),),
        )
        return rows[0] if rows else None

    def open_pos(self):
        branch_id = self.get_selected_branch_id()
        if branch_id is None:
            return

        win = ctk.CTkToplevel(self)
        win.title("Smart POS Terminal")
        win.geometry("520x720")
        win.grab_set()

        ctk.CTkLabel(win, text=f"Branch: {self.branch_var.get()}", text_color=self.theme_color).pack(pady=(18, 5))
        ctk.CTkLabel(win, text="Customer Name (required for credit)").pack(pady=(12, 4))
        name_entry = ctk.CTkEntry(win, width=380)
        name_entry.pack()

        ctk.CTkLabel(win, text="Customer Phone (for loyalty / debt tracking)").pack(pady=(12, 4))
        phone_entry = ctk.CTkEntry(win, width=380)
        phone_entry.pack()

        ctk.CTkLabel(win, text="Customer Email (optional)").pack(pady=(12, 4))
        email_entry = ctk.CTkEntry(win, width=380)
        email_entry.pack()

        ctk.CTkLabel(win, text="Scan / Enter Barcode").pack(pady=(12, 4))
        barcode_entry = ctk.CTkEntry(win, width=380, height=50, border_color=self.theme_color)
        barcode_entry.pack()
        barcode_entry.focus_set()

        customer_state = ctk.StringVar(value="Walk-in sale")
        ctk.CTkLabel(win, textvariable=customer_state, text_color="#bdc3c7").pack(pady=(10, 4))

        ctk.CTkLabel(win, text="Redeem Points (1 point = $0.10)").pack(pady=(10, 4))
        redeem_entry = ctk.CTkEntry(win, width=160)
        redeem_entry.insert(0, "0")
        redeem_entry.pack()

        ctk.CTkLabel(win, text="Payment Method").pack(pady=(12, 4))
        payment_button = ctk.CTkSegmentedButton(win, values=SALE_PAYMENT_METHODS, selected_color=self.theme_color)
        payment_button.set("CASH")
        payment_button.pack(pady=(4, 16), padx=24, fill="x")

        def refresh_customer_state(*_args):
            phone = phone_entry.get().strip()
            if not phone:
                customer_state.set("Walk-in sale")
                return
            rows = self.run_query(
                "SELECT COALESCE(name, 'Customer'), COALESCE(points, 0), COALESCE(total_spent, 0) FROM customers WHERE phone=?",
                (phone,),
            )
            if rows:
                name, points, spent = rows[0]
                customer_state.set(f"{name} | Points: {int(points)} | Spent: {float(spent):,.2f}")
            else:
                customer_state.set("New loyalty profile will be created on sale")

        phone_entry.bind("<KeyRelease>", refresh_customer_state)

        def process_sale(_event=None):
            barcode = barcode_entry.get().strip()
            payment_type = payment_button.get()
            customer_name = name_entry.get().strip()
            phone = phone_entry.get().strip()
            email = email_entry.get().strip()

            if not barcode:
                messagebox.showerror("POS Error", "Barcode is required.")
                return
            if payment_type == "CREDIT" and not customer_name:
                messagebox.showerror("POS Error", "Customer name is required for credit sales.")
                return

            with get_connection() as conn:
                product = conn.execute(
                    "SELECT p.id, p.name, COALESCE(il.quantity, 0), COALESCE(p.retail_price, COALESCE(p.price, 0)), COALESCE(p.cost_price, 0) "
                    "FROM products p "
                    "LEFT JOIN inventory_levels il ON il.product_id=p.id AND il.branch_id=? "
                    "WHERE p.barcode=?",
                    (branch_id, barcode),
                ).fetchone()
                if not product:
                    messagebox.showerror("Stock Error", "Barcode not found.")
                    return

                product_id, product_name, quantity, retail_price, cost_price = product
                if int(quantity or 0) <= 0:
                    messagebox.showerror("Stock Error", "This item is out of stock in the selected branch.")
                    return

                customer_id = None
                available_points = 0
                resolved_customer_name = customer_name or "Walk-in"
                if customer_name or phone or email:
                    customer_id, resolved_customer_name, available_points = self.upsert_customer(
                        conn, customer_name or resolved_customer_name, phone, email
                    )

                try:
                    redeem_points = int(redeem_entry.get().strip() or "0")
                except ValueError:
                    messagebox.showerror("Loyalty Error", "Redeem points must be a whole number.")
                    return

                if redeem_points < 0:
                    messagebox.showerror("Loyalty Error", "Redeem points cannot be negative.")
                    return
                if redeem_points > 0 and customer_id is None:
                    messagebox.showerror("Loyalty Error", "A registered customer is required to redeem points.")
                    return
                if redeem_points > available_points:
                    messagebox.showerror("Loyalty Error", "Customer does not have enough points.")
                    return

                discount = min(redeem_points * POINT_REDEMPTION_VALUE, float(retail_price or 0))
                total_revenue = max(float(retail_price or 0) - discount, 0.0)
                points_earned = int(total_revenue // 10) * POINTS_PER_TEN_DOLLARS

                self.adjust_inventory(conn, product_id, branch_id, -1)
                sale_cursor = conn.execute(
                    "INSERT INTO sales (product_id, customer_id, branch_id, qty_sold, total_revenue, total_cost, payment_type, customer_name, sale_date) "
                    "VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)",
                    (
                        product_id,
                        customer_id,
                        branch_id,
                        total_revenue,
                        float(cost_price or 0),
                        payment_type,
                        resolved_customer_name,
                        now_str(),
                    ),
                )

                if customer_id is not None:
                    conn.execute(
                        "UPDATE customers SET name=?, email=COALESCE(NULLIF(?, ''), email), "
                        "points=COALESCE(points, 0) - ? + ?, total_spent=COALESCE(total_spent, 0) + ?, "
                        "last_visit=? WHERE id=?",
                        (
                            resolved_customer_name,
                            email,
                            redeem_points,
                            points_earned,
                            total_revenue,
                            today_str(),
                            customer_id,
                        ),
                    )

                remaining_qty = conn.execute(
                    "SELECT COALESCE(quantity, 0) FROM inventory_levels WHERE product_id=? AND branch_id=?",
                    (product_id, branch_id),
                ).fetchone()[0]
                sale_id = sale_cursor.lastrowid
                sync_payload = {
                    "product_id": product_id,
                    "barcode": barcode,
                    "customer_name": resolved_customer_name,
                    "qty_sold": 1,
                    "total_revenue": total_revenue,
                    "total_cost": float(cost_price or 0),
                    "payment_type": payment_type,
                    "sale_date": now_str(),
                    "branch_id": branch_id,
                }
                conn.commit()

            if remaining_qty <= 5:
                self.create_alert(
                    f"Low stock: {product_name} is down to {remaining_qty} units in {self.branch_var.get()}",
                    severity="WARN",
                    branch_id=branch_id,
                )
            if payment_type == "CREDIT":
                self.create_alert(
                    f"New credit sale recorded for {resolved_customer_name}: {total_revenue:,.2f}",
                    severity="INFO",
                    branch_id=branch_id,
                )
            self.log_audit(
                "CREATE_SALE",
                "sales",
                new_value=sync_payload,
                record_id=sale_id,
                reason=f"Payment type: {payment_type}",
            )

            messagebox.showinfo(
                "Sale Complete",
                f"Sold: {product_name}\nPayment: {payment_type}\nNet Sale: {total_revenue:,.2f}\nPoints Earned: {points_earned}",
            )
            self.sync_cloud_event("sale", sync_payload)
            win.destroy()
            self.refresh_inventory()

        barcode_entry.bind("<Return>", process_sale)
        ctk.CTkButton(
            win,
            text="EXECUTE SALE",
            command=process_sale,
            fg_color="#2ecc71",
            text_color="black",
            height=56,
            font=("Arial", 14, "bold"),
        ).pack(pady=24)

    def open_pos_sale_dialog(self, barcode, customer_name, phone, email, payment_type):
        """Process a sale from the POS view"""
        branch_id = self.get_selected_branch_id()
        if branch_id is None:
            return
        if not barcode:
            messagebox.showerror("POS Error", "Please enter a barcode.")
            return
        if payment_type == "CREDIT" and not customer_name:
            messagebox.showerror("POS Error", "Customer name is required for credit sales.")
            return
        with get_connection() as conn:
            product = conn.execute(
                "SELECT id, name, cost_price, retail_price FROM products WHERE barcode=?",
                (barcode,),
            ).fetchone()
            if not product:
                messagebox.showerror("POS Error", f"Barcode not found: {barcode}")
                return
            product_id, product_name, cost_price, retail_price = product
            available = conn.execute(
                "SELECT COALESCE(quantity, 0) FROM inventory_levels WHERE product_id=? AND branch_id=?",
                (product_id, branch_id),
            ).fetchone()
            available_qty = int(available[0] if available else 0)
            if available_qty < 1:
                messagebox.showerror("POS Error", f"No stock available for {product_name}.")
                return
            customer_id, resolved_name, points = self.upsert_customer(conn, customer_name, phone, email)
            self.adjust_inventory(conn, product_id, branch_id, -1)
            sale_payload = {
                "product_id": product_id,
                "barcode": barcode,
                "customer_id": customer_id,
                "branch_id": branch_id,
                "qty_sold": 1,
                "total_revenue": float(retail_price or 0),
                "total_cost": float(cost_price or 0),
                "payment_type": payment_type,
                "customer_name": resolved_name or customer_name,
                "sale_date": now_str(),
            }
            conn.execute(
                "INSERT INTO sales (product_id, customer_id, branch_id, qty_sold, total_revenue, total_cost, "
                "payment_type, customer_name, sale_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    product_id, customer_id, branch_id, 1,
                    sale_payload["total_revenue"], sale_payload["total_cost"],
                    payment_type, sale_payload["customer_name"], sale_payload["sale_date"],
                ),
            )
            if customer_id:
                earned_points = int(sale_payload["total_revenue"] // 10) * POINTS_PER_TEN_DOLLARS
                if earned_points > 0:
                    conn.execute(
                        "UPDATE customers SET points=points+?, total_spent=total_spent+?, last_visit=? WHERE id=?",
                        (earned_points, sale_payload["total_revenue"], today_str(), customer_id),
                    )
            conn.commit()
        self.log_audit("SALE", "sales", new_value=sale_payload)
        self.sync_cloud_event("sale", sale_payload)
        messagebox.showinfo("Sale", f"Sale recorded: {product_name}\nPayment: {payment_type}\nRevenue: {float(retail_price or 0):,.2f}")
        self.refresh_inventory()


        branch_id = self.get_selected_branch_id(allow_all=True)
        sales_query = (
            "SELECT COALESCE(NULLIF(customer_name, ''), 'Unknown Customer'), "
            "SUM(total_revenue), COUNT(*) "
            "FROM sales WHERE payment_type='CREDIT'"
        )
        pay_query = (
            "SELECT COALESCE(NULLIF(customer_name, ''), 'Unknown Customer'), SUM(amount) "
            "FROM debt_payments WHERE 1=1"
        )
        params_sales = []
        params_pay = []
        if branch_id is not None:
            sales_query += " AND branch_id=?"
            pay_query += " AND branch_id=?"
            params_sales.append(branch_id)
            params_pay.append(branch_id)
        sales_query += " GROUP BY COALESCE(NULLIF(customer_name, ''), 'Unknown Customer')"
        pay_query += " GROUP BY COALESCE(NULLIF(customer_name, ''), 'Unknown Customer')"

        sales_rows = self.run_query(sales_query, tuple(params_sales))
        pay_rows = self.run_query(pay_query, tuple(params_pay))
        payments = {name: float(amount or 0) for name, amount in pay_rows}
        debtors = []
        for customer_name, credit_total, sale_count in sales_rows:
            paid_total = payments.get(customer_name, 0.0)
            outstanding = float(credit_total or 0) - paid_total
            if outstanding > 0.009:
                debtors.append(
                    (
                        customer_name,
                        float(credit_total or 0),
                        paid_total,
                        outstanding,
                        int(sale_count or 0),
                    )
                )
        debtors.sort(key=lambda row: row[3], reverse=True)
        return debtors

    def show_debtors(self):
        win = ctk.CTkToplevel(self)
        win.title("Accounts Receivable - Debtors Ledger")
        win.geometry("820x560")

        debtors = self.get_debtor_rows()
        total_outstanding = sum(row[3] for row in debtors)

        ctk.CTkLabel(
            win,
            text="Outstanding Credit Balances",
            font=("Arial", 18, "bold"),
            text_color="#f39c12",
        ).pack(pady=(18, 8))
        ctk.CTkLabel(
            win,
            text=f"Total Accounts Receivable: {total_outstanding:,.2f}",
            font=("Arial", 14, "bold"),
            text_color="#ecf0f1",
        ).pack()

        frame = ctk.CTkScrollableFrame(win, width=760, height=420, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=20, pady=18)

        if not debtors:
            ctk.CTkLabel(frame, text="No outstanding debtors found.").pack(pady=60)
            return

        for customer_name, credit_total, paid_total, outstanding, sale_count in debtors:
            row = ctk.CTkFrame(frame, fg_color="#2c3e50", height=60)
            row.pack(fill="x", pady=4, padx=4)
            left = ctk.CTkFrame(row, fg_color="transparent")
            left.pack(side="left", padx=12)
            right = ctk.CTkFrame(row, fg_color="transparent")
            right.pack(side="right", padx=12)
            ctk.CTkLabel(left, text=customer_name, font=("Arial", 13, "bold")).pack(anchor="w")
            ctk.CTkLabel(
                left,
                text=f"Credit Sales: {credit_total:,.2f} | Paid: {paid_total:,.2f} | Sales: {sale_count}",
                text_color="#bdc3c7",
            ).pack(anchor="w")
            ctk.CTkLabel(
                right,
                text=f"Owed: {outstanding:,.2f}",
                text_color="#e74c3c",
                font=("Arial", 13, "bold"),
            ).pack(side="left", padx=(0, 12))
            ctk.CTkButton(
                right,
                text="Clear Debt",
                width=120,
                command=lambda name=customer_name, amt=outstanding: self.open_settle_debt(name, amt, win),
                fg_color="#2ecc71",
                text_color="black",
            ).pack(side="left")

    def show_audit_logs(self):
        win = ctk.CTkToplevel(self)
        win.title("Audit Trail")
        win.geometry("980x620")

        frame = ctk.CTkScrollableFrame(win, width=940, height=560, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=20, pady=20)

        rows = self.run_query(
            "SELECT created_at, actor_username, action, table_name, COALESCE(record_id, ''), "
            "COALESCE(reason, ''), COALESCE(old_value, ''), COALESCE(new_value, '') "
            "FROM audit_logs ORDER BY id DESC LIMIT 200"
        )
        if not rows:
            ctk.CTkLabel(frame, text="No audit records yet.").pack(pady=60)
            return

        for created_at, actor, action, table_name, record_id, reason, old_value, new_value in rows:
            row = ctk.CTkFrame(frame, fg_color="#202020")
            row.pack(fill="x", pady=4, padx=4)
            ctk.CTkLabel(
                row,
                text=f"{created_at} | {actor} | {action} | {table_name} | {record_id}",
                font=("Arial", 12, "bold"),
                text_color=self.theme_color,
            ).pack(anchor="w", padx=12, pady=(10, 2))
            if reason:
                ctk.CTkLabel(row, text=f"Reason: {reason}", text_color="#bdc3c7").pack(anchor="w", padx=12)
            if old_value:
                ctk.CTkLabel(row, text=f"Old: {old_value}", wraplength=900, justify="left").pack(anchor="w", padx=12)
            if new_value:
                ctk.CTkLabel(row, text=f"New: {new_value}", wraplength=900, justify="left").pack(anchor="w", padx=12, pady=(0, 10))

    def manage_inventory_transfers_ui(self):
        win = ctk.CTkToplevel(self)
        win.title("Inventory Transfers")
        win.geometry("980x720")

        create_frame = ctk.CTkFrame(win, fg_color="#151515")
        create_frame.pack(fill="x", padx=20, pady=20)
        ctk.CTkLabel(create_frame, text="Create Transfer", font=("Arial", 15, "bold"), text_color=self.theme_color).pack(anchor="w", padx=14, pady=(12, 8))

        barcode_entry = ctk.CTkEntry(create_frame, placeholder_text="Product Barcode", width=180)
        qty_entry = ctk.CTkEntry(create_frame, placeholder_text="Quantity", width=120)
        note_entry = ctk.CTkEntry(create_frame, placeholder_text="Transfer note", width=260)
        warehouse_names = self.get_warehouse_display_names(include_transit=False)
        from_box = ctk.CTkOptionMenu(create_frame, values=warehouse_names, width=180)
        to_box = ctk.CTkOptionMenu(create_frame, values=warehouse_names, width=180)
        if warehouse_names:
            from_box.set(warehouse_names[0])
            to_box.set(warehouse_names[0])
        barcode_entry.pack(side="left", padx=12, pady=12)
        qty_entry.pack(side="left", padx=12, pady=12)
        from_box.pack(side="left", padx=12, pady=12)
        to_box.pack(side="left", padx=12, pady=12)
        note_entry.pack(side="left", padx=12, pady=12)

        list_frame = ctk.CTkScrollableFrame(win, width=940, height=520, fg_color="#1a1a1a")
        list_frame.pack(fill="both", expand=True, padx=20, pady=(0, 20))

        def refresh_transfers():
            for widget in list_frame.winfo_children():
                widget.destroy()
            rows = self.run_query(
                "SELECT t.id, p.name, COALESCE(p.barcode, ''), t.quantity, fw.name, tw.name, t.status, "
                "COALESCE(t.created_by, ''), COALESCE(t.shipped_by, ''), COALESCE(t.received_by, ''), COALESCE(t.note, '') "
                "FROM inventory_transfers t "
                "LEFT JOIN products p ON p.id = t.product_id "
                "LEFT JOIN warehouses fw ON fw.id = t.from_warehouse_id "
                "LEFT JOIN warehouses tw ON tw.id = t.to_warehouse_id "
                "ORDER BY t.created_at DESC"
            )
            if not rows:
                ctk.CTkLabel(list_frame, text="No transfers created yet.").pack(pady=60)
                return
            for transfer_id, product_name, barcode, quantity, from_name, to_name, status, created_by, shipped_by, received_by, note in rows:
                row = ctk.CTkFrame(list_frame, fg_color="#202020")
                row.pack(fill="x", pady=4, padx=4)
                ctk.CTkLabel(
                    row,
                    text=f"{product_name or barcode} | Qty: {quantity} | {from_name} -> {to_name} | {status}",
                    font=("Arial", 12, "bold"),
                ).pack(anchor="w", padx=12, pady=(10, 2))
                ctk.CTkLabel(
                    row,
                    text=f"Created: {created_by or '-'} | Shipped: {shipped_by or '-'} | Received: {received_by or '-'} | Note: {note or '-'}",
                    text_color="#bdc3c7",
                ).pack(anchor="w", padx=12, pady=(0, 8))
                action_bar = ctk.CTkFrame(row, fg_color="transparent")
                action_bar.pack(anchor="w", padx=12, pady=(0, 10))
                if status == "PENDING":
                    ctk.CTkButton(
                        action_bar,
                        text="Ship",
                        width=90,
                        command=lambda tid=transfer_id: ship_transfer(tid),
                        fg_color="#3498db",
                    ).pack(side="left", padx=(0, 10))
                if status == "SHIPPED":
                    ctk.CTkButton(
                        action_bar,
                        text="Receive",
                        width=90,
                        command=lambda tid=transfer_id: receive_transfer(tid),
                        fg_color="#2ecc71",
                        text_color="black",
                    ).pack(side="left", padx=(0, 10))

        def create_transfer():
            warehouse_map = self.get_warehouse_name_map(include_transit=False)
            try:
                quantity = int(qty_entry.get().strip())
            except ValueError:
                messagebox.showerror("Transfer Error", "Quantity must be a whole number.")
                return
            barcode = barcode_entry.get().strip()
            from_id = warehouse_map.get(from_box.get())
            to_id = warehouse_map.get(to_box.get())
            if not barcode or quantity <= 0 or from_id is None or to_id is None:
                messagebox.showerror("Transfer Error", "Complete all transfer fields correctly.")
                return
            if from_id == to_id:
                messagebox.showerror("Transfer Error", "Source and destination must be different.")
                return

            with get_connection() as conn:
                product = conn.execute(
                    "SELECT id, name FROM products WHERE barcode=?",
                    (barcode,),
                ).fetchone()
                if not product:
                    messagebox.showerror("Transfer Error", "Barcode not found.")
                    return
                product_id, product_name = product
                available_qty = conn.execute(
                    "SELECT COALESCE(quantity, 0) FROM inventory_levels WHERE product_id=? AND branch_id=?",
                    (product_id, from_id),
                ).fetchone()
                available_qty = int(available_qty[0] if available_qty else 0)
                if available_qty < quantity:
                    messagebox.showerror("Transfer Error", "Not enough stock in the source warehouse.")
                    return
                transfer_id = str(uuid4())
                conn.execute(
                    "INSERT INTO inventory_transfers (id, product_id, quantity, from_warehouse_id, to_warehouse_id, transit_warehouse_id, status, created_by, note, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?, ?, ?)",
                    (
                        transfer_id,
                        product_id,
                        quantity,
                        from_id,
                        to_id,
                        self.get_transit_warehouse_id(),
                        self.current_user,
                        note_entry.get().strip() or None,
                        now_str(),
                    ),
                )
                conn.commit()
            self.log_audit(
                "CREATE_TRANSFER",
                "inventory_transfers",
                old_value=None,
                new_value={"id": transfer_id, "barcode": barcode, "quantity": quantity, "from": from_box.get(), "to": to_box.get()},
                record_id=transfer_id,
                reason=note_entry.get().strip(),
            )
            self.create_alert(f"Transfer created for {barcode}: {quantity} units from {from_box.get()} to {to_box.get()}", branch_id=from_id)
            refresh_transfers()

        def ship_transfer(transfer_id):
            transit_id = self.get_transit_warehouse_id()
            with get_connection() as conn:
                row = conn.execute(
                    "SELECT product_id, quantity, from_warehouse_id, status FROM inventory_transfers WHERE id=?",
                    (transfer_id,),
                ).fetchone()
                if not row or row[3] != "PENDING":
                    return
                product_id, quantity, from_id, _status = row
                current_qty = conn.execute(
                    "SELECT COALESCE(quantity, 0) FROM inventory_levels WHERE product_id=? AND branch_id=?",
                    (product_id, from_id),
                ).fetchone()
                current_qty = int(current_qty[0] if current_qty else 0)
                if current_qty < quantity:
                    messagebox.showerror("Transfer Error", "Source warehouse no longer has enough stock.")
                    return
                self.adjust_inventory(conn, product_id, from_id, -int(quantity))
                self.adjust_inventory(conn, product_id, transit_id, int(quantity))
                conn.execute(
                    "UPDATE inventory_transfers SET status='SHIPPED', shipped_by=?, shipped_at=? WHERE id=?",
                    (self.current_user, now_str(), transfer_id),
                )
                conn.commit()
            self.log_audit("SHIP_TRANSFER", "inventory_transfers", record_id=transfer_id, new_value={"status": "SHIPPED"})
            refresh_transfers()
            self.refresh_inventory()

        def receive_transfer(transfer_id):
            transit_id = self.get_transit_warehouse_id()
            with get_connection() as conn:
                row = conn.execute(
                    "SELECT product_id, quantity, to_warehouse_id, status FROM inventory_transfers WHERE id=?",
                    (transfer_id,),
                ).fetchone()
                if not row or row[3] != "SHIPPED":
                    return
                product_id, quantity, to_id, _status = row
                transit_qty = conn.execute(
                    "SELECT COALESCE(quantity, 0) FROM inventory_levels WHERE product_id=? AND branch_id=?",
                    (product_id, transit_id),
                ).fetchone()
                transit_qty = int(transit_qty[0] if transit_qty else 0)
                if transit_qty < quantity:
                    messagebox.showerror("Transfer Error", "Transit warehouse does not hold enough stock to receive.")
                    return
                self.adjust_inventory(conn, product_id, transit_id, -int(quantity))
                self.adjust_inventory(conn, product_id, to_id, int(quantity))
                conn.execute(
                    "UPDATE inventory_transfers SET status='RECEIVED', received_by=?, received_at=? WHERE id=?",
                    (self.current_user, now_str(), transfer_id),
                )
                conn.commit()
            self.log_audit("RECEIVE_TRANSFER", "inventory_transfers", record_id=transfer_id, new_value={"status": "RECEIVED"})
            refresh_transfers()
            self.refresh_inventory()

        ctk.CTkButton(create_frame, text="Create Transfer", command=create_transfer).pack(side="left", padx=12, pady=12)
        refresh_transfers()

    def manage_purchase_orders_ui(self):
        win = ctk.CTkToplevel(self)
        win.title("Purchase Orders")
        win.geometry("980x720")

        top = ctk.CTkFrame(win, fg_color="#151515")
        top.pack(fill="x", padx=20, pady=20)
        ctk.CTkLabel(top, text="Purchase Order Draft", font=("Arial", 15, "bold"), text_color=self.theme_color).pack(anchor="w", padx=14, pady=(12, 8))

        barcode_entry = ctk.CTkEntry(top, placeholder_text="Barcode", width=140)
        name_entry = ctk.CTkEntry(top, placeholder_text="Product Name", width=180)
        category_entry = ctk.CTkEntry(top, placeholder_text="Category", width=120)
        supplier_entry = ctk.CTkEntry(top, placeholder_text="Supplier Name", width=180)
        qty_entry = ctk.CTkEntry(top, placeholder_text="Quantity", width=100)
        cost_entry = ctk.CTkEntry(top, placeholder_text="Unit Cost", width=100)
        note_entry = ctk.CTkEntry(top, placeholder_text="Notes", width=200)
        payment_button = ctk.CTkSegmentedButton(top, values=PURCHASE_PAYMENT_METHODS, selected_color=self.theme_color)
        payment_button.set("CREDIT BUY")
        for widget in [barcode_entry, name_entry, category_entry, supplier_entry, qty_entry, cost_entry, note_entry]:
            widget.pack(side="left", padx=8, pady=12)
        payment_button.pack(fill="x", padx=14, pady=(0, 12))

        list_frame = ctk.CTkScrollableFrame(win, width=940, height=520, fg_color="#1a1a1a")
        list_frame.pack(fill="both", expand=True, padx=20, pady=(0, 20))

        def draft_low_stock_orders():
            warehouse_id = self.get_selected_branch_id()
            if warehouse_id is None:
                return
            low_rows = self.get_inventory_rows("")
            created = 0
            with get_connection() as conn:
                for _pid, barcode, product_name, category, quantity, cost_price, _retail in low_rows:
                    if int(quantity or 0) > 5:
                        continue
                    existing = conn.execute(
                        "SELECT id FROM purchase_orders WHERE barcode=? AND warehouse_id=? AND status IN ('DRAFT', 'APPROVED')",
                        (barcode, warehouse_id),
                    ).fetchone()
                    if existing:
                        continue
                    supplier_name = ""
                    quote = self.get_best_supplier_quote(product_name)
                    unit_cost = float(cost_price or 0)
                    if quote:
                        supplier_name = quote[0]
                        unit_cost = float(quote[1] or unit_cost)
                    reorder_qty = max(10, 15 - int(quantity or 0))
                    conn.execute(
                        "INSERT INTO purchase_orders (barcode, product_name, category, supplier_name, quantity, unit_cost, total_cost, payment_type, warehouse_id, status, notes, created_by, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, 'CREDIT BUY', ?, 'DRAFT', ?, ?, ?)",
                        (
                            barcode,
                            product_name,
                            category,
                            supplier_name or None,
                            reorder_qty,
                            unit_cost,
                            reorder_qty * unit_cost,
                            warehouse_id,
                            "Auto draft from low stock detection",
                            self.current_user,
                            now_str(),
                        ),
                    )
                    created += 1
                conn.commit()
            if created:
                self.log_audit("GENERATE_PO_DRAFTS", "purchase_orders", new_value={"created": created}, reason="Low stock automation")
            refresh_purchase_orders()

        def create_purchase_order():
            warehouse_id = self.get_selected_branch_id()
            if warehouse_id is None:
                return
            try:
                quantity = int(qty_entry.get().strip())
                unit_cost = float(cost_entry.get().strip())
            except ValueError:
                messagebox.showerror("PO Error", "Quantity and unit cost must be numeric.")
                return
            barcode = barcode_entry.get().strip()
            product_name = name_entry.get().strip()
            if not barcode or not product_name or quantity <= 0:
                messagebox.showerror("PO Error", "Barcode, product name, and positive quantity are required.")
                return
            total_cost = quantity * unit_cost
            self.run_query(
                "INSERT INTO purchase_orders (barcode, product_name, category, supplier_name, quantity, unit_cost, total_cost, payment_type, warehouse_id, status, notes, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?, ?, ?)",
                (
                    barcode,
                    product_name,
                    category_entry.get().strip() or None,
                    supplier_entry.get().strip() or None,
                    quantity,
                    unit_cost,
                    total_cost,
                    payment_button.get(),
                    warehouse_id,
                    note_entry.get().strip() or None,
                    self.current_user,
                    now_str(),
                ),
            )
            self.log_audit("CREATE_PO", "purchase_orders", new_value={"barcode": barcode, "quantity": quantity, "supplier": supplier_entry.get().strip(), "status": "DRAFT"})
            refresh_purchase_orders()

        def approve_purchase_order(po_id):
            self.run_query(
                "UPDATE purchase_orders SET status='APPROVED', approved_by=?, approved_at=? WHERE id=? AND status='DRAFT'",
                (self.current_user, now_str(), po_id),
            )
            self.log_audit("APPROVE_PO", "purchase_orders", record_id=po_id, new_value={"status": "APPROVED"})
            refresh_purchase_orders()

        def receive_purchase_order(po_id):
            warehouse_id = self.get_selected_branch_id()
            if warehouse_id is None:
                return
            with get_connection() as conn:
                po = conn.execute(
                    "SELECT barcode, product_name, category, supplier_name, quantity, unit_cost, total_cost, payment_type, status, notes, warehouse_id "
                    "FROM purchase_orders WHERE id=?",
                    (po_id,),
                ).fetchone()
                if not po or po[8] not in ("APPROVED", "DRAFT"):
                    return
                barcode, product_name, category, supplier_name, quantity, unit_cost, total_cost, payment_type, status, notes, po_warehouse_id = po
                supplier_id = 0
                if supplier_name:
                    supplier_row = conn.execute("SELECT id FROM suppliers WHERE name=?", (supplier_name,)).fetchone()
                    if supplier_row:
                        supplier_id = supplier_row[0]
                    else:
                        conn.execute(
                            "INSERT INTO suppliers (name, contact, balance_owed, featured) VALUES (?, '', 0, 0)",
                            (supplier_name,),
                        )
                        supplier_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                retail_guess = float(unit_cost or 0) * 1.3
                product_id = self.upsert_product(conn, barcode, product_name, category or "", float(unit_cost or 0), retail_guess, supplier_id)
                self.adjust_inventory(conn, product_id, int(po_warehouse_id or warehouse_id), int(quantity or 0))
                conn.execute(
                    "INSERT INTO purchases (product_id, barcode, product_name, qty_added, unit_cost, total_cost, payment_type, supplier_name, notes, purchase_date, branch_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        product_id,
                        barcode,
                        product_name,
                        quantity,
                        unit_cost,
                        total_cost,
                        payment_type,
                        supplier_name,
                        notes,
                        now_str(),
                        int(po_warehouse_id or warehouse_id),
                    ),
                )
                if payment_type == "CREDIT BUY" and supplier_id:
                    conn.execute(
                        "UPDATE suppliers SET balance_owed = COALESCE(balance_owed, 0) + ? WHERE id=?",
                        (total_cost, supplier_id),
                    )
                conn.execute(
                    "UPDATE purchase_orders SET status='RECEIVED', received_by=?, received_at=? WHERE id=?",
                    (self.current_user, now_str(), po_id),
                )
                conn.commit()
            self.log_audit("RECEIVE_PO", "purchase_orders", record_id=po_id, new_value={"status": "RECEIVED"})
            refresh_purchase_orders()
            self.refresh_inventory()

        def refresh_purchase_orders():
            for widget in list_frame.winfo_children():
                widget.destroy()
            rows = self.run_query(
                "SELECT id, barcode, product_name, COALESCE(supplier_name, ''), quantity, unit_cost, total_cost, payment_type, status, COALESCE(created_by, ''), COALESCE(approved_by, ''), COALESCE(received_by, '') "
                "FROM purchase_orders ORDER BY id DESC"
            )
            if not rows:
                ctk.CTkLabel(list_frame, text="No purchase orders yet.").pack(pady=60)
                return
            for po_id, barcode, product_name, supplier_name, quantity, unit_cost, total_cost, payment_type, status, created_by, approved_by, received_by in rows:
                row = ctk.CTkFrame(list_frame, fg_color="#202020")
                row.pack(fill="x", pady=4, padx=4)
                ctk.CTkLabel(
                    row,
                    text=f"PO #{po_id} | {product_name} ({barcode}) | Qty: {quantity} | Supplier: {supplier_name or '-'} | Status: {status}",
                    font=("Arial", 12, "bold"),
                ).pack(anchor="w", padx=12, pady=(10, 2))
                ctk.CTkLabel(
                    row,
                    text=f"Unit Cost: {float(unit_cost or 0):,.2f} | Total: {float(total_cost or 0):,.2f} | Payment: {payment_type} | Created: {created_by or '-'} | Approved: {approved_by or '-'} | Received: {received_by or '-'}",
                    text_color="#bdc3c7",
                ).pack(anchor="w", padx=12)
                action_bar = ctk.CTkFrame(row, fg_color="transparent")
                action_bar.pack(anchor="w", padx=12, pady=(6, 10))
                if status == "DRAFT":
                    ctk.CTkButton(action_bar, text="Approve", width=90, command=lambda pid=po_id: approve_purchase_order(pid), fg_color="#3498db").pack(side="left", padx=(0, 10))
                if status in ("DRAFT", "APPROVED"):
                    ctk.CTkButton(action_bar, text="Receive", width=90, command=lambda pid=po_id: receive_purchase_order(pid), fg_color="#2ecc71", text_color="black").pack(side="left", padx=(0, 10))

        ctk.CTkButton(top, text="Create Draft PO", command=create_purchase_order).pack(side="left", padx=12, pady=12)
        ctk.CTkButton(top, text="Auto Draft Low Stock POs", command=draft_low_stock_orders).pack(side="left", padx=12, pady=12)
        refresh_purchase_orders()

    def add_stock_ui(self, initial_tab="Restock"):
        branch_id = self.get_selected_branch_id()
        if branch_id is None:
            return

        win = ctk.CTkToplevel(self)
        win.title("Stock Procurement")
        win.geometry("760x760")
        tabview = ctk.CTkTabview(win, width=720, height=680, segmented_button_selected_color=self.theme_color)
        tabview.pack(fill="both", expand=True, padx=18, pady=18)
        restock_tab = tabview.add("Restock")
        market_tab = tabview.add("Supplier Market")
        tabview.set(initial_tab)

        suggestion_text = ctk.StringVar(value="Cheapest supplier suggestion will appear here.")
        form_fields = {}
        field_defs = [
            ("barcode", "Barcode"),
            ("name", "Product Name"),
            ("category", "Category"),
            ("quantity", "Quantity Added"),
            ("cost_price", "Unit Cost"),
            ("retail_price", "Retail Price"),
            ("supplier_name", "Supplier Name"),
            ("notes", "Notes"),
        ]
        for key, label in field_defs:
            ctk.CTkLabel(restock_tab, text=label).pack(anchor="w", padx=16, pady=(10, 2))
            entry = ctk.CTkEntry(restock_tab, width=360)
            entry.pack(anchor="w", padx=16)
            form_fields[key] = entry

        ctk.CTkLabel(restock_tab, textvariable=suggestion_text, text_color="#bdc3c7").pack(
            anchor="w", padx=16, pady=(12, 4)
        )

        def update_supplier_hint(*_args):
            best_quote = self.get_best_supplier_quote(form_fields["name"].get().strip())
            if not best_quote:
                suggestion_text.set("No supplier quote found yet for this product.")
                return
            supplier_name, unit_price, featured = best_quote
            tag = "Featured" if int(featured or 0) else "Best Price"
            suggestion_text.set(f"{tag}: {supplier_name} at {float(unit_price):,.2f} per unit")

        form_fields["name"].bind("<KeyRelease>", update_supplier_hint)

        ctk.CTkLabel(restock_tab, text="Supplier Payment Method").pack(anchor="w", padx=16, pady=(14, 4))
        pay_button = ctk.CTkSegmentedButton(restock_tab, values=PURCHASE_PAYMENT_METHODS, selected_color=self.theme_color)
        pay_button.set("CASH")
        pay_button.pack(fill="x", padx=16)

        def save_procurement():
            barcode = form_fields["barcode"].get().strip()
            name = form_fields["name"].get().strip()
            category = form_fields["category"].get().strip()
            supplier_name = form_fields["supplier_name"].get().strip()
            notes = form_fields["notes"].get().strip()
            payment_type = pay_button.get()

            try:
                qty_added = int(form_fields["quantity"].get().strip())
                cost_price = float(form_fields["cost_price"].get().strip())
                retail_price = float(form_fields["retail_price"].get().strip())
            except ValueError:
                messagebox.showerror("Procurement Error", "Quantity, cost price, and retail price must be valid numbers.")
                return

            if not barcode or not name:
                messagebox.showerror("Procurement Error", "Barcode and product name are required.")
                return
            if qty_added <= 0:
                messagebox.showerror("Procurement Error", "Quantity added must be greater than zero.")
                return

            with get_connection() as conn:
                supplier_id = 0
                if supplier_name:
                    supplier_row = conn.execute(
                        "SELECT id FROM suppliers WHERE name=?",
                        (supplier_name,),
                    ).fetchone()
                    if supplier_row:
                        supplier_id = supplier_row[0]
                    else:
                        conn.execute(
                            "INSERT INTO suppliers (name, contact, balance_owed, featured) VALUES (?, '', 0, 0)",
                            (supplier_name,),
                        )
                        supplier_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                product_id = self.upsert_product(
                    conn, barcode, name, category, cost_price, retail_price, supplier_id
                )
                self.adjust_inventory(conn, product_id, branch_id, qty_added)

                total_cost = qty_added * cost_price
                conn.execute(
                    "INSERT INTO purchases (product_id, barcode, product_name, qty_added, unit_cost, total_cost, payment_type, supplier_name, notes, purchase_date, branch_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        product_id,
                        barcode,
                        name,
                        qty_added,
                        cost_price,
                        total_cost,
                        payment_type,
                        supplier_name or None,
                        notes or None,
                        now_str(),
                        branch_id,
                    ),
                )
                if payment_type == "CREDIT BUY" and supplier_name:
                    conn.execute(
                        "UPDATE suppliers SET balance_owed = COALESCE(balance_owed, 0) + ? WHERE id=?",
                        (total_cost, supplier_id),
                    )
                sync_payload = {
                    "product_id": product_id,
                    "barcode": barcode,
                    "product_name": name,
                    "qty_added": qty_added,
                    "unit_cost": cost_price,
                    "total_cost": total_cost,
                    "payment_type": payment_type,
                    "supplier_name": supplier_name,
                    "notes": notes,
                    "purchase_date": now_str(),
                    "branch_id": branch_id,
                }
                conn.commit()

            if payment_type == "CREDIT BUY":
                self.create_alert(
                    f"Credit procurement recorded for {name}: {total_cost:,.2f}",
                    severity="WARN",
                    branch_id=branch_id,
                )
            self.log_audit(
                "RECEIVE_STOCK",
                "purchases",
                new_value=sync_payload,
                reason=notes,
            )
            messagebox.showinfo("Saved", f"Restocked: {name}\nPayment: {payment_type}")
            self.sync_cloud_event("purchase", sync_payload)
            win.destroy()
            self.refresh_inventory()

        ctk.CTkButton(
            restock_tab,
            text="RECORD ARRIVAL",
            command=save_procurement,
            fg_color="#3498db",
            height=46,
        ).pack(padx=16, pady=20, anchor="w")

        ctk.CTkLabel(market_tab, text="Supplier Name").pack(anchor="w", padx=16, pady=(12, 2))
        supplier_name_entry = ctk.CTkEntry(market_tab, width=320)
        supplier_name_entry.pack(anchor="w", padx=16)
        ctk.CTkLabel(market_tab, text="Supplier Contact").pack(anchor="w", padx=16, pady=(10, 2))
        supplier_contact_entry = ctk.CTkEntry(market_tab, width=320)
        supplier_contact_entry.pack(anchor="w", padx=16)
        ctk.CTkLabel(market_tab, text="Product Name").pack(anchor="w", padx=16, pady=(10, 2))
        quote_product_entry = ctk.CTkEntry(market_tab, width=320)
        quote_product_entry.pack(anchor="w", padx=16)
        ctk.CTkLabel(market_tab, text="Quoted Unit Price").pack(anchor="w", padx=16, pady=(10, 2))
        quote_price_entry = ctk.CTkEntry(market_tab, width=200)
        quote_price_entry.pack(anchor="w", padx=16)
        featured_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(market_tab, text="Featured Supplier", variable=featured_var).pack(anchor="w", padx=16, pady=(12, 8))

        quote_box = ctk.CTkTextbox(market_tab, width=650, height=250)
        quote_box.pack(padx=16, pady=(10, 16), fill="both", expand=True)

        def refresh_quote_box():
            quote_box.delete("1.0", "end")
            rows = self.run_query(
                "SELECT q.product_name, s.name, q.unit_price, q.featured, COALESCE(s.contact, '') "
                "FROM supplier_quotes q "
                "LEFT JOIN suppliers s ON s.id = q.supplier_id "
                "ORDER BY LOWER(q.product_name), q.unit_price ASC"
            )
            if not rows:
                quote_box.insert("end", "No supplier quotes saved yet.")
                return
            current_product = None
            for product_name, supplier_name, unit_price, featured, contact in rows:
                if current_product != product_name:
                    current_product = product_name
                    quote_box.insert("end", f"\n{product_name}\n")
                badge = " [FEATURED]" if int(featured or 0) else ""
                quote_box.insert(
                    "end",
                    f"  - {supplier_name}: {float(unit_price):,.2f}{badge} | Contact: {contact}\n",
                )

        def save_quote():
            supplier_name = supplier_name_entry.get().strip()
            contact = supplier_contact_entry.get().strip()
            product_name = quote_product_entry.get().strip()
            try:
                unit_price = float(quote_price_entry.get().strip())
            except ValueError:
                messagebox.showerror("Marketplace Error", "Quote price must be numeric.")
                return
            if not supplier_name or not product_name:
                messagebox.showerror("Marketplace Error", "Supplier and product name are required.")
                return

            with get_connection() as conn:
                supplier_row = conn.execute(
                    "SELECT id FROM suppliers WHERE name=?",
                    (supplier_name,),
                ).fetchone()
                if supplier_row:
                    supplier_id = supplier_row[0]
                    conn.execute(
                        "UPDATE suppliers SET contact=?, featured=? WHERE id=?",
                        (contact, int(featured_var.get()), supplier_id),
                    )
                else:
                    conn.execute(
                        "INSERT INTO suppliers (name, contact, balance_owed, featured) VALUES (?, ?, 0, ?)",
                        (supplier_name, contact, int(featured_var.get())),
                    )
                    supplier_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                conn.execute(
                    "INSERT INTO supplier_quotes (supplier_id, product_name, unit_price, featured, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (supplier_id, product_name, unit_price, int(featured_var.get()), now_str()),
                )
                conn.commit()

            refresh_quote_box()
            update_supplier_hint()
            messagebox.showinfo("Marketplace", "Supplier quote saved.")

        ctk.CTkButton(
            market_tab,
            text="Save Supplier Quote",
            command=save_quote,
            fg_color=self.theme_color,
            text_color="black",
            height=42,
        ).pack(anchor="w", padx=16, pady=(8, 4))

        refresh_quote_box()

    def open_supplier_marketplace(self):
        self.add_stock_ui(initial_tab="Supplier Market")

    def manage_customers(self):
        win = ctk.CTkToplevel(self)
        win.title("Loyalty Members")
        win.geometry("760x620")

        form = ctk.CTkFrame(win, fg_color="#151515")
        form.pack(fill="x", padx=18, pady=18)
        name_entry = ctk.CTkEntry(form, placeholder_text="Customer Name", width=180)
        phone_entry = ctk.CTkEntry(form, placeholder_text="Phone", width=160)
        email_entry = ctk.CTkEntry(form, placeholder_text="Email", width=200)
        name_entry.pack(side="left", padx=10, pady=12)
        phone_entry.pack(side="left", padx=10, pady=12)
        email_entry.pack(side="left", padx=10, pady=12)

        def register_customer():
            name = name_entry.get().strip()
            phone = phone_entry.get().strip()
            email = email_entry.get().strip()
            if not name:
                messagebox.showerror("Customer Error", "Customer name is required.")
                return
            with get_connection() as conn:
                self.upsert_customer(conn, name, phone, email)
                conn.commit()
            refresh_customer_list()
            messagebox.showinfo("Customer", "Customer profile saved.")

        ctk.CTkButton(form, text="Register / Update", command=register_customer).pack(side="left", padx=10)

        frame = ctk.CTkScrollableFrame(win, width=700, height=460, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        def refresh_customer_list():
            for widget in frame.winfo_children():
                widget.destroy()
            rows = self.run_query(
                "SELECT COALESCE(name, 'Customer'), COALESCE(phone, ''), COALESCE(email, ''), "
                "COALESCE(points, 0), COALESCE(total_spent, 0), COALESCE(last_visit, 'Never') "
                "FROM customers ORDER BY COALESCE(total_spent, 0) DESC, name ASC"
            )
            if not rows:
                ctk.CTkLabel(frame, text="No loyalty members yet.").pack(pady=60)
                return
            for name, phone, email, points, spent, last_visit in rows:
                row = ctk.CTkFrame(frame, fg_color="#202020")
                row.pack(fill="x", pady=4, padx=4)
                ctk.CTkLabel(
                    row,
                    text=f"{name} | Phone: {phone or '-'} | Email: {email or '-'}",
                    font=("Arial", 12, "bold"),
                ).pack(anchor="w", padx=12, pady=(10, 2))
                ctk.CTkLabel(
                    row,
                    text=f"Points: {int(points)} | Total Spent: {float(spent):,.2f} | Last Visit: {last_visit}",
                    text_color="#bdc3c7",
                ).pack(anchor="w", padx=12, pady=(0, 10))

        refresh_customer_list()

    def show_marketing_queue(self):
        win = ctk.CTkToplevel(self)
        win.title("Automated Marketing Queue")
        win.geometry("820x620")

        top = ctk.CTkFrame(win, fg_color="#151515")
        top.pack(fill="x", padx=18, pady=18)

        def generate_queue():
            cutoff = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
            with get_connection() as conn:
                rows = conn.execute(
                    "SELECT id, COALESCE(name, 'Customer'), COALESCE(phone, ''), COALESCE(email, ''), COALESCE(last_visit, '') "
                    "FROM customers "
                    "WHERE (last_visit IS NULL OR last_visit='' OR last_visit < ?) "
                    "AND (COALESCE(phone, '') <> '' OR COALESCE(email, '') <> '')",
                    (cutoff,),
                ).fetchall()
                for customer_id, name, phone, email, _last_visit in rows:
                    existing = conn.execute(
                        "SELECT id FROM marketing_queue WHERE customer_id=? AND status='PENDING'",
                        (customer_id,),
                    ).fetchone()
                    if existing:
                        continue
                    message = (
                        f"Hi {name}, {self.business_name} misses you. "
                        f"Come back this week for a loyalty bonus and fresh offers."
                    )
                    conn.execute(
                        "INSERT INTO marketing_queue (customer_id, customer_name, phone, email, message, status, created_at) "
                        "VALUES (?, ?, ?, ?, ?, 'PENDING', ?)",
                        (customer_id, name, phone, email, message, now_str()),
                    )
                conn.commit()
            self.create_alert("Marketing queue refreshed for inactive customers.", severity="INFO")
            refresh_queue()

        def mark_all_sent():
            self.run_query("UPDATE marketing_queue SET status='SENT' WHERE status='PENDING'")
            refresh_queue()

        ctk.CTkButton(top, text="Generate Re-Engagement Queue", command=generate_queue).pack(
            side="left", padx=12, pady=12
        )
        ctk.CTkButton(top, text="Mark All Pending As Sent", command=mark_all_sent).pack(
            side="left", padx=12, pady=12
        )

        frame = ctk.CTkScrollableFrame(win, width=760, height=500, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        def refresh_queue():
            for widget in frame.winfo_children():
                widget.destroy()
            rows = self.run_query(
                "SELECT customer_name, COALESCE(phone, ''), COALESCE(email, ''), message, status, created_at "
                "FROM marketing_queue ORDER BY created_at DESC"
            )
            if not rows:
                ctk.CTkLabel(frame, text="Marketing queue is empty.").pack(pady=60)
                return
            for customer_name, phone, email, message, status, created_at in rows:
                row = ctk.CTkFrame(frame, fg_color="#202020")
                row.pack(fill="x", pady=4, padx=4)
                ctk.CTkLabel(
                    row,
                    text=f"{customer_name} | {status} | {created_at}",
                    font=("Arial", 12, "bold"),
                ).pack(anchor="w", padx=12, pady=(10, 2))
                ctk.CTkLabel(
                    row,
                    text=f"Phone: {phone or '-'} | Email: {email or '-'}",
                    text_color="#bdc3c7",
                ).pack(anchor="w", padx=12)
                ctk.CTkLabel(row, text=message, wraplength=700, justify="left").pack(
                    anchor="w", padx=12, pady=(4, 10)
                )

        refresh_queue()

    def add_expense_ui(self):
        branch_id = self.get_selected_branch_id()
        if branch_id is None:
            return

        win = ctk.CTkToplevel(self)
        win.title("Log Business Expense")
        win.geometry("420x420")

        ctk.CTkLabel(win, text=f"Branch: {self.branch_var.get()}", text_color=self.theme_color).pack(pady=(16, 8))
        category_box = ctk.CTkComboBox(
            win,
            values=["Rent", "Electricity", "Salaries", "Transport", "Marketing", "Maintenance", "Other"],
            width=260,
        )
        category_box.pack(pady=12)
        amount_entry = ctk.CTkEntry(win, placeholder_text="Amount", width=260)
        amount_entry.pack(pady=12)
        note_entry = ctk.CTkEntry(win, placeholder_text="Note", width=320)
        note_entry.pack(pady=12)

        def save_expense():
            try:
                amount = float(amount_entry.get().strip())
            except ValueError:
                messagebox.showerror("Expense Error", "Amount must be numeric.")
                return
            if amount <= 0:
                messagebox.showerror("Expense Error", "Amount must be greater than zero.")
                return
            self.run_query(
                "INSERT INTO expenses (category, amount, note, expense_date, branch_id) VALUES (?, ?, ?, ?, ?)",
                (category_box.get(), amount, note_entry.get().strip() or None, now_str(), branch_id),
            )
            if amount >= 500:
                self.create_alert(
                    f"Large expense logged in {self.branch_var.get()}: {category_box.get()} {amount:,.2f}",
                    severity="WARN",
                    branch_id=branch_id,
                )
            self.log_audit(
                "CREATE_EXPENSE",
                "expenses",
                new_value={"category": category_box.get(), "amount": amount, "branch_id": branch_id},
                reason=note_entry.get().strip(),
            )
            self.sync_cloud_event(
                "expense",
                {
                    "category": category_box.get(),
                    "amount": amount,
                    "note": note_entry.get().strip() or "",
                    "expense_date": now_str(),
                    "branch_id": branch_id,
                },
            )
            messagebox.showinfo("Expense", "Expense logged successfully.")
            win.destroy()

        ctk.CTkButton(win, text="Save Expense", command=save_expense, fg_color="#e74c3c").pack(pady=24)

    def show_financials(self):
        branch_id = self.get_selected_branch_id(allow_all=True)
        branch_filter = ""
        params = []
        if branch_id is not None:
            branch_filter = " WHERE branch_id=?"
            params.append(branch_id)

        sales_df = self.fetch_dataframe(
            f"SELECT total_revenue, total_cost, payment_type, sale_date FROM sales{branch_filter}",
            tuple(params),
        )
        expense_df = self.fetch_dataframe(
            f"SELECT amount, expense_date FROM expenses{branch_filter}",
            tuple(params),
        )
        debt_df = self.fetch_dataframe(
            f"SELECT amount, payment_type, payment_date FROM debt_payments{branch_filter}",
            tuple(params),
        )
        purchase_df = self.fetch_dataframe(
            f"SELECT total_cost, payment_type FROM purchases{branch_filter}",
            tuple(params),
        )

        credit_sales = float(
            sales_df.loc[sales_df["payment_type"] == "CREDIT", "total_revenue"].sum()
        ) if not sales_df.empty else 0.0
        debt_collections = float(debt_df["amount"].sum()) if not debt_df.empty else 0.0
        receivables = max(credit_sales - debt_collections, 0.0)
        payables = float(
            purchase_df.loc[purchase_df["payment_type"] == "CREDIT BUY", "total_cost"].sum()
        ) if not purchase_df.empty else 0.0
        gross_revenue = float(sales_df["total_revenue"].sum()) if not sales_df.empty else 0.0
        cogs = float(sales_df["total_cost"].sum()) if not sales_df.empty else 0.0
        operating_expenses = float(expense_df["amount"].sum()) if not expense_df.empty else 0.0
        liquid_sales = float(
            sales_df.loc[sales_df["payment_type"].isin(LIQUID_PAYMENT_METHODS), "total_revenue"].sum()
        ) if not sales_df.empty else 0.0
        net_profit = gross_revenue - cogs - operating_expenses

        win = ctk.CTkToplevel(self)
        win.title("Executive Financial Summary")
        win.geometry("1100x840")

        stats = ctk.CTkFrame(win, fg_color="#111111")
        stats.pack(fill="x", padx=20, pady=18)
        summary_lines = [
            f"Revenue: {gross_revenue:,.2f}",
            f"Liquid Sales: {liquid_sales:,.2f}",
            f"Debt Collections: {debt_collections:,.2f}",
            f"COGS: {cogs:,.2f}",
            f"Operating Expenses: {operating_expenses:,.2f}",
            f"Accounts Receivable: {receivables:,.2f}",
            f"Accounts Payable: {payables:,.2f}",
            f"True Net Profit: {net_profit:,.2f}",
        ]
        for line in summary_lines:
            ctk.CTkLabel(
                stats,
                text=line,
                text_color=self.theme_color if "Profit" not in line else "#2ecc71",
                font=("Arial", 15, "bold" if "Profit" in line else "normal"),
            ).pack(side="left", padx=14, pady=18)

        fig, axes = plt.subplots(2, 1, figsize=(11, 8), facecolor="#111111")
        ax1, ax2 = axes
        ax1.set_facecolor("#111111")
        ax2.set_facecolor("#111111")

        if not sales_df.empty:
            sales_df["sale_day"] = pd.to_datetime(sales_df["sale_date"], errors="coerce").dt.date
            revenue_trend = sales_df.groupby("sale_day")[["total_revenue", "total_cost"]].sum().reset_index()
            ax1.plot(revenue_trend["sale_day"], revenue_trend["total_revenue"], color=self.theme_color, label="Revenue")
            ax1.plot(revenue_trend["sale_day"], revenue_trend["total_cost"], color="#3498db", label="COGS")
        if not expense_df.empty:
            expense_df["expense_day"] = pd.to_datetime(expense_df["expense_date"], errors="coerce").dt.date
            expense_trend = expense_df.groupby("expense_day")["amount"].sum().reset_index()
            ax1.plot(expense_trend["expense_day"], expense_trend["amount"], color="#e74c3c", label="Expenses")
        ax1.set_title("Revenue, COGS, and Expenses", color="white")
        ax1.tick_params(colors="white")
        ax1.legend(facecolor="#111111", edgecolor="white", labelcolor="white")

        payment_labels = ["Liquid Sales", "Credit Sales", "Debt Collected", "Operating Expenses"]
        payment_values = [liquid_sales, credit_sales, debt_collections, operating_expenses]
        ax2.bar(payment_labels, payment_values, color=["#2ecc71", "#f39c12", "#3498db", "#e74c3c"])
        ax2.set_title("Cashflow Mix", color="white")
        ax2.tick_params(colors="white", rotation=10)

        for axis in axes:
            for spine in axis.spines.values():
                spine.set_color("white")

        FigureCanvasTkAgg(fig, master=win).get_tk_widget().pack(fill="both", expand=True, padx=20, pady=(0, 12))
        ctk.CTkButton(
            win,
            text="Export Tax Ready PDF",
            command=self.export_tax_pdf,
            fg_color=self.theme_color,
            text_color="black",
        ).pack(pady=(0, 18))

    def show_advanced_analytics(self):
        branch_id = self.get_selected_branch_id(allow_all=True)
        params = ()
        where = ""
        if branch_id is not None:
            where = " WHERE branch_id=?"
            params = (branch_id,)

        sales_df = self.fetch_dataframe(
            f"SELECT total_revenue, payment_type, sale_date FROM sales{where}",
            params,
        )
        if sales_df.empty:
            messagebox.showinfo("Analytics", "No sales data is available yet.")
            return

        payment_summary = sales_df.groupby("payment_type")["total_revenue"].sum().reset_index()
        win = ctk.CTkToplevel(self)
        win.title("Revenue Analytics")
        win.geometry("1000x760")

        fig, axes = plt.subplots(2, 1, figsize=(10, 8), facecolor="#111111")
        pie_ax, trend_ax = axes
        pie_ax.set_facecolor("#111111")
        trend_ax.set_facecolor("#111111")

        colors = ["#2ecc71", "#3498db", "#f1c40f", "#e74c3c", "#9b59b6"]
        pie_ax.pie(
            payment_summary["total_revenue"],
            labels=payment_summary["payment_type"],
            autopct="%1.1f%%",
            colors=colors[: len(payment_summary)],
            textprops={"color": "white"},
        )
        pie_ax.set_title("Payment Distribution", color="white")

        sales_df["sale_day"] = pd.to_datetime(sales_df["sale_date"], errors="coerce").dt.date
        trend = sales_df.groupby("sale_day")["total_revenue"].sum().reset_index()
        trend_ax.plot(trend["sale_day"], trend["total_revenue"], color=self.theme_color, linewidth=2)
        trend_ax.set_title("Daily Revenue Trend", color="white")
        trend_ax.tick_params(colors="white")
        for spine in trend_ax.spines.values():
            spine.set_color("white")

        FigureCanvasTkAgg(fig, master=win).get_tk_widget().pack(fill="both", expand=True, padx=18, pady=18)

    def run_ai_forecast(self):
        branch_id = self.get_selected_branch_id(allow_all=True)
        if branch_id is None:
            inventory_df = self.fetch_dataframe(
                "SELECT id, name, quantity FROM products ORDER BY name"
            )
            sales_df = self.fetch_dataframe(
                "SELECT product_id, qty_sold, sale_date FROM sales"
            )
        else:
            inventory_df = self.fetch_dataframe(
                "SELECT p.id, p.name, COALESCE(il.quantity, 0) AS quantity "
                "FROM products p "
                "LEFT JOIN inventory_levels il ON il.product_id=p.id AND il.branch_id=? "
                "ORDER BY p.name",
                (branch_id,),
            )
            sales_df = self.fetch_dataframe(
                "SELECT product_id, qty_sold, sale_date FROM sales WHERE branch_id=?",
                (branch_id,),
            )

        if sales_df.empty:
            messagebox.showinfo("Forecasting", "Not enough sales history for prediction yet.")
            return

        win = ctk.CTkToplevel(self)
        win.title("AI Predictive Restocking")
        win.geometry("960x740")

        ctk.CTkLabel(
            win,
            text="Predicted Restock Needs For The Next 7 Days",
            font=("Arial", 18, "bold"),
            text_color=self.theme_color,
        ).pack(pady=(18, 10))

        report = ctk.CTkTextbox(win, width=900, height=420)
        report.pack(padx=18, pady=(0, 18), fill="both", expand=True)

        sales_df["sale_day"] = pd.to_datetime(sales_df["sale_date"], errors="coerce").dt.date
        cutoff = datetime.now().date() - timedelta(days=29)
        products_for_chart = []
        for _, product in inventory_df.iterrows():
            product_sales = sales_df[sales_df["product_id"] == product["id"]]
            daily_lookup = {
                row["sale_day"]: float(row["qty_sold"])
                for _, row in product_sales.groupby("sale_day", as_index=False)["qty_sold"].sum().iterrows()
            }
            daily_series = []
            for offset in range(30):
                day = cutoff + timedelta(days=offset)
                daily_series.append(daily_lookup.get(day, 0.0))
            predicted_need, avg_daily, slope = forecast_series(daily_series, 7)
            current_qty = int(product["quantity"] or 0)
            gap = round(predicted_need - current_qty)
            status = "OK"
            if gap > 0:
                status = f"CRITICAL REPLENISH (+{gap})"
            elif current_qty <= 5:
                status = "LOW BUFFER"
            report.insert(
                "end",
                f"{product['name']}\n"
                f"  Avg Daily Sales: {avg_daily:.2f}\n"
                f"  Sales Trend Slope: {slope:.2f}\n"
                f"  Predicted 7-Day Need: {predicted_need:.0f}\n"
                f"  Current Stock: {current_qty}\n"
                f"  Status: {status}\n"
                f"{'-' * 48}\n",
            )
            products_for_chart.append((product["name"], max(predicted_need - current_qty, 0)))
            if gap > 0:
                self.create_alert(
                    f"Forecast suggests replenishment for {product['name']} in {self.branch_var.get()}",
                    severity="WARN",
                    branch_id=branch_id,
                )

        top_shortages = sorted(products_for_chart, key=lambda row: row[1], reverse=True)[:8]
        if any(value > 0 for _, value in top_shortages):
            fig, ax = plt.subplots(figsize=(9, 3.6), facecolor="#111111")
            ax.set_facecolor("#111111")
            ax.bar([row[0] for row in top_shortages], [row[1] for row in top_shortages], color="#e67e22")
            ax.set_title("Predicted Stock Gaps", color="white")
            ax.tick_params(colors="white", rotation=15)
            for spine in ax.spines.values():
                spine.set_color("white")
            FigureCanvasTkAgg(fig, master=win).get_tk_widget().pack(fill="x", padx=18, pady=(0, 18))

    def show_branch_overview(self):
        win = ctk.CTkToplevel(self)
        win.title("Multi-Branch Overview")
        win.geometry("980x700")

        branch_rows = self.run_query(
            "SELECT id, name, COALESCE(location, '') FROM branches WHERE is_active=1 ORDER BY id"
        )
        summary = []
        for branch_id, branch_name, location in branch_rows:
            revenue = self.run_query(
                "SELECT COALESCE(SUM(total_revenue), 0) FROM sales WHERE branch_id=?",
                (branch_id,),
            )[0][0]
            expenses = self.run_query(
                "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE branch_id=?",
                (branch_id,),
            )[0][0]
            receivables = self.run_query(
                "SELECT COALESCE(SUM(total_revenue), 0) FROM sales WHERE branch_id=? AND payment_type='CREDIT'",
                (branch_id,),
            )[0][0] - self.run_query(
                "SELECT COALESCE(SUM(amount), 0) FROM debt_payments WHERE branch_id=?",
                (branch_id,),
            )[0][0]
            summary.append((branch_name, location, float(revenue), float(expenses), max(float(receivables), 0.0)))

        frame = ctk.CTkScrollableFrame(win, width=920, height=420, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=20, pady=20)
        for branch_name, location, revenue, expenses, receivables in summary:
            row = ctk.CTkFrame(frame, fg_color="#202020")
            row.pack(fill="x", pady=4, padx=4)
            ctk.CTkLabel(
                row,
                text=f"{branch_name} ({location or 'No location'})",
                font=("Arial", 13, "bold"),
            ).pack(anchor="w", padx=12, pady=(10, 2))
            ctk.CTkLabel(
                row,
                text=f"Revenue: {revenue:,.2f} | Expenses: {expenses:,.2f} | Receivables: {receivables:,.2f}",
                text_color="#bdc3c7",
            ).pack(anchor="w", padx=12, pady=(0, 10))

        if summary:
            fig, ax = plt.subplots(figsize=(9.5, 3.6), facecolor="#111111")
            ax.set_facecolor("#111111")
            ax.bar([row[0] for row in summary], [row[2] for row in summary], color="#3498db", label="Revenue")
            ax.bar([row[0] for row in summary], [row[3] for row in summary], color="#e74c3c", alpha=0.7, label="Expenses")
            ax.set_title("Branch Revenue vs Expenses", color="white")
            ax.tick_params(colors="white")
            ax.legend(facecolor="#111111", edgecolor="white", labelcolor="white")
            for spine in ax.spines.values():
                spine.set_color("white")
            FigureCanvasTkAgg(fig, master=win).get_tk_widget().pack(fill="x", padx=20, pady=(0, 20))

    def get_pending_sync_rows(self):
        return self.run_query(
            "SELECT id, event_type, payload_json, COALESCE(created_at, ''), COALESCE(last_error, '') "
            "FROM pending_cloud_sync ORDER BY id DESC LIMIT 100"
        )

    def show_sync_monitor(self):
        win = ctk.CTkToplevel(self)
        win.title("Cloud Sync Monitor")
        win.geometry("920x720")

        top = ctk.CTkFrame(win, fg_color="#151515")
        top.pack(fill="x", padx=18, pady=18)

        status_text = ctk.StringVar(value="Checking sync status...")
        ctk.CTkLabel(top, textvariable=status_text, text_color=self.theme_color).pack(
            side="left", padx=12, pady=12
        )

        frame = ctk.CTkScrollableFrame(win, width=860, height=520, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        def refresh_monitor():
            for widget in frame.winfo_children():
                widget.destroy()

            pending_rows = self.get_pending_sync_rows()
            if self.cloud_client.is_authenticated():
                try:
                    cloud_status = self.cloud_client.fetch_tenant_status()
                    status_text.set(
                        f"Tenant: {cloud_status.get('business_name', '-')}"
                        f" | Plan: {cloud_status.get('plan_type', '-')}"
                        f" | Pending Local Queue: {len(pending_rows)}"
                    )
                except Exception as exc:
                    status_text.set(f"Cloud reachable state unknown | Pending Local Queue: {len(pending_rows)} | {exc}")
            else:
                status_text.set(f"Cloud not authenticated | Pending Local Queue: {len(pending_rows)}")

            if not pending_rows:
                ctk.CTkLabel(frame, text="No pending cloud sync items.").pack(pady=60)
                return

            for sync_id, event_type, payload_json, created_at, last_error in pending_rows:
                row = ctk.CTkFrame(frame, fg_color="#202020")
                row.pack(fill="x", pady=4, padx=4)
                ctk.CTkLabel(
                    row,
                    text=f"#{sync_id} | {event_type.upper()} | {created_at}",
                    font=("Arial", 12, "bold"),
                    text_color=self.theme_color,
                ).pack(anchor="w", padx=12, pady=(10, 4))
                ctk.CTkLabel(
                    row,
                    text=payload_json,
                    wraplength=780,
                    justify="left",
                    text_color="#ecf0f1",
                ).pack(anchor="w", padx=12)
                if last_error:
                    ctk.CTkLabel(
                        row,
                        text=f"Last Error: {last_error}",
                        wraplength=780,
                        justify="left",
                        text_color="#ff7675",
                    ).pack(anchor="w", padx=12, pady=(4, 10))
                else:
                    ctk.CTkLabel(
                        row,
                        text="Last Error: none",
                        text_color="#7f8c8d",
                    ).pack(anchor="w", padx=12, pady=(4, 10))

        def retry_now():
            try:
                self.process_pending_cloud_sync()
            except Exception as exc:
                messagebox.showerror("Sync Monitor", str(exc))
            refresh_monitor()

        ctk.CTkButton(top, text="Retry Pending Sync", command=retry_now).pack(
            side="right", padx=12, pady=12
        )
        ctk.CTkButton(top, text="Refresh", command=refresh_monitor).pack(
            side="right", padx=(0, 8), pady=12
        )

        refresh_monitor()

    def show_cloud_exec_dashboard(self):
        if not self.cloud_client.api_url or not self.cloud_client.is_authenticated():
            messagebox.showerror("Cloud KPI", "Log in to the cloud API first.")
            return

        try:
            dashboard = self.cloud_client.fetch_executive_dashboard()
            heatmap = self.cloud_client.fetch_activity_heatmap()
        except Exception as exc:
            messagebox.showerror("Cloud KPI", str(exc))
            return

        win = ctk.CTkToplevel(self)
        win.title("Cloud Executive Dashboard")
        win.geometry("1100x860")

        top = ctk.CTkFrame(win, fg_color="#151515")
        top.pack(fill="x", padx=18, pady=18)

        kpis = dashboard.get("kpis", {})
        header_lines = [
            f"Tenant: {dashboard.get('business_name', self.cloud_client.business_name or '-')}",
            f"GMV: {float(kpis.get('gmv', 0)):,.2f}",
            f"Inventory Turnover: {float(kpis.get('inventory_turnover', 0)):.4f}",
            f"Shrinkage Rate: {float(kpis.get('shrinkage_rate_percent', 0)):.2f}%",
            f"Inventory Value: {float(kpis.get('inventory_value', 0)):,.2f}",
            f"COGS: {float(kpis.get('cogs', 0)):,.2f}",
        ]
        for line in header_lines:
            ctk.CTkLabel(
                top,
                text=line,
                text_color=self.theme_color if ":" in line and "Tenant" not in line else "#ecf0f1",
                font=("Arial", 13, "bold" if "GMV" in line or "Shrinkage" in line else "normal"),
            ).pack(side="left", padx=12, pady=14)

        charts = ctk.CTkFrame(win, fg_color="transparent")
        charts.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        fig, axes = plt.subplots(2, 1, figsize=(10.5, 7.5), facecolor="#111111")
        branch_ax, heat_ax = axes
        branch_ax.set_facecolor("#111111")
        heat_ax.set_facecolor("#111111")

        branch_rows = dashboard.get("branch_gmv", [])
        if branch_rows:
            branch_ax.bar(
                [f"Branch {row['branch_id']}" for row in branch_rows],
                [row["gmv"] for row in branch_rows],
                color="#3498db",
            )
            branch_ax.set_title("GMV by Branch", color="white")
        else:
            branch_ax.text(0.5, 0.5, "No branch GMV data yet", color="white", ha="center", va="center")
            branch_ax.set_title("GMV by Branch", color="white")

        heat_data = heatmap.get("heatmap", [])
        if heat_data:
            count_matrix = [[slot.get("count", 0) for slot in row] for row in heat_data]
            image = heat_ax.imshow(count_matrix, aspect="auto", cmap="YlOrRd")
            heat_ax.set_title("Sales Activity Heatmap", color="white")
            heat_ax.set_yticks(range(len(heatmap.get("days", []))))
            heat_ax.set_yticklabels(heatmap.get("days", []), color="white")
            heat_ax.set_xticks(range(24))
            heat_ax.set_xticklabels([str(hour) for hour in heatmap.get("hours", list(range(24)))], color="white")
            fig.colorbar(image, ax=heat_ax)
        else:
            heat_ax.text(0.5, 0.5, "No heatmap data yet", color="white", ha="center", va="center")
            heat_ax.set_title("Sales Activity Heatmap", color="white")

        for axis in axes:
            axis.tick_params(colors="white")
            for spine in axis.spines.values():
                spine.set_color("white")

        FigureCanvasTkAgg(fig, master=charts).get_tk_widget().pack(fill="both", expand=True)

    def manage_cloud_security_ui(self):
        win = ctk.CTkToplevel(self)
        win.title("Cloud Security")
        win.geometry("760x620")

        status_var = ctk.StringVar(
            value="Authenticated" if self.cloud_client.is_authenticated() else "Not authenticated"
        )

        ctk.CTkLabel(win, text="Cloud API URL").pack(anchor="w", padx=20, pady=(20, 4))
        api_entry = ctk.CTkEntry(win, width=420)
        api_entry.insert(0, self.cloud_client.api_url)
        api_entry.pack(anchor="w", padx=20)

        ctk.CTkLabel(win, text="Tenant Code").pack(anchor="w", padx=20, pady=(16, 4))
        tenant_entry = ctk.CTkEntry(win, width=280)
        tenant_entry.insert(0, self.cloud_client.tenant_code or "")
        tenant_entry.pack(anchor="w", padx=20)

        ctk.CTkLabel(win, text="Cloud Username").pack(anchor="w", padx=20, pady=(16, 4))
        user_entry = ctk.CTkEntry(win, width=280)
        user_entry.insert(0, self.cloud_client.username or self.current_user)
        user_entry.pack(anchor="w", padx=20)

        ctk.CTkLabel(win, text="Cloud Password").pack(anchor="w", padx=20, pady=(16, 4))
        pass_entry = ctk.CTkEntry(win, width=280, show="*")
        pass_entry.pack(anchor="w", padx=20)

        ctk.CTkLabel(win, textvariable=status_var, text_color=self.theme_color).pack(
            anchor="w", padx=20, pady=(18, 8)
        )

        output = ctk.CTkTextbox(win, width=580, height=220)
        output.pack(fill="both", expand=True, padx=20, pady=(10, 20))

        def log(message):
            output.insert("end", f"{message}\n")
            output.see("end")

        def save_api_url():
            self.cloud_client.api_url = api_entry.get().strip().rstrip("/")
            self.cloud_client.tenant_code = tenant_entry.get().strip()
            self.persist_cloud_session()
            status_var.set("URL saved")
            log(f"Saved API URL: {self.cloud_client.api_url or '(empty)'}")

        def login_cloud():
            self.cloud_client.api_url = api_entry.get().strip().rstrip("/")
            self.cloud_client.tenant_code = tenant_entry.get().strip()
            username = user_entry.get().strip()
            password = pass_entry.get().strip()
            if not self.cloud_client.api_url:
                messagebox.showerror("Cloud Security", "Cloud API URL is required.")
                return
            if not username or not password:
                messagebox.showerror("Cloud Security", "Username and password are required.")
                return
            try:
                self.cloud_client.login(username, password, tenant_code=self.cloud_client.tenant_code)
                self.persist_cloud_session()
                status_var.set(
                    f"Authenticated as {self.cloud_client.username} @ {self.cloud_client.tenant_code or '-'} | "
                    f"Plan: {self.cloud_client.plan_type or '-'} | Expires: {self.cloud_client.token_expiry or 'unknown'}"
                )
                log(
                    "Successfully authenticated with JWT cloud API.\n"
                    f"Tenant: {self.cloud_client.business_name or self.cloud_client.tenant_code or '-'}"
                )
            except Exception as exc:
                status_var.set("Authentication failed")
                log(f"Authentication failed: {exc}")
                messagebox.showerror("Cloud Security", str(exc))

        def logout_cloud():
            self.cloud_client.logout()
            self.persist_cloud_session()
            status_var.set("Logged out")
            log("Cloud session cleared.")

        def test_secure_endpoint():
            self.cloud_client.api_url = api_entry.get().strip().rstrip("/")
            self.cloud_client.tenant_code = tenant_entry.get().strip()
            self.persist_cloud_session()
            if not self.cloud_client.is_authenticated():
                messagebox.showerror("Cloud Security", "Log in to the cloud API first.")
                return
            try:
                payload = self.cloud_client.fetch_secure_inventory()
                status_var.set("Protected request succeeded")
                log(json.dumps(payload, indent=2))
            except Exception as exc:
                status_var.set("Protected request failed")
                log(f"Protected request failed: {exc}")

        def rotate_api_key():
            if not self.cloud_client.is_authenticated():
                messagebox.showerror("Cloud Security", "Log in to the cloud API first.")
                return
            try:
                payload = self.cloud_client.rotate_api_key()
                log(json.dumps(payload, indent=2))
                status_var.set("API key rotated")
            except Exception as exc:
                status_var.set("API key rotation failed")
                log(f"API key rotation failed: {exc}")

        def open_cloud_kpi():
            win.destroy()
            self.show_cloud_exec_dashboard()

        def open_sync_monitor():
            win.destroy()
            self.show_sync_monitor()

        button_row = ctk.CTkFrame(win, fg_color="transparent")
        button_row.pack(fill="x", padx=20)
        ctk.CTkButton(button_row, text="Save URL", command=save_api_url).pack(side="left", padx=(0, 10))
        ctk.CTkButton(button_row, text="Log In", command=login_cloud, fg_color="#2ecc71", text_color="black").pack(side="left", padx=10)
        ctk.CTkButton(button_row, text="Test Protected Endpoint", command=test_secure_endpoint).pack(side="left", padx=10)
        ctk.CTkButton(button_row, text="Rotate API Key", command=rotate_api_key).pack(side="left", padx=10)
        ctk.CTkButton(button_row, text="Log Out", command=logout_cloud, fg_color="#c0392b").pack(side="left", padx=10)

        tools_row = ctk.CTkFrame(win, fg_color="transparent")
        tools_row.pack(fill="x", padx=20, pady=(0, 12))
        ctk.CTkButton(tools_row, text="Open Cloud KPI", command=open_cloud_kpi).pack(side="left", padx=(0, 10))
        ctk.CTkButton(tools_row, text="Open Sync Monitor", command=open_sync_monitor).pack(side="left", padx=10)

    def manage_branches_ui(self):
        win = ctk.CTkToplevel(self)
        win.title("Branch Management")
        win.geometry("620x520")

        name_entry = ctk.CTkEntry(win, placeholder_text="Branch Name", width=220)
        location_entry = ctk.CTkEntry(win, placeholder_text="Location", width=220)
        name_entry.pack(pady=(20, 8))
        location_entry.pack(pady=8)

        def save_branch():
            name = name_entry.get().strip()
            location = location_entry.get().strip()
            if not name:
                messagebox.showerror("Branch Error", "Branch name is required.")
                return
            self.run_query(
                "INSERT INTO branches (name, location, is_active) VALUES (?, ?, 1)",
                (name, location or None),
            )
            self.run_query(
                "INSERT OR IGNORE INTO warehouses (name, location_type, linked_branch_id) "
                "VALUES (?, 'RETAIL', (SELECT id FROM branches WHERE name=?))",
                (name, name),
            )
            self.log_audit("CREATE_BRANCH", "branches", new_value={"name": name, "location": location})
            self.refresh_branch_selector()
            messagebox.showinfo("Branch", "Branch saved.")
            refresh_branches()

        ctk.CTkButton(win, text="Save Branch", command=save_branch).pack(pady=10)
        frame = ctk.CTkScrollableFrame(win, width=560, height=320, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=20, pady=20)

        def refresh_branches():
            for widget in frame.winfo_children():
                widget.destroy()
            rows = self.run_query(
                "SELECT name, COALESCE(location, ''), is_active FROM branches ORDER BY id"
            )
            for name, location, is_active in rows:
                ctk.CTkLabel(
                    frame,
                    text=f"{name} | {location or 'No location'} | {'Active' if int(is_active) else 'Inactive'}",
                ).pack(anchor="w", padx=10, pady=8)

        refresh_branches()

    def manage_branding_ui(self):
        win = ctk.CTkToplevel(self)
        win.title("White Label Settings")
        win.geometry("520x420")

        business_entry = ctk.CTkEntry(win, width=320)
        business_entry.insert(0, self.business_name)
        business_entry.pack(pady=(20, 10))

        color_entry = ctk.CTkEntry(win, width=320)
        color_entry.insert(0, self.theme_color)
        color_entry.pack(pady=10)

        logo_var = ctk.StringVar(value=self.logo_path)
        logo_entry = ctk.CTkEntry(win, width=320, textvariable=logo_var)
        logo_entry.pack(pady=10)

        def browse_logo():
            path = filedialog.askopenfilename(
                filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.gif;*.bmp"), ("All Files", "*.*")]
            )
            if path:
                logo_var.set(path)

        ctk.CTkButton(win, text="Browse Logo", command=browse_logo).pack(pady=6)

        def save_branding():
            business_name = business_entry.get().strip() or "Stock System"
            color = color_entry.get().strip() or DEFAULT_THEME_COLOR
            old_business = self.business_name
            old_color = self.theme_color
            with get_connection() as conn:
                set_setting(conn, "business_name", business_name)
                set_setting(conn, "theme_color", color)
                set_setting(conn, "logo_path", logo_var.get().strip())
                conn.commit()
            self.log_audit(
                "UPDATE_BRANDING",
                "settings",
                old_value={"business_name": old_business, "theme_color": old_color},
                new_value={"business_name": business_name, "theme_color": color, "logo_path": logo_var.get().strip()},
            )
            self.load_branding()
            self.title(f"{self.business_name} v80 - {self.current_user.upper()}")
            self.build_sidebar()
            self.refresh_inventory()
            messagebox.showinfo("Branding", "Brand settings saved.")
            win.destroy()

        ctk.CTkButton(
            win,
            text="Save Branding",
            command=save_branding,
            fg_color=self.theme_color,
            text_color="black",
        ).pack(pady=20)

    def manage_users_ui(self):
        win = ctk.CTkToplevel(self)
        win.title("Staff Access")
        win.geometry("440x520")

        user_entry = ctk.CTkEntry(win, placeholder_text="Username", width=280)
        pass_entry = ctk.CTkEntry(win, placeholder_text="Password", show="*", width=280)
        role_button = ctk.CTkSegmentedButton(win, values=["admin", "user", "cashier"], selected_color=self.theme_color)
        role_button.set("cashier")
        user_entry.pack(pady=(20, 10))
        pass_entry.pack(pady=10)
        role_button.pack(pady=14, padx=24, fill="x")

        def save_user():
            username = user_entry.get().strip()
            password = pass_entry.get().strip()
            if not username or not password:
                messagebox.showerror("User Error", "Username and password are required.")
                return
            self.run_query(
                "INSERT OR REPLACE INTO users (username, password, role) VALUES (?, ?, ?)",
                (username, password, role_button.get()),
            )
            self.log_audit("UPSERT_USER", "users", new_value={"username": username, "role": role_button.get()})
            refresh_users()
            messagebox.showinfo("Users", "User saved.")

        ctk.CTkButton(win, text="Save User", command=save_user).pack(pady=12)
        frame = ctk.CTkScrollableFrame(win, width=380, height=240, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=20, pady=18)

        def refresh_users():
            for widget in frame.winfo_children():
                widget.destroy()
            rows = self.run_query("SELECT username, role FROM users ORDER BY username")
            for username, role in rows:
                ctk.CTkLabel(frame, text=f"{username} | {role}").pack(anchor="w", padx=10, pady=8)

        refresh_users()

    def bulk_import(self):
        branch_id = self.get_selected_branch_id()
        if branch_id is None:
            return
        path = filedialog.askopenfilename(
            filetypes=[("Excel Files", "*.xlsx;*.xls"), ("CSV Files", "*.csv"), ("All Files", "*.*")]
        )
        if not path:
            return
        try:
            if path.lower().endswith(".csv"):
                df = pd.read_csv(path)
            else:
                df = pd.read_excel(path)
        except Exception as exc:
            messagebox.showerror("Import Error", f"Failed to read file.\n{exc}")
            return

        normalized = {col.lower().strip(): col for col in df.columns}
        required = ["barcode", "name"]
        if any(req not in normalized for req in required):
            messagebox.showerror("Import Error", "File must include at least 'barcode' and 'name' columns.")
            return

        with get_connection() as conn:
            for _, row in df.iterrows():
                barcode = str(row[normalized["barcode"]]).strip()
                name = str(row[normalized["name"]]).strip()
                if not barcode or not name or barcode.lower() == "nan":
                    continue
                category = str(row[normalized["category"]]).strip() if "category" in normalized else ""
                quantity = int(float(row[normalized["quantity"]])) if "quantity" in normalized and pd.notna(row[normalized["quantity"]]) else 0
                cost_price = float(row[normalized["cost_price"]]) if "cost_price" in normalized and pd.notna(row[normalized["cost_price"]]) else 0.0
                retail_price = float(row[normalized["retail_price"]]) if "retail_price" in normalized and pd.notna(row[normalized["retail_price"]]) else 0.0
                product_id = self.upsert_product(conn, barcode, name, category, cost_price, retail_price)
                self.adjust_inventory(conn, product_id, branch_id, quantity)
            conn.commit()

        messagebox.showinfo("Import", "Inventory imported successfully.")
        self.refresh_inventory()

    def bulk_export(self):
        ensure_dir(REPORTS_PATH)
        path = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            initialdir=REPORTS_PATH,
            filetypes=[("Excel Files", "*.xlsx"), ("CSV Files", "*.csv")],
        )
        if not path:
            return

        inventory_df = pd.DataFrame(
            self.get_inventory_rows(""),
            columns=["product_id", "barcode", "name", "category", "quantity", "cost_price", "retail_price"],
        )
        sales_df = self.fetch_dataframe("SELECT * FROM sales")
        purchases_df = self.fetch_dataframe("SELECT * FROM purchases")
        expenses_df = self.fetch_dataframe("SELECT * FROM expenses")

        try:
            if path.lower().endswith(".csv"):
                inventory_df.to_csv(path, index=False)
            else:
                with pd.ExcelWriter(path) as writer:
                    inventory_df.to_excel(writer, sheet_name="inventory", index=False)
                    sales_df.to_excel(writer, sheet_name="sales", index=False)
                    purchases_df.to_excel(writer, sheet_name="purchases", index=False)
                    expenses_df.to_excel(writer, sheet_name="expenses", index=False)
        except Exception as exc:
            messagebox.showerror("Export Error", f"Failed to export data.\n{exc}")
            return

        messagebox.showinfo("Export", "Data exported successfully.")

    def build_owner_snapshot(self):
        low_stock = self.get_inventory_rows("")
        low_stock_rows = [
            {"barcode": row[1], "name": row[2], "quantity": int(row[4] or 0)}
            for row in low_stock
            if int(row[4] or 0) <= 5
        ]
        branches = []
        for branch_id, branch_name in self.run_query("SELECT id, name FROM branches WHERE is_active=1 ORDER BY id"):
            revenue = self.run_query(
                "SELECT COALESCE(SUM(total_revenue), 0) FROM sales WHERE branch_id=?",
                (branch_id,),
            )[0][0]
            expenses = self.run_query(
                "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE branch_id=?",
                (branch_id,),
            )[0][0]
            branches.append(
                {
                    "branch": branch_name,
                    "revenue": float(revenue or 0),
                    "expenses": float(expenses or 0),
                }
            )

        snapshot = {
            "generated_at": now_str(),
            "business_name": self.business_name,
            "selected_branch": self.branch_var.get(),
            "accounts_receivable": sum(row[3] for row in self.get_debtor_rows()),
            "low_stock": low_stock_rows,
            "pending_cloud_sync": len(self.get_pending_sync_rows()),
            "branches": branches,
        }
        return snapshot

    def export_owner_snapshot(self):
        ensure_dir(REPORTS_PATH)
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            initialdir=REPORTS_PATH,
            filetypes=[("JSON Files", "*.json")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(self.build_owner_snapshot(), handle, indent=2)
        messagebox.showinfo("Owner Snapshot", "Owner snapshot exported successfully.")

    def show_owner_feed(self):
        win = ctk.CTkToplevel(self)
        win.title("Owner Feed")
        win.geometry("860x640")

        top = ctk.CTkFrame(win, fg_color="#151515")
        top.pack(fill="x", padx=18, pady=18)
        ctk.CTkButton(top, text="Export Companion Snapshot", command=self.export_owner_snapshot).pack(
            side="left", padx=12, pady=12
        )

        snapshot = self.build_owner_snapshot()
        ctk.CTkLabel(
            top,
            text=(
                f"Receivables: {snapshot['accounts_receivable']:,.2f} | "
                f"Low Stock Items: {len(snapshot['low_stock'])} | "
                f"Pending Cloud Sync: {snapshot['pending_cloud_sync']}"
            ),
            text_color=self.theme_color,
        ).pack(side="left", padx=12)

        frame = ctk.CTkScrollableFrame(win, width=800, height=500, fg_color="#1a1a1a")
        frame.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        rows = self.run_query(
            "SELECT COALESCE(severity, 'INFO'), message, COALESCE(created_at, '') "
            "FROM owner_alerts ORDER BY id DESC LIMIT 80"
        )
        if not rows:
            ctk.CTkLabel(frame, text="No alerts yet. Alerts appear here as the business runs.").pack(pady=60)
            return
        for severity, message, created_at in rows:
            color = "#e74c3c" if severity == "WARN" else "#ecf0f1"
            row = ctk.CTkFrame(frame, fg_color="#202020")
            row.pack(fill="x", pady=4, padx=4)
            ctk.CTkLabel(
                row,
                text=f"[{severity}] {created_at}",
                font=("Arial", 12, "bold"),
                text_color=self.theme_color,
            ).pack(anchor="w", padx=12, pady=(10, 2))
            ctk.CTkLabel(
                row,
                text=message,
                wraplength=740,
                justify="left",
                text_color=color,
            ).pack(anchor="w", padx=12, pady=(0, 10))

    def export_tax_pdf(self):
        branch_id = self.get_selected_branch_id(allow_all=True)
        params = ()
        where = ""
        if branch_id is not None:
            where = " WHERE branch_id=?"
            params = (branch_id,)

        sales_df = self.fetch_dataframe(
            f"SELECT total_revenue, total_cost, payment_type, sale_date FROM sales{where}",
            params,
        )
        expenses_df = self.fetch_dataframe(
            f"SELECT category, amount, expense_date FROM expenses{where}",
            params,
        )
        debt_df = self.fetch_dataframe(
            f"SELECT amount, payment_date FROM debt_payments{where}",
            params,
        )

        revenue = float(sales_df["total_revenue"].sum()) if not sales_df.empty else 0.0
        cogs = float(sales_df["total_cost"].sum()) if not sales_df.empty else 0.0
        expenses = float(expenses_df["amount"].sum()) if not expenses_df.empty else 0.0
        debt_collections = float(debt_df["amount"].sum()) if not debt_df.empty else 0.0
        net_profit = revenue - cogs - expenses

        ensure_dir(REPORTS_PATH)
        path = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            initialdir=REPORTS_PATH,
            filetypes=[("PDF Files", "*.pdf")],
        )
        if not path:
            return

        with PdfPages(path) as pdf:
            fig = plt.figure(figsize=(8.27, 11.69), facecolor="white")
            title = f"{self.business_name} Tax Ready Summary"
            lines = [
                title,
                f"Generated: {now_str()}",
                f"Scope: {self.branch_var.get()}",
                "",
                f"Revenue: {revenue:,.2f}",
                f"Cost of Goods Sold: {cogs:,.2f}",
                f"Operating Expenses: {expenses:,.2f}",
                f"Debt Collections: {debt_collections:,.2f}",
                f"True Net Profit: {net_profit:,.2f}",
                "",
                "Expense Breakdown:",
            ]
            if not expenses_df.empty:
                grouped = expenses_df.groupby("category")["amount"].sum().reset_index()
                for _, row in grouped.iterrows():
                    lines.append(f"  - {row['category']}: {float(row['amount']):,.2f}")
            else:
                lines.append("  - No expenses logged")
            fig.text(0.08, 0.95, "\n".join(lines), va="top", fontsize=12)
            pdf.savefig(fig)
            plt.close(fig)

        messagebox.showinfo("Tax PDF", "Tax-ready PDF exported successfully.")

    def update_stock_qty(self):
        branch_id = self.get_selected_branch_id()
        if branch_id is None:
            return
        value = ctk.CTkInputDialog(text="Use format: barcode, +10 or barcode, -3", title="Manual Adjust").get_input()
        if not value:
            return
        try:
            barcode, delta_text = [part.strip() for part in value.split(",", 1)]
            delta = int(delta_text)
        except Exception:
            messagebox.showerror("Adjust Error", "Use format: barcode, +10")
            return

        with get_connection() as conn:
            row = conn.execute("SELECT id, name FROM products WHERE barcode=?", (barcode,)).fetchone()
            if not row:
                messagebox.showerror("Adjust Error", "Barcode not found.")
                return
            product_id, product_name = row
            self.ensure_inventory_row(conn, product_id, branch_id)
            current_qty = conn.execute(
                "SELECT COALESCE(quantity, 0) FROM inventory_levels WHERE product_id=? AND branch_id=?",
                (product_id, branch_id),
            ).fetchone()[0]
            if current_qty + delta < 0:
                messagebox.showerror("Adjust Error", "Adjustment would make stock negative.")
                return
            self.adjust_inventory(conn, product_id, branch_id, delta)
            conn.commit()

        self.create_alert(
            f"Manual stock adjustment for {product_name}: {delta:+d} in {self.branch_var.get()}",
            severity="INFO",
            branch_id=branch_id,
        )
        self.log_audit(
            "MANUAL_STOCK_ADJUST",
            "inventory_levels",
            new_value={"barcode": barcode, "delta": delta, "warehouse_id": branch_id},
        )
        self.refresh_inventory()

    def add_custom_column(self):
        column_name = ctk.CTkInputDialog(text="New field name", title="Expand Product Table").get_input()
        if not column_name:
            return
        safe_column = column_name.strip().replace(" ", "_")
        if not safe_column.isidentifier():
            messagebox.showerror("Schema Error", "Field name must be a valid identifier.")
            return
        with get_connection() as conn:
            add_column_if_missing(conn, "products", safe_column, "TEXT DEFAULT 'N/A'")
            conn.commit()
        messagebox.showinfo("Schema", "Product field added.")

    def hard_reset_ui(self):
        if not messagebox.askyesno("Hard Reset", "Wipe operational and master business data?"):
            return
        confirmation = ctk.CTkInputDialog(
            text="Type RESET to confirm a full business reset.",
            title="Confirm Hard Reset",
        ).get_input()
        if confirmation != "RESET":
            messagebox.showinfo("Reset Cancelled", "Hard reset cancelled.")
            return
        backup_path = perform_backup()
        if not backup_path:
            messagebox.showerror("Reset Error", "Automatic backup failed. Hard reset was cancelled.")
            return
        with get_connection() as conn:
            for table in [
                "inventory_levels",
                "products",
                "sales",
                "purchases",
                "customers",
                "suppliers",
                "supplier_quotes",
                "expenses",
                "debt_payments",
                "marketing_queue",
                "owner_alerts",
                "audit_logs",
                "inventory_transfers",
                "purchase_orders",
                "pending_cloud_sync",
                "warehouses",
                "branches",
            ]:
                conn.execute(f"DELETE FROM {table}")
            conn.execute("DELETE FROM sqlite_sequence")
            conn.commit()
        ensure_db_schema()
        self.log_audit(
            "HARD_RESET",
            "system",
            new_value={"status": "completed", "backup": backup_path},
            reason="Admin hard reset",
        )
        messagebox.showinfo("Reset", f"Business data cleared.\nBackup saved to:\n{backup_path}")
        self.refresh_inventory()

    def logout(self):
        """Professional logout with backup and proper cleanup"""
        try:
            # Stop cloud sync first to prevent after script errors
            if hasattr(self, '_sync_active'):
                self._sync_active = False
            
            # Close any open popup windows first
            self.close_all_popups()
            
            # Perform backup before logout
            backup_path = perform_backup()
            if backup_path:
                self.create_alert(f"Automatic backup created: {backup_path}", severity="INFO")
            
            # Clear cloud session if active
            if hasattr(self, 'cloud_client') and self.cloud_client:
                self.cloud_client.logout()
                self.persist_cloud_session()
            
            # Show logout confirmation
            if backup_path:
                messagebox.showinfo("Logout", f"Logged out successfully.\nBackup saved to:\n{backup_path}")
            else:
                messagebox.showinfo("Logout", "Logged out successfully.")
            
            # Destroy current window and show login
            try:
                self.destroy()
                if hasattr(self, 'login_window') and self.login_window:
                    self.login_window.deiconify()
                    self.login_window.lift()
                    self.login_window.focus_force()
            except:
                pass
            
        except Exception as e:
            messagebox.showerror("Logout Error", f"Failed to logout properly: {str(e)}")
            # Force logout even if there's an error
            try:
                if hasattr(self, '_sync_active'):
                    self._sync_active = False
                self.destroy()
                if hasattr(self, 'login_window') and self.login_window:
                    self.login_window.deiconify()
                    self.login_window.lift()
                    self.login_window.focus_force()
            except:
                pass

    def emergency_logout(self):
        """Emergency logout for when normal logout fails"""
        try:
            result = messagebox.askyesno(
                "Emergency Logout", 
                "This will force logout without backup. Continue?",
                icon="warning"
            )
            if not result:
                return
                
            # Force stop everything
            if hasattr(self, '_sync_active'):
                self._sync_active = False
            
            # Force destroy all windows
            try:
                self.destroy()
            except:
                pass
                
            try:
                if hasattr(self, 'login_window') and self.login_window:
                    self.login_window.deiconify()
                    self.login_window.lift()
                    self.login_window.focus_force()
            except:
                pass
                
            # Force exit
            import sys
            sys.exit(0)
            
        except Exception as e:
            # Last resort - just exit
            import sys
            sys.exit(1)


class RoleLoginWindow(ctk.CTk):
    def __init__(self):
        super().__init__()
        ensure_db_schema()
        with get_connection() as conn:
            business_name = get_setting(conn, "business_name", "Stock System")
            theme_color = get_setting(conn, "theme_color", DEFAULT_THEME_COLOR)
            logo_path = get_setting(conn, "logo_path", "")

        self.role = "cashier"
        self.login_image = None
        self.title(f"{business_name.upper()} LOGIN")
        self.geometry("470x660")
        self.configure(fg_color="#0a0a0a")

        if logo_path and os.path.exists(logo_path) and Image is not None:
            try:
                image = Image.open(logo_path)
                image.thumbnail((110, 110))
                self.login_image = ctk.CTkImage(light_image=image, dark_image=image, size=image.size)
                ctk.CTkLabel(self, text="", image=self.login_image).pack(pady=(28, 10))
            except Exception:
                self.login_image = None

        ctk.CTkLabel(
            self,
            text=business_name.upper(),
            font=("Georgia", 28, "bold"),
            text_color=theme_color,
        ).pack(pady=(26, 20))

        role_button = ctk.CTkSegmentedButton(
            self,
            values=["admin", "user", "cashier"],
            command=lambda value: setattr(self, "role", value),
            selected_color=theme_color,
        )
        role_button.set("cashier")
        role_button.pack(pady=18, padx=50, fill="x")

        self.user_entry = ctk.CTkEntry(self, placeholder_text="Username", width=320, height=46)
        self.pass_entry = ctk.CTkEntry(self, placeholder_text="Password", show="*", width=320, height=46)
        self.user_entry.pack(pady=12)
        self.pass_entry.pack(pady=12)

        ctk.CTkButton(
            self,
            text="LOG IN",
            command=self.login,
            height=58,
            width=320,
            fg_color=theme_color,
            text_color="black",
            font=("Arial", 16, "bold"),
        ).pack(pady=38)

    def login(self):
        username = self.user_entry.get().strip()
        password = self.pass_entry.get().strip()
        with get_connection() as conn:
            row = conn.execute(
                "SELECT role FROM users WHERE username=? AND password=?",
                (username, password),
            ).fetchone()
        if row and (row[0] == "admin" or row[0] == self.role):
            self.withdraw()
            app = StockSystemApp(username, row[0], self)
            app.try_cloud_login(username, password, silent=True)
            app.mainloop()
            return
        messagebox.showerror("Access Denied", "Invalid credentials or role.")


if __name__ == "__main__":
    try:
        # Ensure database schema is ready
        ensure_db_schema()
        
        # Start the login window
        login_app = RoleLoginWindow()
        login_app.mainloop()
        
    except Exception as e:
        # Show critical error and exit gracefully
        try:
            messagebox.showerror("Critical Error", f"Application failed to start:\n{str(e)}\n\nPlease check your installation and try again.")
        except:
            # If messagebox fails, print to console
            print(f"CRITICAL ERROR: {str(e)}")
            print("Application failed to start. Please check your installation.")
        finally:
            # Ensure clean exit
            import sys
            sys.exit(1)

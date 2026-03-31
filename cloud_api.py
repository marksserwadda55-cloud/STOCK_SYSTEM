import json
import logging
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Deque, Dict, Optional

import bcrypt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parent


def load_env_file(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key:
            os.environ.setdefault(key, value)


load_env_file(BASE_DIR / ".env")

DB_NAME = os.getenv("ERP_DB_NAME", str(BASE_DIR / "inventory.db"))
SECRET_KEY = os.getenv("ERP_SECRET_KEY", "CHANGE_ME_IN_PRODUCTION")
ALGORITHM = os.getenv("ERP_JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ERP_TOKEN_EXPIRE_MINUTES", "480"))
LOG_LEVEL = os.getenv("ERP_LOG_LEVEL", "INFO").upper()
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("ERP_RATE_LIMIT_WINDOW_SECONDS", "60"))
LOGIN_RATE_LIMIT = int(os.getenv("ERP_LOGIN_RATE_LIMIT", "10"))
READ_RATE_LIMIT = int(os.getenv("ERP_READ_RATE_LIMIT", "180"))
WRITE_RATE_LIMIT = int(os.getenv("ERP_WRITE_RATE_LIMIT", "90"))
OPS_DASHBOARD_KEY = os.getenv("ERP_OPS_DASHBOARD_KEY", "")
DEFAULT_TENANT_CODE = "local-default"

PLAN_LIMITS = {
    "FREE": {
        "max_users": 1,
        "max_products": 100,
        "max_warehouses": 1,
        "api_keys": False,
        "activity_heatmap": False,
        "executive_dashboard": False,
    },
    "PRO": {
        "max_users": 10,
        "max_products": 5000,
        "max_warehouses": 5,
        "api_keys": True,
        "activity_heatmap": True,
        "executive_dashboard": True,
    },
    "ENTERPRISE": {
        "max_users": 500,
        "max_products": 200000,
        "max_warehouses": 9999,
        "api_keys": True,
        "activity_heatmap": True,
        "executive_dashboard": True,
    },
}

PERMISSIONS = {
    "view_inventory": "View tenant inventory data",
    "manage_inventory": "Create and update products",
    "record_sale": "Record sales",
    "record_purchase": "Record purchases",
    "record_expense": "Record expenses",
    "view_dashboard": "View financial and executive dashboards",
    "view_heatmap": "View activity heatmaps",
    "manage_users": "Create and manage tenant users",
    "manage_api_keys": "Rotate tenant API keys",
    "manage_tenant": "Manage tenant profile and settings",
}

ROLE_PERMISSIONS = {
    "admin": list(PERMISSIONS.keys()),
    "user": [
        "view_inventory",
        "manage_inventory",
        "record_sale",
        "record_purchase",
        "record_expense",
        "view_dashboard",
        "view_heatmap",
    ],
    "cashier": ["view_inventory", "record_sale"],
    "analyst": ["view_inventory", "view_dashboard", "view_heatmap"],
}

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/login")
RATE_LIMIT_BUCKETS: Dict[str, Deque[float]] = defaultdict(deque)


class JsonLogFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict):
            payload.update(extra_data)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logger():
    logger = logging.getLogger("stock_system_api")
    logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


logger = configure_logger()


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    ensure_api_schema()
    db_ok, db_error = check_database_ready()
    log_event(logging.INFO, "api_startup_complete", database_ready=db_ok, database_error=db_error, db_name=DB_NAME, secure_secret=has_secure_secret(), multi_tenant=True)
    yield


app = FastAPI(title="Stock System Secure API", version="2.0.0", lifespan=lifespan)


class SalePayload(BaseModel):
    product_id: Optional[int] = None
    barcode: str
    customer_name: Optional[str] = None
    qty_sold: int = 1
    total_revenue: float
    total_cost: float
    payment_type: str
    sale_date: str
    branch_id: Optional[int] = None


class PurchasePayload(BaseModel):
    product_id: Optional[int] = None
    barcode: str
    product_name: str
    qty_added: int
    unit_cost: float
    total_cost: float
    payment_type: str
    supplier_name: Optional[str] = None
    notes: Optional[str] = None
    purchase_date: str
    branch_id: Optional[int] = None


class ExpensePayload(BaseModel):
    category: str
    amount: float
    note: Optional[str] = None
    expense_date: str
    branch_id: Optional[int] = None


class TenantRegistrationPayload(BaseModel):
    business_name: str = Field(min_length=2, max_length=255)
    admin_username: str = Field(min_length=3, max_length=64)
    admin_password: str = Field(min_length=8, max_length=255)
    tenant_code: Optional[str] = Field(default=None, max_length=64)
    plan_type: str = Field(default="FREE", max_length=20)


class TenantUserPayload(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=255)
    role_name: str = Field(default="cashier", max_length=64)
    is_active: bool = True


class ProductUpsertPayload(BaseModel):
    barcode: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=255)
    category: str = ""
    quantity: int = 0
    cost_price: float = 0.0
    retail_price: float = 0.0


class PhysicalCountPayload(BaseModel):
    barcode: str = Field(min_length=1, max_length=120)
    physical_quantity: int = Field(ge=0)
    counted_at: Optional[str] = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def normalize_plan(plan_type: str) -> str:
    return (plan_type or "FREE").strip().upper()


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return slug or "tenant"


def generate_api_key() -> str:
    return f"ssk_{secrets.token_urlsafe(24)}"


def get_connection():
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def log_event(level, message, **fields):
    logger.log(level, message, extra={"extra_data": fields})


def get_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))


def create_access_token(data: dict):
    to_encode = data.copy()
    expire = utc_now() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return token, expire


def has_secure_secret() -> bool:
    return bool(SECRET_KEY and SECRET_KEY != "CHANGE_ME_IN_PRODUCTION" and len(SECRET_KEY) >= 16)


def has_ops_dashboard_key() -> bool:
    return bool(OPS_DASHBOARD_KEY and len(OPS_DASHBOARD_KEY) >= 12)


def table_exists(conn, table_name: str) -> bool:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone()
    return row is not None


def table_columns(conn, table_name):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def add_column_if_missing(conn, table_name, column_name, column_def):
    if column_name not in table_columns(conn, table_name):
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}")


def get_plan_limits(plan_type: str) -> dict:
    return PLAN_LIMITS.get(normalize_plan(plan_type), PLAN_LIMITS["FREE"])


def tenant_feature_enabled(plan_type: str, feature_name: str) -> bool:
    return bool(get_plan_limits(plan_type).get(feature_name, False))


def get_system_role_id(conn, role_name: str) -> Optional[int]:
    row = conn.execute("SELECT id FROM roles WHERE tenant_id IS NULL AND LOWER(name)=LOWER(?)", (role_name,)).fetchone()
    return int(row["id"]) if row else None


def ensure_tenants_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS tenants ("
        "id TEXT PRIMARY KEY, code TEXT UNIQUE, business_name TEXT NOT NULL, "
        "plan_type TEXT DEFAULT 'FREE', status TEXT DEFAULT 'ACTIVE', api_key TEXT UNIQUE, created_at TEXT)"
    )
    add_column_if_missing(conn, "tenants", "code", "TEXT")
    add_column_if_missing(conn, "tenants", "plan_type", "TEXT DEFAULT 'FREE'")
    add_column_if_missing(conn, "tenants", "status", "TEXT DEFAULT 'ACTIVE'")
    add_column_if_missing(conn, "tenants", "api_key", "TEXT")
    add_column_if_missing(conn, "tenants", "created_at", "TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tenants_code ON tenants(code)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tenants_api_key ON tenants(api_key)")

    row = conn.execute("SELECT id FROM tenants WHERE code=?", (DEFAULT_TENANT_CODE,)).fetchone()
    if row:
        return row["id"]

    tenant_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO tenants (id, code, business_name, plan_type, status, api_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (tenant_id, DEFAULT_TENANT_CODE, "Local Default Tenant", "ENTERPRISE", "ACTIVE", generate_api_key(), utc_now_iso()),
    )
    return tenant_id


def ensure_rbac_schema(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS permissions (key TEXT PRIMARY KEY, description TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS roles (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT, name TEXT NOT NULL, description TEXT, is_system INTEGER DEFAULT 0)")
    conn.execute("CREATE TABLE IF NOT EXISTS role_permissions (role_id INTEGER NOT NULL, permission_key TEXT NOT NULL, UNIQUE(role_id, permission_key))")

    for permission_key, description in PERMISSIONS.items():
        conn.execute("INSERT OR IGNORE INTO permissions (key, description) VALUES (?, ?)", (permission_key, description))

    for role_name, permission_keys in ROLE_PERMISSIONS.items():
        role_row = conn.execute("SELECT id FROM roles WHERE tenant_id IS NULL AND LOWER(name)=LOWER(?)", (role_name,)).fetchone()
        role_id = int(role_row["id"]) if role_row else None
        if role_id is None:
            conn.execute("INSERT INTO roles (tenant_id, name, description, is_system) VALUES (NULL, ?, ?, 1)", (role_name, f"System role: {role_name}"))
            role_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        for permission_key in permission_keys:
            conn.execute("INSERT OR IGNORE INTO role_permissions (role_id, permission_key) VALUES (?, ?)", (role_id, permission_key))


def create_users_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, username TEXT NOT NULL, password TEXT, role TEXT DEFAULT 'cashier', role_id INTEGER, hashed_password TEXT, is_active INTEGER DEFAULT 1, created_at TEXT)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tenant_username ON users(tenant_id, username)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_users_tenant_id ON users(tenant_id)")


def create_products_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, barcode TEXT NOT NULL, name TEXT, category TEXT, quantity INTEGER DEFAULT 0, cost_price REAL DEFAULT 0, retail_price REAL DEFAULT 0)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_products_tenant_barcode ON products(tenant_id, barcode)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_products_tenant_id ON products(tenant_id)")

def migrate_users_table(conn, default_tenant_id: str):
    if not table_exists(conn, "users"):
        create_users_table(conn)
        return

    cols = table_columns(conn, "users")
    if {"tenant_id", "id", "role_id", "is_active"}.issubset(cols):
        add_column_if_missing(conn, "users", "hashed_password", "TEXT")
        add_column_if_missing(conn, "users", "created_at", "TEXT")
        conn.execute("UPDATE users SET tenant_id=? WHERE tenant_id IS NULL OR tenant_id=''", (default_tenant_id,))
        create_users_table(conn)
        return

    legacy_name = f"users_legacy_{int(time.time())}"
    conn.execute(f"ALTER TABLE users RENAME TO {legacy_name}")
    create_users_table(conn)
    legacy_cols = table_columns(conn, legacy_name)
    select_cols = [c for c in ["username", "password", "role", "hashed_password"] if c in legacy_cols]
    rows = conn.execute(f"SELECT {', '.join(select_cols)} FROM {legacy_name}").fetchall() if select_cols else []
    for row in rows:
        username = (row["username"] or "").strip() if "username" in legacy_cols else ""
        if not username:
            continue
        role_name = ((row["role"] or "cashier") if "role" in legacy_cols else "cashier").strip().lower()
        conn.execute(
            "INSERT INTO users (tenant_id, username, password, role, role_id, hashed_password, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (default_tenant_id, username, row["password"] if "password" in legacy_cols else None, role_name, get_system_role_id(conn, role_name) or get_system_role_id(conn, "cashier"), row["hashed_password"] if "hashed_password" in legacy_cols else None, utc_now_iso()),
        )


def migrate_products_table(conn, default_tenant_id: str):
    if not table_exists(conn, "products"):
        create_products_table(conn)
        return

    cols = table_columns(conn, "products")
    if "tenant_id" in cols:
        add_column_if_missing(conn, "products", "category", "TEXT")
        add_column_if_missing(conn, "products", "quantity", "INTEGER DEFAULT 0")
        add_column_if_missing(conn, "products", "cost_price", "REAL DEFAULT 0")
        add_column_if_missing(conn, "products", "retail_price", "REAL DEFAULT 0")
        conn.execute("UPDATE products SET tenant_id=? WHERE tenant_id IS NULL OR tenant_id=''", (default_tenant_id,))
        create_products_table(conn)
        return

    legacy_name = f"products_legacy_{int(time.time())}"
    conn.execute(f"ALTER TABLE products RENAME TO {legacy_name}")
    create_products_table(conn)
    rows = conn.execute(
        f"SELECT id, COALESCE(barcode, ''), COALESCE(name, ''), COALESCE(category, ''), COALESCE(quantity, 0), COALESCE(cost_price, 0), COALESCE(retail_price, COALESCE(price, 0)) FROM {legacy_name}"
    ).fetchall()
    for row in rows:
        barcode = (row[1] or "").strip() or f"legacy-{row[0]}"
        conn.execute(
            "INSERT INTO products (id, tenant_id, barcode, name, category, quantity, cost_price, retail_price) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (row[0], default_tenant_id, barcode, row[2], row[3], int(row[4] or 0), float(row[5] or 0), float(row[6] or 0)),
        )


def ensure_transaction_tables(conn, default_tenant_id: str):
    conn.execute("CREATE TABLE IF NOT EXISTS sales (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT, product_id INTEGER, barcode TEXT, customer_id INTEGER, branch_id INTEGER, qty_sold INTEGER DEFAULT 1, total_revenue REAL DEFAULT 0, total_cost REAL DEFAULT 0, payment_type TEXT DEFAULT 'CASH', customer_name TEXT, sale_date TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS purchases (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT, product_id INTEGER, barcode TEXT, product_name TEXT, qty_added INTEGER, unit_cost REAL, total_cost REAL, payment_type TEXT, supplier_name TEXT, notes TEXT, purchase_date TEXT, branch_id INTEGER)")
    conn.execute("CREATE TABLE IF NOT EXISTS expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT, category TEXT, amount REAL, note TEXT, expense_date TEXT, branch_id INTEGER)")
    conn.execute("CREATE TABLE IF NOT EXISTS physical_counts (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL, product_id INTEGER, barcode TEXT NOT NULL, physical_quantity INTEGER DEFAULT 0, counted_at TEXT)")

    add_column_if_missing(conn, "sales", "tenant_id", "TEXT")
    add_column_if_missing(conn, "sales", "barcode", "TEXT")
    add_column_if_missing(conn, "sales", "branch_id", "INTEGER")
    add_column_if_missing(conn, "sales", "qty_sold", "INTEGER DEFAULT 1")
    add_column_if_missing(conn, "sales", "total_revenue", "REAL DEFAULT 0")
    add_column_if_missing(conn, "sales", "total_cost", "REAL DEFAULT 0")
    add_column_if_missing(conn, "sales", "payment_type", "TEXT DEFAULT 'CASH'")
    add_column_if_missing(conn, "sales", "customer_name", "TEXT")
    add_column_if_missing(conn, "sales", "sale_date", "TEXT")
    add_column_if_missing(conn, "purchases", "tenant_id", "TEXT")
    add_column_if_missing(conn, "purchases", "barcode", "TEXT")
    add_column_if_missing(conn, "purchases", "product_name", "TEXT")
    add_column_if_missing(conn, "purchases", "qty_added", "INTEGER")
    add_column_if_missing(conn, "purchases", "unit_cost", "REAL")
    add_column_if_missing(conn, "purchases", "total_cost", "REAL")
    add_column_if_missing(conn, "purchases", "payment_type", "TEXT")
    add_column_if_missing(conn, "purchases", "supplier_name", "TEXT")
    add_column_if_missing(conn, "purchases", "notes", "TEXT")
    add_column_if_missing(conn, "purchases", "purchase_date", "TEXT")
    add_column_if_missing(conn, "purchases", "branch_id", "INTEGER")
    add_column_if_missing(conn, "expenses", "tenant_id", "TEXT")
    add_column_if_missing(conn, "expenses", "note", "TEXT")
    add_column_if_missing(conn, "expenses", "expense_date", "TEXT")
    add_column_if_missing(conn, "expenses", "branch_id", "INTEGER")

    conn.execute("UPDATE sales SET tenant_id=? WHERE tenant_id IS NULL OR tenant_id=''", (default_tenant_id,))
    conn.execute("UPDATE purchases SET tenant_id=? WHERE tenant_id IS NULL OR tenant_id=''", (default_tenant_id,))
    conn.execute("UPDATE expenses SET tenant_id=? WHERE tenant_id IS NULL OR tenant_id=''", (default_tenant_id,))
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sales_tenant_id ON sales(tenant_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_purchases_tenant_id ON purchases(tenant_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_expenses_tenant_id ON expenses(tenant_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_physical_counts_tenant_id ON physical_counts(tenant_id)")


def ensure_api_schema():
    with get_connection() as conn:
        default_tenant_id = ensure_tenants_table(conn)
        ensure_rbac_schema(conn)
        migrate_users_table(conn, default_tenant_id)
        migrate_products_table(conn, default_tenant_id)
        ensure_transaction_tables(conn, default_tenant_id)
        admin_row = conn.execute("SELECT id, hashed_password FROM users WHERE tenant_id=? AND username='admin'", (default_tenant_id,)).fetchone()
        admin_role_id = get_system_role_id(conn, "admin")
        if admin_row is None:
            conn.execute(
                "INSERT INTO users (tenant_id, username, password, role, role_id, hashed_password, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                (default_tenant_id, "admin", "admin123", "admin", admin_role_id, hash_password("admin123"), utc_now_iso()),
            )
        elif not admin_row["hashed_password"]:
            conn.execute("UPDATE users SET hashed_password=?, role='admin', role_id=? WHERE id=?", (hash_password("admin123"), admin_role_id, admin_row["id"]))
        conn.commit()


def ensure_hashed_password(conn, user_id: int) -> Optional[str]:
    row = conn.execute("SELECT password, hashed_password FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        return None
    if row["hashed_password"]:
        return row["hashed_password"]
    if row["password"]:
        hashed_password = hash_password(row["password"])
        conn.execute("UPDATE users SET hashed_password=? WHERE id=?", (hashed_password, user_id))
        conn.commit()
        return hashed_password
    return None


def load_permissions_for_role(conn, role_id: Optional[int]) -> list[str]:
    if not role_id:
        return []
    rows = conn.execute("SELECT permission_key FROM role_permissions WHERE role_id=? ORDER BY permission_key", (role_id,)).fetchall()
    return [row["permission_key"] for row in rows]


def role_name_from_row(row) -> str:
    return (row["role_name"] or row["role"] or "cashier").strip().lower()


def build_user_context(conn, row) -> dict:
    role_name = role_name_from_row(row)
    permissions = load_permissions_for_role(conn, row["role_id"])
    plan_type = normalize_plan(row["plan_type"] or "FREE")
    return {
        "user_id": int(row["id"]),
        "username": row["username"],
        "role": role_name,
        "role_id": row["role_id"],
        "permissions": permissions,
        "tenant_id": row["tenant_id"],
        "tenant_code": row["tenant_code"],
        "business_name": row["business_name"],
        "plan_type": plan_type,
        "tenant_status": row["tenant_status"],
        "is_active": bool(row["is_active"]),
        "plan_limits": get_plan_limits(plan_type),
    }


def load_user_row(conn, username: str, tenant_code: Optional[str] = None):
    base_query = (
        "SELECT u.*, t.code AS tenant_code, t.business_name, t.plan_type, t.status AS tenant_status, "
        "r.name AS role_name FROM users u JOIN tenants t ON t.id=u.tenant_id LEFT JOIN roles r ON r.id=u.role_id WHERE LOWER(u.username)=LOWER(?)"
    )
    params = [username.strip()]
    if tenant_code:
        base_query += " AND LOWER(t.code)=LOWER(?)"
        params.append(tenant_code.strip())
    rows = conn.execute(base_query, tuple(params)).fetchall()
    if not rows:
        return None, None
    if len(rows) > 1 and not tenant_code:
        return None, "tenant_required"
    return rows[0], None


def authenticate_user(username: str, password: str, tenant_code: Optional[str] = None):
    with get_connection() as conn:
        row, error = load_user_row(conn, username, tenant_code=tenant_code)
        if error == "tenant_required":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tenant code is required because this username exists in multiple businesses.")
        if row is None or row["tenant_status"] != "ACTIVE" or not int(row["is_active"] or 0):
            return None
        hashed_password = ensure_hashed_password(conn, int(row["id"]))
        if not hashed_password or not verify_password(password, hashed_password):
            return None
        return build_user_context(conn, row)


def count_tenant_users(conn, tenant_id: str) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM users WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)


def count_tenant_products(conn, tenant_id: str) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM products WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)


def count_tenant_warehouses(conn, tenant_id: str) -> int:
    return int(conn.execute("SELECT COUNT(DISTINCT branch_id) FROM sales WHERE tenant_id=? AND branch_id IS NOT NULL", (tenant_id,)).fetchone()[0] or 0)


def tenant_usage_snapshot(conn, tenant_id: str, plan_type: str) -> dict:
    limits = get_plan_limits(plan_type)
    return {
        "users": {"current": count_tenant_users(conn, tenant_id), "limit": limits["max_users"]},
        "products": {"current": count_tenant_products(conn, tenant_id), "limit": limits["max_products"]},
        "warehouses": {"current": count_tenant_warehouses(conn, tenant_id), "limit": limits["max_warehouses"]},
    }


def ensure_plan_capacity(conn, tenant_id: str, plan_type: str, metric: str):
    limit = get_plan_limits(plan_type).get(metric)
    current_lookup = {"max_users": count_tenant_users(conn, tenant_id), "max_products": count_tenant_products(conn, tenant_id), "max_warehouses": count_tenant_warehouses(conn, tenant_id)}
    if limit is not None and current_lookup.get(metric, 0) >= int(limit):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Plan limit reached for {metric.replace('max_', '')}. Upgrade the tenant plan to continue.")


def upsert_product_for_tenant(conn, tenant_id: str, barcode: str, name: str, category: str = "", quantity_delta: int = 0, quantity_absolute: Optional[int] = None, cost_price: float = 0.0, retail_price: float = 0.0):
    row = conn.execute("SELECT id, quantity FROM products WHERE tenant_id=? AND barcode=?", (tenant_id, barcode)).fetchone()
    if row:
        new_quantity = int(quantity_absolute) if quantity_absolute is not None else int(row["quantity"] or 0) + int(quantity_delta or 0)
        if new_quantity < 0:
            new_quantity = 0
        conn.execute("UPDATE products SET name=?, category=?, quantity=?, cost_price=?, retail_price=? WHERE id=?", (name, category, new_quantity, float(cost_price or 0), float(retail_price or 0), row["id"]))
        return int(row["id"]), new_quantity

    conn.execute(
        "INSERT INTO products (tenant_id, barcode, name, category, quantity, cost_price, retail_price) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (tenant_id, barcode, name, category, max(int(quantity_absolute if quantity_absolute is not None else quantity_delta or 0), 0), float(cost_price or 0), float(retail_price or 0)),
    )
    product_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    quantity_row = conn.execute("SELECT quantity FROM products WHERE id=?", (product_id,)).fetchone()
    return product_id, int(quantity_row["quantity"] or 0)


def resolve_tenant_product(conn, tenant_id: str, product_id: Optional[int], barcode: str):
    if product_id is not None:
        row = conn.execute("SELECT id, barcode, name, quantity, cost_price, retail_price FROM products WHERE tenant_id=? AND id=?", (tenant_id, product_id)).fetchone()
        if row:
            return row
    return conn.execute("SELECT id, barcode, name, quantity, cost_price, retail_price FROM products WHERE tenant_id=? AND barcode=?", (tenant_id, barcode)).fetchone()

def get_requested_tenant_code(request: Request) -> Optional[str]:
    tenant_code = request.headers.get("X-Tenant-Code", "").strip()
    return tenant_code or None


def check_database_ready():
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1").fetchone()
            conn.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1").fetchone()
        return True, ""
    except sqlite3.Error as exc:
        return False, str(exc)


def enforce_rate_limit(request: Request, bucket: str, limit: int):
    now = time.time()
    client_ip = get_client_ip(request)
    key = f"{bucket}:{client_ip}"
    hits = RATE_LIMIT_BUCKETS[key]
    while hits and now - hits[0] >= RATE_LIMIT_WINDOW_SECONDS:
        hits.popleft()
    if len(hits) >= limit:
        retry_after = max(1, int(RATE_LIMIT_WINDOW_SECONDS - (now - hits[0])))
        log_event(logging.WARNING, "rate_limited", bucket=bucket, client_ip=client_ip, path=request.url.path, retry_after=retry_after)
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded. Please retry shortly.", headers={"Retry-After": str(retry_after)})
    hits.append(now)


def rate_limit(bucket: str, limit: int):
    def dependency(request: Request):
        enforce_rate_limit(request, bucket, limit)
    return dependency


def get_current_user(token: str = Depends(oauth2_scheme)):
    credentials_exception = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Could not validate credentials", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        user_id = payload.get("user_id")
        tenant_id = payload.get("tenant_id")
        if username is None or tenant_id is None:
            raise credentials_exception
    except JWTError as exc:
        raise credentials_exception from exc

    with get_connection() as conn:
        if user_id is not None:
            row = conn.execute(
                "SELECT u.*, t.code AS tenant_code, t.business_name, t.plan_type, t.status AS tenant_status, r.name AS role_name FROM users u JOIN tenants t ON t.id=u.tenant_id LEFT JOIN roles r ON r.id=u.role_id WHERE u.id=? AND u.tenant_id=?",
                (user_id, tenant_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT u.*, t.code AS tenant_code, t.business_name, t.plan_type, t.status AS tenant_status, r.name AS role_name FROM users u JOIN tenants t ON t.id=u.tenant_id LEFT JOIN roles r ON r.id=u.role_id WHERE u.username=? AND u.tenant_id=?",
                (username, tenant_id),
            ).fetchone()
        if row is None or row["tenant_status"] != "ACTIVE" or not int(row["is_active"] or 0):
            raise credentials_exception
        return build_user_context(conn, row)


def get_api_key_tenant(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")):
    if not x_api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key is required.")
    with get_connection() as conn:
        row = conn.execute("SELECT id, code, business_name, plan_type, status FROM tenants WHERE api_key=?", (x_api_key.strip(),)).fetchone()
    if row is None or row["status"] != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key.")
    return {"tenant_id": row["id"], "tenant_code": row["code"], "business_name": row["business_name"], "plan_type": normalize_plan(row["plan_type"] or "FREE")}


def require_permission(permission_key: str):
    def dependency(current_user=Depends(get_current_user)):
        permissions = set(current_user.get("permissions") or [])
        if permission_key not in permissions:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Missing permission: {permission_key}")
        return current_user
    return dependency


def require_plan_feature(feature_name: str):
    def dependency(current_user=Depends(get_current_user)):
        if not tenant_feature_enabled(current_user["plan_type"], feature_name):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"The current plan does not include '{feature_name}'.")
        return current_user
    return dependency


def require_ops_key(x_ops_key: Optional[str] = Header(default=None, alias="X-Ops-Key")):
    if not has_ops_dashboard_key():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ops dashboard key is not configured.",
        )
    if not x_ops_key or x_ops_key != OPS_DASHBOARD_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid ops key.",
        )
    return True


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["X-Request-ID"] = request_id
    log_event(logging.INFO, "request_completed", request_id=request_id, method=request.method, path=request.url.path, status_code=response.status_code, duration_ms=duration_ms, client_ip=get_client_ip(request))
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", uuid.uuid4().hex[:12])
    logger.error("unhandled_exception", exc_info=True, extra={"extra_data": {"request_id": request_id, "method": request.method, "path": request.url.path, "client_ip": get_client_ip(request), "error": str(exc)}})
    return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content={"detail": "Internal server error", "request_id": request_id})




@app.get("/health")
def health():
    return {"status": "ok", "service": "stock-system-secure-api", "version": "2.0.0", "multi_tenant": True, "database_engine": "sqlite", "timestamp": utc_now_iso()}


@app.get("/ready")
def ready():
    db_ok, db_error = check_database_ready()
    secret_ok = has_secure_secret()
    payload = {
        "status": "ready" if db_ok and secret_ok else "not_ready",
        "service": "stock-system-secure-api",
        "checks": {
            "database": {"ok": db_ok, "error": db_error},
            "jwt_secret": {"ok": secret_ok, "error": "" if secret_ok else "ERP_SECRET_KEY is missing or insecure"},
            "multi_tenant_schema": {"ok": True, "error": ""},
            "ops_dashboard_key": {"ok": has_ops_dashboard_key(), "error": "" if has_ops_dashboard_key() else "ERP_OPS_DASHBOARD_KEY is not configured"},
            "row_level_security": {"ok": False, "error": "SQLite does not support PostgreSQL RLS. Deploy PostgreSQL to enable DB-enforced tenant isolation."},
        },
        "timestamp": utc_now_iso(),
    }
    if db_ok and secret_ok:
        return payload
    return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload)


@app.post("/tenants/register", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def register_tenant(payload: TenantRegistrationPayload):
    plan_type = normalize_plan(payload.plan_type)
    if plan_type not in PLAN_LIMITS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid plan type.")

    desired_code = slugify(payload.tenant_code or payload.business_name)
    with get_connection() as conn:
        tenant_code = desired_code
        suffix = 1
        while conn.execute("SELECT 1 FROM tenants WHERE code=?", (tenant_code,)).fetchone():
            suffix += 1
            tenant_code = f"{desired_code}-{suffix}"

        tenant_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO tenants (id, code, business_name, plan_type, status, api_key, created_at) VALUES (?, ?, ?, ?, 'ACTIVE', ?, ?)",
            (tenant_id, tenant_code, payload.business_name.strip(), plan_type, generate_api_key() if tenant_feature_enabled(plan_type, "api_keys") else None, utc_now_iso()),
        )
        conn.execute(
            "INSERT INTO users (tenant_id, username, password, role, role_id, hashed_password, is_active, created_at) VALUES (?, ?, NULL, 'admin', ?, ?, 1, ?)",
            (tenant_id, payload.admin_username.strip(), get_system_role_id(conn, "admin"), hash_password(payload.admin_password), utc_now_iso()),
        )
        conn.commit()

    return {"status": "tenant_created", "tenant_id": tenant_id, "tenant_code": tenant_code, "business_name": payload.business_name.strip(), "plan_type": plan_type, "admin_username": payload.admin_username.strip()}


@app.post("/login", dependencies=[Depends(rate_limit("login", LOGIN_RATE_LIMIT))])
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    tenant_code = get_requested_tenant_code(request)
    user = authenticate_user(form_data.username, form_data.password, tenant_code=tenant_code)
    if not user:
        log_event(logging.WARNING, "login_failed", username=form_data.username, tenant_code=tenant_code or "", client_ip=get_client_ip(request))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password", headers={"WWW-Authenticate": "Bearer"})

    token, expire = create_access_token({"sub": user["username"], "user_id": user["user_id"], "role": user["role"], "tenant_id": user["tenant_id"], "tenant_code": user["tenant_code"]})
    log_event(logging.INFO, "login_success", username=user["username"], role=user["role"], tenant_id=user["tenant_id"], tenant_code=user["tenant_code"], client_ip=get_client_ip(request))
    return {"access_token": token, "token_type": "bearer", "expires_at": expire.replace(tzinfo=None).isoformat(), "username": user["username"], "role": user["role"], "tenant_id": user["tenant_id"], "tenant_code": user["tenant_code"], "business_name": user["business_name"], "plan_type": user["plan_type"], "permissions": user["permissions"]}


@app.get("/auth/me", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def auth_me(current_user=Depends(get_current_user)):
    return current_user


@app.get("/tenant/me", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def tenant_me(current_user=Depends(get_current_user)):
    with get_connection() as conn:
        usage = tenant_usage_snapshot(conn, current_user["tenant_id"], current_user["plan_type"])
    return {"tenant_id": current_user["tenant_id"], "tenant_code": current_user["tenant_code"], "business_name": current_user["business_name"], "plan_type": current_user["plan_type"], "plan_limits": current_user["plan_limits"], "usage": usage, "role": current_user["role"], "permissions": current_user["permissions"]}


@app.get("/tenant/status", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def tenant_status(current_user=Depends(get_current_user)):
    tenant_id = current_user["tenant_id"]
    with get_connection() as conn:
        usage = tenant_usage_snapshot(conn, tenant_id, current_user["plan_type"])
        sales_count = int(conn.execute("SELECT COUNT(*) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
        purchase_count = int(conn.execute("SELECT COUNT(*) FROM purchases WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
        expense_count = int(conn.execute("SELECT COUNT(*) FROM expenses WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
        last_sale_at = conn.execute("SELECT MAX(sale_date) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
        last_purchase_at = conn.execute("SELECT MAX(purchase_date) FROM purchases WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
        last_expense_at = conn.execute("SELECT MAX(expense_date) FROM expenses WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
    return {
        "tenant_code": current_user["tenant_code"],
        "business_name": current_user["business_name"],
        "plan_type": current_user["plan_type"],
        "usage": usage,
        "activity": {
            "sales_count": sales_count,
            "purchase_count": purchase_count,
            "expense_count": expense_count,
            "last_sale_at": last_sale_at,
            "last_purchase_at": last_purchase_at,
            "last_expense_at": last_expense_at,
        },
    }


@app.get("/rbac/permissions", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def get_permissions(current_user=Depends(require_permission("manage_users"))):
    return {"data": [{"key": key, "description": desc} for key, desc in sorted(PERMISSIONS.items())]}


@app.get("/rbac/roles", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def get_roles(current_user=Depends(require_permission("manage_users"))):
    with get_connection() as conn:
        rows = conn.execute("SELECT r.id, r.name, r.description, r.is_system FROM roles r WHERE r.tenant_id IS NULL OR r.tenant_id=? ORDER BY r.is_system DESC, r.name ASC", (current_user["tenant_id"],)).fetchall()
        payload = []
        for row in rows:
            payload.append({"id": int(row["id"]), "name": row["name"], "description": row["description"], "is_system": bool(row["is_system"]), "permissions": load_permissions_for_role(conn, int(row["id"]))})
    return {"data": payload}


@app.get("/tenant/users", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def list_tenant_users(current_user=Depends(require_permission("manage_users"))):
    with get_connection() as conn:
        rows = conn.execute("SELECT u.id, u.username, u.role, u.is_active, u.created_at, r.name AS role_name FROM users u LEFT JOIN roles r ON r.id=u.role_id WHERE u.tenant_id=? ORDER BY u.username ASC", (current_user["tenant_id"],)).fetchall()
    return {"count": len(rows), "data": [{"id": int(row["id"]), "username": row["username"], "role": (row["role_name"] or row["role"] or "cashier").lower(), "is_active": bool(row["is_active"]), "created_at": row["created_at"]} for row in rows]}


@app.post("/tenant/users", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def create_tenant_user(payload: TenantUserPayload, current_user=Depends(require_permission("manage_users"))):
    role_name = payload.role_name.strip().lower()
    with get_connection() as conn:
        ensure_plan_capacity(conn, current_user["tenant_id"], current_user["plan_type"], "max_users")
        existing = conn.execute("SELECT id FROM users WHERE tenant_id=? AND LOWER(username)=LOWER(?)", (current_user["tenant_id"], payload.username.strip())).fetchone()
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists in this tenant.")
        role_id = get_system_role_id(conn, role_name)
        if role_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown role.")
        conn.execute("INSERT INTO users (tenant_id, username, password, role, role_id, hashed_password, is_active, created_at) VALUES (?, ?, NULL, ?, ?, ?, ?, ?)", (current_user["tenant_id"], payload.username.strip(), role_name, role_id, hash_password(payload.password), int(payload.is_active), utc_now_iso()))
        conn.commit()
    return {"status": "created", "username": payload.username.strip(), "role": role_name}

@app.get("/inventory/secure-list", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def get_inventory(current_user=Depends(require_permission("view_inventory"))):
    with get_connection() as conn:
        rows = conn.execute("SELECT id, COALESCE(barcode, ''), COALESCE(name, ''), COALESCE(category, ''), COALESCE(quantity, 0), COALESCE(cost_price, 0), COALESCE(retail_price, 0) FROM products WHERE tenant_id=? ORDER BY name", (current_user["tenant_id"],)).fetchall()
    return {"status": "Access Granted", "user": current_user["username"], "tenant_code": current_user["tenant_code"], "count": len(rows), "data": [tuple(row) for row in rows]}


@app.post("/inventory/products", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def upsert_inventory_product(payload: ProductUpsertPayload, current_user=Depends(require_permission("manage_inventory"))):
    barcode = payload.barcode.strip()
    if not barcode:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Barcode is required.")

    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM products WHERE tenant_id=? AND barcode=?", (current_user["tenant_id"], barcode)).fetchone()
        if existing is None:
            ensure_plan_capacity(conn, current_user["tenant_id"], current_user["plan_type"], "max_products")
        product_id, quantity = upsert_product_for_tenant(conn, current_user["tenant_id"], barcode, payload.name.strip(), category=payload.category.strip(), quantity_absolute=payload.quantity, cost_price=payload.cost_price, retail_price=payload.retail_price)
        conn.commit()
    return {"status": "saved", "product_id": product_id, "barcode": barcode, "quantity": quantity}


@app.get("/dashboard/summary", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def dashboard_summary(current_user=Depends(require_permission("view_dashboard"))):
    with get_connection() as conn:
        revenue, cost = conn.execute("SELECT COALESCE(SUM(total_revenue), 0), COALESCE(SUM(total_cost), 0) FROM sales WHERE tenant_id=?", (current_user["tenant_id"],)).fetchone()
        expenses = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE tenant_id=?", (current_user["tenant_id"],)).fetchone()[0]
    return {"revenue": float(revenue or 0), "cost_of_goods": float(cost or 0), "expenses": float(expenses or 0), "net_profit": float((revenue or 0) - (cost or 0) - (expenses or 0)), "tenant_code": current_user["tenant_code"], "requested_by": current_user["username"]}


@app.get("/dashboard/executive", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def executive_dashboard(current_user=Depends(require_permission("view_dashboard")), _plan=Depends(require_plan_feature("executive_dashboard"))):
    with get_connection() as conn:
        tenant_id = current_user["tenant_id"]
        gmv = float(conn.execute("SELECT COALESCE(SUM(total_revenue), 0) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
        cogs = float(conn.execute("SELECT COALESCE(SUM(total_cost), 0) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
        inventory_rows = conn.execute("SELECT COALESCE(quantity, 0), COALESCE(cost_price, 0) FROM products WHERE tenant_id=?", (tenant_id,)).fetchall()
        inventory_value = sum(float(row[0] or 0) * float(row[1] or 0) for row in inventory_rows)
        inventory_turnover = float(cogs / inventory_value) if inventory_value > 0 else 0.0
        physical_rows = conn.execute("SELECT pc.barcode, pc.physical_quantity, p.quantity, p.cost_price FROM physical_counts pc LEFT JOIN products p ON p.tenant_id=pc.tenant_id AND p.barcode=pc.barcode WHERE pc.tenant_id=?", (tenant_id,)).fetchall()
        shrinkage_book_value = 0.0
        shrinkage_gap_value = 0.0
        for row in physical_rows:
            system_qty = int(row["quantity"] or 0)
            physical_qty = int(row["physical_quantity"] or 0)
            unit_cost = float(row["cost_price"] or 0)
            shrinkage_book_value += max(system_qty, 0) * unit_cost
            shrinkage_gap_value += max(system_qty - physical_qty, 0) * unit_cost
        shrinkage_rate = float((shrinkage_gap_value / shrinkage_book_value) * 100) if shrinkage_book_value > 0 else 0.0
        branch_rows = conn.execute("SELECT COALESCE(branch_id, 0) AS branch_id, COALESCE(SUM(total_revenue), 0) AS gmv FROM sales WHERE tenant_id=? GROUP BY COALESCE(branch_id, 0) ORDER BY gmv DESC", (tenant_id,)).fetchall()
    return {"tenant_code": current_user["tenant_code"], "business_name": current_user["business_name"], "kpis": {"gmv": round(gmv, 2), "inventory_turnover": round(inventory_turnover, 4), "shrinkage_rate_percent": round(shrinkage_rate, 4), "inventory_value": round(inventory_value, 2), "cogs": round(cogs, 2)}, "branch_gmv": [{"branch_id": int(row["branch_id"]), "gmv": round(float(row["gmv"] or 0), 2)} for row in branch_rows]}


@app.post("/inventory/physical-counts", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def record_physical_count(payload: PhysicalCountPayload, current_user=Depends(require_permission("manage_inventory"))):
    counted_at = payload.counted_at or utc_now_iso()
    with get_connection() as conn:
        product = conn.execute("SELECT id FROM products WHERE tenant_id=? AND barcode=?", (current_user["tenant_id"], payload.barcode.strip())).fetchone()
        conn.execute("INSERT INTO physical_counts (tenant_id, product_id, barcode, physical_quantity, counted_at) VALUES (?, ?, ?, ?, ?)", (current_user["tenant_id"], int(product["id"]) if product else None, payload.barcode.strip(), payload.physical_quantity, counted_at))
        conn.commit()
    return {"status": "recorded", "barcode": payload.barcode.strip(), "counted_at": counted_at}


@app.get("/analytics/activity-heatmap", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def activity_heatmap(current_user=Depends(require_permission("view_heatmap")), _plan=Depends(require_plan_feature("activity_heatmap"))):
    weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    matrix = [[{"count": 0, "revenue": 0.0} for _ in range(24)] for _ in range(7)]
    with get_connection() as conn:
        rows = conn.execute("SELECT sale_date, total_revenue FROM sales WHERE tenant_id=?", (current_user["tenant_id"],)).fetchall()
    for row in rows:
        try:
            dt = datetime.fromisoformat((row["sale_date"] or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        bucket = matrix[dt.weekday()][dt.hour]
        bucket["count"] += 1
        bucket["revenue"] = round(bucket["revenue"] + float(row["total_revenue"] or 0), 2)
    return {"tenant_code": current_user["tenant_code"], "days": weekday_names, "hours": list(range(24)), "heatmap": matrix}


@app.post("/tenant/api-key/rotate", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def rotate_api_key(current_user=Depends(require_permission("manage_api_keys")), _plan=Depends(require_plan_feature("api_keys"))):
    new_key = generate_api_key()
    with get_connection() as conn:
        conn.execute("UPDATE tenants SET api_key=? WHERE id=?", (new_key, current_user["tenant_id"]))
        conn.commit()
    return {"status": "rotated", "api_key": new_key, "tenant_code": current_user["tenant_code"]}


@app.get("/ops/tenants/status", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def ops_tenants_status(_ops=Depends(require_ops_key)):
    with get_connection() as conn:
        tenant_rows = conn.execute(
            "SELECT id, code, business_name, plan_type, status, created_at FROM tenants ORDER BY created_at ASC"
        ).fetchall()
        data = []
        for row in tenant_rows:
            tenant_id = row["id"]
            users = count_tenant_users(conn, tenant_id)
            products = count_tenant_products(conn, tenant_id)
            sales_count = int(conn.execute("SELECT COUNT(*) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
            revenue = float(conn.execute("SELECT COALESCE(SUM(total_revenue), 0) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0] or 0)
            last_sale_at = conn.execute("SELECT MAX(sale_date) FROM sales WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
            data.append(
                {
                    "tenant_id": tenant_id,
                    "tenant_code": row["code"],
                    "business_name": row["business_name"],
                    "plan_type": normalize_plan(row["plan_type"] or "FREE"),
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "users": users,
                    "products": products,
                    "sales_count": sales_count,
                    "revenue": round(revenue, 2),
                    "last_sale_at": last_sale_at,
                }
            )
    return {"count": len(data), "data": data, "generated_at": utc_now_iso()}


@app.get("/integrations/inventory", dependencies=[Depends(rate_limit("read", READ_RATE_LIMIT))])
def integration_inventory(api_tenant=Depends(get_api_key_tenant)):
    with get_connection() as conn:
        rows = conn.execute("SELECT id, barcode, name, category, quantity, cost_price, retail_price FROM products WHERE tenant_id=? ORDER BY name", (api_tenant["tenant_id"],)).fetchall()
    return {"tenant_code": api_tenant["tenant_code"], "count": len(rows), "data": [tuple(row) for row in rows]}


@app.post("/sales/secure", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def secure_sale(payload: SalePayload, current_user=Depends(require_permission("record_sale"))):
    qty_sold = max(int(payload.qty_sold or 1), 1)
    with get_connection() as conn:
        product = resolve_tenant_product(conn, current_user["tenant_id"], payload.product_id, payload.barcode.strip())
        resolved_product_id = int(product["id"]) if product else None
        if product:
            new_qty = max(int(product["quantity"] or 0) - qty_sold, 0)
            conn.execute("UPDATE products SET quantity=? WHERE id=?", (new_qty, resolved_product_id))
        conn.execute("INSERT INTO sales (tenant_id, product_id, barcode, branch_id, qty_sold, total_revenue, total_cost, payment_type, customer_name, sale_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (current_user["tenant_id"], resolved_product_id, payload.barcode.strip(), payload.branch_id, qty_sold, payload.total_revenue, payload.total_cost, payload.payment_type, payload.customer_name, payload.sale_date))
        conn.commit()
    log_event(logging.INFO, "sale_recorded", username=current_user["username"], role=current_user["role"], tenant_id=current_user["tenant_id"], product_id=resolved_product_id, qty_sold=qty_sold, payment_type=payload.payment_type, branch_id=payload.branch_id)
    return {"status": "recorded", "record_type": "sale", "user": current_user["username"], "tenant_code": current_user["tenant_code"], "product_id": resolved_product_id}


@app.post("/purchases/secure", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def secure_purchase(payload: PurchasePayload, current_user=Depends(require_permission("record_purchase"))):
    barcode = payload.barcode.strip()
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM products WHERE tenant_id=? AND barcode=?", (current_user["tenant_id"], barcode)).fetchone()
        if existing is None:
            ensure_plan_capacity(conn, current_user["tenant_id"], current_user["plan_type"], "max_products")
        resolved_product_id, new_quantity = upsert_product_for_tenant(conn, current_user["tenant_id"], barcode, payload.product_name.strip(), quantity_delta=int(payload.qty_added or 0), cost_price=payload.unit_cost, retail_price=0.0)
        conn.execute("INSERT INTO purchases (tenant_id, product_id, barcode, product_name, qty_added, unit_cost, total_cost, payment_type, supplier_name, notes, purchase_date, branch_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (current_user["tenant_id"], resolved_product_id, barcode, payload.product_name, payload.qty_added, payload.unit_cost, payload.total_cost, payload.payment_type, payload.supplier_name, payload.notes, payload.purchase_date, payload.branch_id))
        conn.commit()
    log_event(logging.INFO, "purchase_recorded", username=current_user["username"], role=current_user["role"], tenant_id=current_user["tenant_id"], product_id=resolved_product_id, qty_added=payload.qty_added, supplier_name=payload.supplier_name, branch_id=payload.branch_id)
    return {"status": "recorded", "record_type": "purchase", "user": current_user["username"], "tenant_code": current_user["tenant_code"], "product_id": resolved_product_id, "quantity_after_sync": new_quantity}


@app.post("/expenses/secure", dependencies=[Depends(rate_limit("write", WRITE_RATE_LIMIT))])
def secure_expense(payload: ExpensePayload, current_user=Depends(require_permission("record_expense"))):
    with get_connection() as conn:
        conn.execute("INSERT INTO expenses (tenant_id, category, amount, note, expense_date, branch_id) VALUES (?, ?, ?, ?, ?, ?)", (current_user["tenant_id"], payload.category, payload.amount, payload.note, payload.expense_date, payload.branch_id))
        conn.commit()
    log_event(logging.INFO, "expense_recorded", username=current_user["username"], role=current_user["role"], tenant_id=current_user["tenant_id"], category=payload.category, amount=payload.amount, branch_id=payload.branch_id)
    return {"status": "recorded", "record_type": "expense", "user": current_user["username"], "tenant_code": current_user["tenant_code"]}

import sqlite3

db_path = 'inventory.db'

try:
    with sqlite3.connect(db_path) as conn:
        # Check if users table exists before attempting repair
        table_exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()

        if not table_exists:
            print("ℹ️ Note: 'users' table does not exist yet. Run actions.py to initialize the database.")
        else:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}

            if 'role' not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'cashier'")
                print("✅ Success: 'role' column added to the users table.")
            else:
                print("ℹ️ Note: The 'role' column already exists.")

            conn.execute("UPDATE users SET role='admin' WHERE username='admin' AND (role IS NULL OR role='')")
            print("✅ Success: Admin role verified.")

except sqlite3.OperationalError as e:
    print(f"❌ Error: {e}")

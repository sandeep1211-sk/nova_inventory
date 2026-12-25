import sqlite3
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def get_data_dir():
    """Persistent data folder. Railway sets RAILWAY_VOLUME_MOUNT_PATH automatically when a Volume is mounted."""
    return (
        os.environ.get("DATA_DIR")
        or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
        or os.path.join(BASE_DIR, "instance")
    )


def is_persistent():
    return bool(os.environ.get("DB_PATH") or os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH"))


DATA_DIR = get_data_dir()
DB_PATH = os.environ.get("DB_PATH") or os.path.join(DATA_DIR, "inventory.db")


def get_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = get_db()
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS branches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            branch_name TEXT NOT NULL UNIQUE,
            location TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL UNIQUE,
            device_name TEXT NOT NULL,
            category TEXT DEFAULT '',
            qr_code TEXT NOT NULL UNIQUE,
            branch_id INTEGER,
            status TEXT NOT NULL DEFAULT 'Available',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (branch_id) REFERENCES branches(id)
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            event_name TEXT NOT NULL,
            event_date TEXT,
            location TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Upcoming',
            owner_name TEXT NOT NULL DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS allocations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            issue_date TEXT,
            return_date TEXT,
            allocation_status TEXT NOT NULL DEFAULT 'Issued',
            issued_branch INTEGER,
            received_branch INTEGER,
            issued_by TEXT DEFAULT '',
            received_by TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            FOREIGN KEY (device_id) REFERENCES devices(id),
            FOREIGN KEY (event_id) REFERENCES events(id),
            FOREIGN KEY (issued_branch) REFERENCES branches(id),
            FOREIGN KEY (received_branch) REFERENCES branches(id)
        );

        CREATE TABLE IF NOT EXISTS movement_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER NOT NULL,
            event_id INTEGER,
            transaction_type TEXT NOT NULL,
            previous_status TEXT,
            new_status TEXT,
            branch_id INTEGER,
            operator_name TEXT DEFAULT 'System',
            transaction_timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
            remarks TEXT DEFAULT '',
            FOREIGN KEY (device_id) REFERENCES devices(id),
            FOREIGN KEY (event_id) REFERENCES events(id),
            FOREIGN KEY (branch_id) REFERENCES branches(id)
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'operator',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS volunteers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            mobile TEXT NOT NULL UNIQUE,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_login TEXT,
            approved INTEGER NOT NULL DEFAULT 0,
            approved_at TEXT,
            approved_by TEXT DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS otp_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mobile TEXT NOT NULL,
            otp TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            used INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS volunteer_sessions (
            token TEXT PRIMARY KEY,
            volunteer_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            mobile TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY (volunteer_id) REFERENCES volunteers(id)
        );

        CREATE TABLE IF NOT EXISTS challans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            challan_no TEXT NOT NULL UNIQUE,
            transaction_type TEXT NOT NULL,
            event_id INTEGER,
            event_code TEXT DEFAULT '',
            event_name TEXT DEFAULT '',
            event_location TEXT DEFAULT '',
            event_owner TEXT DEFAULT '',
            volunteer_id INTEGER,
            volunteer_name TEXT NOT NULL,
            volunteer_mobile TEXT NOT NULL,
            branch_name TEXT DEFAULT '',
            device_count INTEGER NOT NULL DEFAULT 0,
            details TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_devices_qr ON devices(qr_code);
        CREATE INDEX IF NOT EXISTS idx_devices_status ON devices(status);
        CREATE INDEX IF NOT EXISTS idx_allocations_device ON allocations(device_id);
        CREATE INDEX IF NOT EXISTS idx_allocations_event ON allocations(event_id);
        CREATE INDEX IF NOT EXISTS idx_allocations_status ON allocations(allocation_status);
        CREATE INDEX IF NOT EXISTS idx_movement_device ON movement_history(device_id);
        """
    )

    # Migration: add owner_name to existing databases created before event ownership
    cols = {r["name"] for r in cur.execute("PRAGMA table_info(events)").fetchall()}
    if "owner_name" not in cols:
        cur.execute("ALTER TABLE events ADD COLUMN owner_name TEXT NOT NULL DEFAULT ''")

    # Migration: volunteer admin-approval flag (pre-existing volunteers are grandfathered in)
    vcols = {r["name"] for r in cur.execute("PRAGMA table_info(volunteers)").fetchall()}
    if "approved" not in vcols:
        cur.execute("ALTER TABLE volunteers ADD COLUMN approved INTEGER NOT NULL DEFAULT 0")
        cur.execute("UPDATE volunteers SET approved=1")
    if "approved_at" not in vcols:
        cur.execute("ALTER TABLE volunteers ADD COLUMN approved_at TEXT")
    if "approved_by" not in vcols:
        cur.execute("ALTER TABLE volunteers ADD COLUMN approved_by TEXT DEFAULT ''")

    # Migration: store the event's area/location on each challan
    chcols = {r["name"] for r in cur.execute("PRAGMA table_info(challans)").fetchall()}
    if "event_location" not in chcols:
        cur.execute("ALTER TABLE challans ADD COLUMN event_location TEXT NOT NULL DEFAULT ''")
        cur.execute("""UPDATE challans SET event_location =
                       COALESCE((SELECT e.location FROM events e WHERE e.id=challans.event_id), '')""")

    # Rename legacy default branches to NovaRace office areas
    for old_name, new_name in [("Main Office", "Bangalore Office"), ("Area A", "Sivagiri Office")]:
        old = cur.execute("SELECT id FROM branches WHERE branch_name=?", (old_name,)).fetchone()
        target = cur.execute("SELECT id FROM branches WHERE branch_name=?", (new_name,)).fetchone()
        if old and not target:
            cur.execute("UPDATE branches SET branch_name=?, location=? WHERE id=?", (new_name, new_name, old["id"]))

    # Seed default office branches if none
    cur.execute("SELECT COUNT(*) AS c FROM branches")
    if cur.fetchone()["c"] == 0:
        cur.executemany(
            "INSERT INTO branches (branch_name, location) VALUES (?, ?)",
            [
                ("Bangalore Office", "Bangalore Office"),
                ("Sivagiri Office", "Sivagiri Office"),
            ],
        )

    conn.commit()
    conn.close()


def now_ts():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def row_to_dict(row):
    if row is None:
        return None
    return dict(row)


def rows_to_dicts(rows):
    return [dict(r) for r in rows]

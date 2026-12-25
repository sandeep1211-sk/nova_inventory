import os
import re
import sqlite3
from datetime import datetime
from flask import Flask, after_this_request, render_template, request, jsonify, send_file
from werkzeug.utils import secure_filename
from openpyxl import Workbook, load_workbook

from database import get_db, init_db, now_ts, rows_to_dicts, row_to_dict, get_data_dir, is_persistent, DB_PATH
from volunteer import volunteer_bp

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# In production (Railway), attach a Volume: DATA_DIR/RAILWAY_VOLUME_MOUNT_PATH is used automatically.
DATA_DIR = get_data_dir()
UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or os.path.join(DATA_DIR, "uploads")
EXPORT_FOLDER = os.environ.get("EXPORT_FOLDER") or os.path.join(DATA_DIR, "exports")

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["EXPORT_FOLDER"] = EXPORT_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.register_blueprint(volunteer_bp)


@app.context_processor
def inject_pending_volunteers():
    try:
        conn = get_db()
        count = conn.execute("SELECT COUNT(*) c FROM volunteers WHERE approved=0").fetchone()["c"]
        conn.close()
    except Exception:
        count = 0
    return {"pending_volunteers": count}

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(EXPORT_FOLDER, exist_ok=True)

# Allow the standalone mobile_scanner.html file (opened directly or from another origin)
# to call this Flask API over the local Wi-Fi network.
@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Accept"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    return response


ALLOWED_STATUSES = {"Available", "At Event", "Reserved", "Under Maintenance", "Damaged", "Missing"}


def parse_date(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip()
    if not s or s.lower() == "nan":
        return ""
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    # Try ISO-like / loose parsing
    try:
        from dateutil.parser import parse as dtparse  # optional
        return dtparse(s, dayfirst=True).strftime("%Y-%m-%d")
    except Exception:
        return s


def normalize_status(status):
    s = str(status or "").strip()
    if not s:
        return "Available"
    mapping = {
        "available": "Available",
        "at event": "At Event",
        "atevent": "At Event",
        "reserved": "Reserved",
        "under maintenance": "Under Maintenance",
        "maintenance": "Under Maintenance",
        "damaged": "Damaged",
        "missing": "Missing",
    }
    return mapping.get(s.lower(), s)


# Flexible column names accepted in uploaded Excel sheets for the event owner / person
OWNER_COLUMNS = (
    "Owner", "Owner Name", "Event Owner", "Event Incharge", "In Charge",
    "Person In Charge", "Incharge", "Person", "Scanned By", "Scanner",
    "Operator", "Operator Name",
)


def extract_owner(row):
    """Pick the owner/person name from a row using any supported Excel column spelling."""
    lookup = {str(k).strip().lower(): v for k, v in row.items()}
    for col in OWNER_COLUMNS:
        val = str(lookup.get(col.lower(), "") or "").strip()
        if val and val.lower() != "nan":
            return val
    return ""


def get_or_create_branch(conn, branch_name):
    name = str(branch_name or "").strip() or "Bangalore Office"
    cur = conn.execute("SELECT id FROM branches WHERE lower(branch_name)=lower(?)", (name,))
    row = cur.fetchone()
    if row:
        return row["id"]
    cur = conn.execute("INSERT INTO branches (branch_name, location) VALUES (?, '')", (name,))
    return cur.lastrowid


def device_with_branch(conn, device_id=None, qr_code=None):
    query = """
        SELECT d.*, b.branch_name,
        (SELECT e.event_name FROM allocations a
         JOIN events e ON e.id = a.event_id
         WHERE a.device_id = d.id AND a.allocation_status = 'Issued'
         ORDER BY a.id DESC LIMIT 1) AS assigned_event_name,
        (SELECT e.event_id FROM allocations a
         JOIN events e ON e.id = a.event_id
         WHERE a.device_id = d.id AND a.allocation_status = 'Issued'
         ORDER BY a.id DESC LIMIT 1) AS assigned_event_code,
        (SELECT a.event_id FROM allocations a
         WHERE a.device_id = d.id AND a.allocation_status = 'Issued'
         ORDER BY a.id DESC LIMIT 1) AS assigned_event_db_id,
        (SELECT a.id FROM allocations a
         WHERE a.device_id = d.id AND a.allocation_status = 'Issued'
         ORDER BY a.id DESC LIMIT 1) AS active_allocation_id,
        (SELECT a.issue_date FROM allocations a
         WHERE a.device_id = d.id AND a.allocation_status = 'Issued'
         ORDER BY a.id DESC LIMIT 1) AS issue_date
        FROM devices d
        LEFT JOIN branches b ON b.id = d.branch_id
    """
    if device_id is not None:
        row = conn.execute(query + " WHERE d.device_id = ?", (device_id,)).fetchone()
    elif qr_code is not None:
        row = conn.execute(query + " WHERE lower(d.qr_code) = lower(?)", (qr_code,)).fetchone()
    else:
        return None
    return row_to_dict(row)


# -------------------- PAGE ROUTES --------------------
@app.route("/")
def dashboard_page():
    return render_template("dashboard.html", active_page="dashboard")

@app.route("/inventory")
def inventory_page():
    return render_template("inventory.html", active_page="inventory")

@app.route("/events")
def events_page():
    return render_template("events.html", active_page="events")

@app.route("/outward-scan")
def outward_scan_page():
    return render_template("outward_scan.html", active_page="outward")


@app.route("/mobile-scanner")
def mobile_scanner_page():
    """Serve the standalone single-file mobile QR scanner HTML."""
    return send_file(os.path.join(BASE_DIR, "mobile_scanner.html"))

@app.route("/return-scan")
def return_scan_page():
    return render_template("return_scan.html", active_page="return")

@app.route("/event-tracking")
def event_tracking_page():
    return render_template("event_tracking.html", active_page="tracking")

@app.route("/movement-history")
def movement_history_page():
    return render_template("movement_history.html", active_page="history")

@app.route("/branches")
def branches_page():
    return render_template("branches.html", active_page="branches")

@app.route("/reports")
def reports_page():
    return render_template("reports.html", active_page="reports")


# -------------------- DASHBOARD API --------------------
@app.route("/api/dashboard")
def api_dashboard():
    conn = get_db()
    totals = {
        "total_devices": conn.execute("SELECT COUNT(*) c FROM devices").fetchone()["c"],
        "available_devices": conn.execute("SELECT COUNT(*) c FROM devices WHERE status='Available'").fetchone()["c"],
        "at_event_devices": conn.execute("SELECT COUNT(*) c FROM devices WHERE status='At Event'").fetchone()["c"],
        "reserved_devices": conn.execute("SELECT COUNT(*) c FROM devices WHERE status='Reserved'").fetchone()["c"],
        "maintenance_devices": conn.execute("SELECT COUNT(*) c FROM devices WHERE status='Under Maintenance'").fetchone()["c"],
        "damaged_devices": conn.execute("SELECT COUNT(*) c FROM devices WHERE status='Damaged'").fetchone()["c"],
        "missing_devices": conn.execute("SELECT COUNT(*) c FROM devices WHERE status='Missing'").fetchone()["c"],
        "active_events": conn.execute("SELECT COUNT(*) c FROM events WHERE status IN ('Upcoming','Ongoing')").fetchone()["c"],
    }
    recent_movements = rows_to_dicts(conn.execute("""
        SELECT mh.*, d.device_id AS device_code, d.device_name, d.qr_code,
               e.event_name, e.event_id AS event_code, e.owner_name AS event_owner, b.branch_name
        FROM movement_history mh
        JOIN devices d ON d.id = mh.device_id
        LEFT JOIN events e ON e.id = mh.event_id
        LEFT JOIN branches b ON b.id = mh.branch_id
        ORDER BY mh.id DESC LIMIT 10
    """).fetchall())
    running_events = rows_to_dicts(conn.execute("""
        SELECT e.*,
          (SELECT COUNT(*) FROM allocations a WHERE a.event_id=e.id AND a.allocation_status='Issued') AS issued_count,
          (SELECT COUNT(*) FROM allocations a WHERE a.event_id=e.id AND a.allocation_status='Returned') AS returned_count
        FROM events e WHERE e.status IN ('Upcoming','Ongoing')
        ORDER BY e.event_date ASC, e.id DESC LIMIT 10
    """).fetchall())
    recently_returned = rows_to_dicts(conn.execute("""
        SELECT a.*, d.device_id AS device_code, d.device_name, d.qr_code, e.event_name, e.event_id AS event_code
        FROM allocations a
        JOIN devices d ON d.id = a.device_id
        JOIN events e ON e.id = a.event_id
        WHERE a.allocation_status='Returned'
        ORDER BY a.return_date DESC, a.id DESC LIMIT 10
    """).fetchall())
    category_dist = rows_to_dicts(conn.execute("""
        SELECT COALESCE(NULLIF(category,''),'Uncategorized') AS category, COUNT(*) AS count
        FROM devices GROUP BY category ORDER BY count DESC
    """).fetchall())
    event_allocation = rows_to_dicts(conn.execute("""
        SELECT e.event_name, e.event_id AS event_code,
               SUM(CASE WHEN a.allocation_status='Issued' THEN 1 ELSE 0 END) AS issued,
               SUM(CASE WHEN a.allocation_status='Returned' THEN 1 ELSE 0 END) AS returned
        FROM events e
        LEFT JOIN allocations a ON a.event_id = e.id
        GROUP BY e.id
        HAVING (issued + returned) > 0
        ORDER BY issued DESC LIMIT 10
    """).fetchall())
    conn.close()
    return jsonify({"totals": totals, "recent_movements": recent_movements, "running_events": running_events,
                    "recently_returned": recently_returned, "category_dist": category_dist, "event_allocation": event_allocation})


# -------------------- BRANCHES API --------------------
@app.route("/api/branches", methods=["GET", "POST"])
def api_branches():
    conn = get_db()
    if request.method == "POST":
        data = request.get_json(force=True)
        name = (data.get("branch_name") or "").strip()
        location = (data.get("location") or "").strip()
        if not name:
            conn.close()
            return jsonify({"ok": False, "error": "Branch name is required"}), 400
        try:
            conn.execute("INSERT INTO branches (branch_name, location) VALUES (?, ?)", (name, location))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close()
            return jsonify({"ok": False, "error": "Branch already exists"}), 400
        conn.close()
        return jsonify({"ok": True})
    rows = rows_to_dicts(conn.execute("""
        SELECT b.*,
          (SELECT COUNT(*) FROM devices d WHERE d.branch_id=b.id) AS device_count,
          (SELECT COUNT(*) FROM devices d WHERE d.branch_id=b.id AND d.status='Available') AS available_count,
          (SELECT COUNT(*) FROM devices d WHERE d.branch_id=b.id AND d.status='At Event') AS at_event_count
        FROM branches b ORDER BY b.branch_name
    """).fetchall())
    conn.close()
    return jsonify(rows)


@app.route("/api/branches/<int:branch_id>", methods=["PUT", "DELETE"])
def api_branch_detail(branch_id):
    conn = get_db()
    if request.method == "PUT":
        data = request.get_json(force=True)
        name = (data.get("branch_name") or "").strip()
        location = (data.get("location") or "").strip()
        if not name:
            conn.close()
            return jsonify({"ok": False, "error": "Branch name is required"}), 400
        try:
            conn.execute("UPDATE branches SET branch_name=?, location=? WHERE id=?", (name, location, branch_id))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close()
            return jsonify({"ok": False, "error": "Branch name already exists"}), 400
        conn.close()
        return jsonify({"ok": True})
    in_use = conn.execute("SELECT COUNT(*) c FROM devices WHERE branch_id=?", (branch_id,)).fetchone()["c"]
    if in_use > 0:
        conn.close()
        return jsonify({"ok": False, "error": "Cannot delete branch with assigned devices"}), 400
    conn.execute("DELETE FROM branches WHERE id=?", (branch_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# -------------------- DEVICES / INVENTORY API --------------------
@app.route("/api/devices")
def api_devices():
    conn = get_db()
    q = (request.args.get("q") or "").strip().lower()
    status = (request.args.get("status") or "").strip()
    category = (request.args.get("category") or "").strip()
    branch_id = (request.args.get("branch_id") or "").strip()
    sql = """
        SELECT d.*, b.branch_name,
        (SELECT e.event_name FROM allocations a JOIN events e ON e.id=a.event_id
         WHERE a.device_id=d.id AND a.allocation_status='Issued' ORDER BY a.id DESC LIMIT 1) AS assigned_event
        FROM devices d LEFT JOIN branches b ON b.id = d.branch_id WHERE 1=1
    """
    params = []
    if q:
        sql += " AND (lower(d.device_id) LIKE ? OR lower(d.device_name) LIKE ? OR lower(d.qr_code) LIKE ? OR lower(d.category) LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like, like, like])
    if status:
        sql += " AND d.status = ?"; params.append(status)
    if category:
        sql += " AND d.category = ?"; params.append(category)
    if branch_id:
        sql += " AND d.branch_id = ?"; params.append(branch_id)
    sql += " ORDER BY d.updated_at DESC, d.id DESC"
    rows = rows_to_dicts(conn.execute(sql, params).fetchall())
    conn.close()
    return jsonify(rows)


@app.route("/api/devices/meta")
def api_devices_meta():
    conn = get_db()
    categories = [r["category"] for r in conn.execute(
        "SELECT DISTINCT category FROM devices WHERE category IS NOT NULL AND category != '' ORDER BY category").fetchall()]
    conn.close()
    return jsonify({"categories": categories, "statuses": ["Available", "At Event", "Reserved", "Under Maintenance", "Damaged", "Missing"]})


# Short prefixes used when auto-generating unique Device IDs by device type/name.
# Add more entries here for your equipment types; unknown names fall back to 3 letters.
DEVICE_PREFIXES = {
    "ubidium": "UBD",
    "decoder": "DEC",
    "track box": "TBX",
    "trackbox": "TBX",
    "trackbox sensor": "TBS",
    "gps": "GPS",
    "tag": "TAG",
    "watch": "WCH",
    "bib": "BIB",
    "scanner": "SCN",
    "tablet": "TBL",
    "timing device": "TMD",
}


def device_prefix(device_name, category=""):
    key = (device_name or "").strip().lower()
    if key in DEVICE_PREFIXES:
        return DEVICE_PREFIXES[key]
    cat = (category or "").strip().lower()
    if cat in DEVICE_PREFIXES:
        return DEVICE_PREFIXES[cat]
    words = re.findall(r"[A-Za-z0-9]+", key or cat)
    if not words:
        return "DEV"
    prefix = "".join(words).upper()[:3]
    return prefix or "DEV"


def generate_device_id(conn, device_name, category=""):
    """Return the next unique sequential Device ID for this device type (e.g. UBD1, UBD2)."""
    prefix = device_prefix(device_name, category)
    used = set()
    max_num = 0
    pattern = re.compile(r"^" + re.escape(prefix) + r"(\d+)$", re.IGNORECASE)
    for row in conn.execute("SELECT device_id FROM devices").fetchall():
        did = (row["device_id"] or "").strip()
        used.add(did)
        m = pattern.match(did)
        if m:
            max_num = max(max_num, int(m.group(1)))
    num = max_num + 1
    while f"{prefix}{num}" in used:
        num += 1
    return f"{prefix}{num}"


def generate_qr_code(conn, device_id, exclude_device_id=None):
    """Generate a unique QR Code string from the Device ID."""
    base = f"NR-{device_id}"
    candidate = base
    suffix = 2
    while True:
        sql = "SELECT id FROM devices WHERE qr_code = ?"
        params = [candidate]
        if exclude_device_id is not None:
            sql += " AND id != ?"
            params.append(exclude_device_id)
        if not conn.execute(sql, params).fetchone():
            return candidate
        candidate = f"{base}-{suffix}"
        suffix += 1


@app.route("/api/devices/next-id")
def api_devices_next_id():
    """Preview the next auto-generated Device ID and QR code for a device type."""
    device_name = (request.args.get("device_name") or request.args.get("name") or "").strip()
    category = (request.args.get("category") or "").strip()
    if not device_name and not category:
        return jsonify({"ok": False, "error": "Device name or category is required"}), 400
    conn = get_db()
    device_id = generate_device_id(conn, device_name, category)
    qr_code = generate_qr_code(conn, device_id)
    conn.close()
    return jsonify({"ok": True, "device_id": device_id, "qr_code": qr_code})


@app.route("/api/devices", methods=["POST"])
def api_devices_create():
    data = request.get_json(force=True)
    device_id = (data.get("device_id") or "").strip()
    device_name = (data.get("device_name") or "").strip()
    category = (data.get("category") or "").strip()
    qr_code = (data.get("qr_code") or "").strip()
    branch_id = data.get("branch_id")
    status = normalize_status(data.get("status") or "Available")
    if not device_name:
        return jsonify({"ok": False, "error": "Device Name is required"}), 400
    if status not in ALLOWED_STATUSES:
        return jsonify({"ok": False, "error": f"Invalid status: {status}"}), 400
    auto_id = (not device_id) or (device_id.upper() == "AUTO")
    auto_qr = not qr_code
    conn = get_db()
    try:
        # Serialize ID/QR generation so concurrent adds never get the same number.
        conn.execute("BEGIN IMMEDIATE")
        if branch_id in ("", None):
            row = conn.execute("SELECT id FROM branches ORDER BY id LIMIT 1").fetchone()
            branch_id = row["id"] if row else None
        if auto_id:
            device_id = generate_device_id(conn, device_name, category)
        if auto_qr:
            qr_code = generate_qr_code(conn, device_id)
        conn.execute("""INSERT INTO devices (device_id, device_name, category, qr_code, branch_id, status, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                     (device_id, device_name, category, qr_code, branch_id, status, now_ts(), now_ts()))
        new_id = conn.execute("SELECT id FROM devices WHERE device_id=?", (device_id,)).fetchone()["id"]
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        em = str(e).lower()
        msg = "Duplicate Device ID or QR Code"
        if "qr_code" in em: msg = "QR Code already exists"
        if "device_id" in em: msg = "Device ID already exists"
        return jsonify({"ok": False, "error": msg}), 400
    finally:
        conn.close()
    return jsonify({
        "ok": True, "id": new_id, "device_id": device_id, "qr_code": qr_code,
        "auto_generated_id": auto_id, "auto_generated_qr": auto_qr
    })


@app.route("/api/devices/<int:dev_db_id>", methods=["PUT"])
def api_devices_update(dev_db_id):
    data = request.get_json(force=True)
    device_id = (data.get("device_id") or "").strip()
    device_name = (data.get("device_name") or "").strip()
    category = (data.get("category") or "").strip()
    qr_code = (data.get("qr_code") or "").strip()
    branch_id = data.get("branch_id")
    status = normalize_status(data.get("status") or "Available")
    if not device_id or not device_name:
        return jsonify({"ok": False, "error": "Device ID and Device Name are required"}), 400
    conn = get_db()
    active = conn.execute("SELECT id FROM allocations WHERE device_id=? AND allocation_status='Issued'", (dev_db_id,)).fetchone()
    if active and status != "At Event":
        conn.close()
        return jsonify({"ok": False, "error": "Device is currently allocated to an event. Return it before changing status."}), 400
    if not qr_code:
        qr_code = generate_qr_code(conn, device_id, exclude_device_id=dev_db_id)
    try:
        conn.execute("""UPDATE devices SET device_id=?, device_name=?, category=?, qr_code=?, branch_id=?, status=?, updated_at=?
                        WHERE id=?""",
                     (device_id, device_name, category, qr_code, branch_id, status, now_ts(), dev_db_id))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"ok": False, "error": "Duplicate Device ID or QR Code"}), 400
    conn.close()
    return jsonify({"ok": True, "qr_code": qr_code})


@app.route("/api/devices/<int:dev_db_id>", methods=["DELETE"])
def api_devices_delete(dev_db_id):
    conn = get_db()
    active = conn.execute("SELECT id FROM allocations WHERE device_id=? AND allocation_status='Issued'", (dev_db_id,)).fetchone()
    if active:
        conn.close()
        return jsonify({"ok": False, "error": "Cannot delete a device that is currently allocated to an event"}), 400
    has_history = conn.execute("SELECT id FROM movement_history WHERE device_id=? LIMIT 1", (dev_db_id,)).fetchone()
    if has_history:
        conn.close()
        return jsonify({"ok": False, "error": "Cannot delete device with movement history. Mark as Missing/Damaged instead."}), 400
    conn.execute("DELETE FROM allocations WHERE device_id=?", (dev_db_id,))
    conn.execute("DELETE FROM devices WHERE id=?", (dev_db_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/devices/lookup")
def api_device_lookup():
    qr = (request.args.get("qr") or "").strip()
    if not qr:
        return jsonify({"ok": False, "error": "QR code is required"}), 400
    conn = get_db()
    device = device_with_branch(conn, qr_code=qr)
    conn.close()
    if not device:
        return jsonify({"ok": False, "error": f"Device Not Found (QR read: '{qr}')", "code": "NOT_FOUND", "qr_read": qr}), 404
    return jsonify({"ok": True, "device": device})


# -------------------- EVENTS API --------------------
@app.route("/api/events")
def api_events():
    conn = get_db()
    q = (request.args.get("q") or "").strip().lower()
    status = (request.args.get("status") or "").strip()
    sql = """
        SELECT e.*,
          (SELECT COUNT(*) FROM allocations a WHERE a.event_id=e.id AND a.allocation_status='Issued') AS issued_count,
          (SELECT COUNT(*) FROM allocations a WHERE a.event_id=e.id AND a.allocation_status='Returned') AS returned_count,
          (SELECT COUNT(*) FROM allocations a WHERE a.event_id=e.id) AS total_allocations
        FROM events e WHERE 1=1
    """
    params = []
    if q:
        sql += " AND (lower(e.event_id) LIKE ? OR lower(e.event_name) LIKE ? OR lower(e.location) LIKE ? OR lower(COALESCE(e.owner_name,'')) LIKE ?)"
        like = f"%{q}%"; params.extend([like, like, like, like])
    if status:
        sql += " AND e.status = ?"; params.append(status)
    sql += " ORDER BY e.event_date DESC, e.id DESC"
    rows = rows_to_dicts(conn.execute(sql, params).fetchall())
    conn.close()
    return jsonify(rows)


@app.route("/api/events/list")
def api_events_list():
    conn = get_db()
    rows = rows_to_dicts(conn.execute(
        "SELECT id, event_id, event_name, event_date, location, status, owner_name FROM events ORDER BY event_date DESC, id DESC").fetchall())
    conn.close()
    return jsonify(rows)


@app.route("/api/people")
def api_people():
    """Known persons (event owners + past scanners) for autocomplete on scan screens."""
    conn = get_db()
    names = set()
    for r in conn.execute("SELECT DISTINCT owner_name FROM events WHERE owner_name IS NOT NULL AND owner_name != ''").fetchall():
        names.add(r["owner_name"].strip())
    for r in conn.execute("SELECT DISTINCT operator_name FROM movement_history WHERE operator_name IS NOT NULL AND operator_name != '' AND operator_name != 'Operator' AND operator_name != 'System'").fetchall():
        names.add(r["operator_name"].strip())
    conn.close()
    return jsonify(sorted(names, key=str.lower))


@app.route("/api/events", methods=["POST"])
def api_events_create():
    data = request.get_json(force=True)
    event_id = (data.get("event_id") or "").strip()
    event_name = (data.get("event_name") or "").strip()
    event_date = parse_date(data.get("event_date"))
    location = (data.get("location") or "").strip() or "Bangalore Office"
    status = (data.get("status") or "Upcoming").strip() or "Upcoming"
    owner_name = (data.get("owner_name") or data.get("owner") or "").strip()
    if not event_id or not event_name or not owner_name:
        return jsonify({"ok": False, "error": "Event ID, Event Name and Owner / Person In-Charge are required"}), 400
    conn = get_db()
    try:
        conn.execute("""INSERT INTO events (event_id, event_name, event_date, location, status, owner_name, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""", (event_id, event_name, event_date, location, status, owner_name, now_ts()))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"ok": False, "error": "Event ID already exists"}), 400
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/events/<int:ev_db_id>", methods=["PUT"])
def api_events_update(ev_db_id):
    data = request.get_json(force=True)
    event_id = (data.get("event_id") or "").strip()
    event_name = (data.get("event_name") or "").strip()
    event_date = parse_date(data.get("event_date"))
    location = (data.get("location") or "").strip() or "Bangalore Office"
    status = (data.get("status") or "Upcoming").strip() or "Upcoming"
    owner_name = (data.get("owner_name") or data.get("owner") or "").strip()
    if not event_id or not event_name or not owner_name:
        return jsonify({"ok": False, "error": "Event ID, Event Name and Owner / Person In-Charge are required"}), 400
    conn = get_db()
    try:
        conn.execute("UPDATE events SET event_id=?, event_name=?, event_date=?, location=?, status=?, owner_name=? WHERE id=?",
                     (event_id, event_name, event_date, location, status, owner_name, ev_db_id))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"ok": False, "error": "Event ID already exists"}), 400
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/events/<int:ev_db_id>")
def api_event_detail(ev_db_id):
    conn = get_db()
    event = row_to_dict(conn.execute("SELECT * FROM events WHERE id=?", (ev_db_id,)).fetchone())
    if not event:
        conn.close()
        return jsonify({"ok": False, "error": "Event not found"}), 404
    issued = rows_to_dicts(conn.execute("""
        SELECT a.*, d.device_id AS device_code, d.device_name, d.qr_code, d.category, d.status AS device_status,
               b1.branch_name AS issued_branch_name
        FROM allocations a
        JOIN devices d ON d.id=a.device_id
        LEFT JOIN branches b1 ON b1.id=a.issued_branch
        WHERE a.event_id=? AND a.allocation_status='Issued'
        ORDER BY a.issue_date DESC, a.id DESC
    """, (ev_db_id,)).fetchall())
    returned = rows_to_dicts(conn.execute("""
        SELECT a.*, d.device_id AS device_code, d.device_name, d.qr_code, d.category, d.status AS device_status,
               b1.branch_name AS issued_branch_name, b2.branch_name AS received_branch_name
        FROM allocations a
        JOIN devices d ON d.id=a.device_id
        LEFT JOIN branches b1 ON b1.id=a.issued_branch
        LEFT JOIN branches b2 ON b2.id=a.received_branch
        WHERE a.event_id=? AND a.allocation_status='Returned'
        ORDER BY a.return_date DESC, a.id DESC
    """, (ev_db_id,)).fetchall())
    summary = {
        "total_issued": len(issued) + len(returned),
        "total_returned": len(returned),
        "pending_return": len(issued),
        "damaged": conn.execute("""SELECT COUNT(*) c FROM devices d JOIN allocations a ON a.device_id=d.id
            WHERE a.event_id=? AND a.allocation_status='Returned' AND d.status='Damaged'""", (ev_db_id,)).fetchone()["c"],
        "missing": conn.execute("""SELECT COUNT(*) c FROM devices d JOIN allocations a ON a.device_id=d.id
            WHERE a.event_id=? AND d.status='Missing'""", (ev_db_id,)).fetchone()["c"],
    }
    conn.close()
    return jsonify({"ok": True, "event": event, "issued": issued, "returned": returned, "summary": summary})


# -------------------- OUTWARD SCAN API --------------------
@app.route("/api/scan/outward", methods=["POST"])
def api_scan_outward():
    data = request.get_json(force=True)
    qr_code = (data.get("qr_code") or "").strip()
    event_db_id = data.get("event_id")
    operator_name = (data.get("operator_name") or data.get("scanned_by") or "").strip()

    if not qr_code:
        return jsonify({"ok": False, "error": "QR code is required"}), 400
    if not event_db_id:
        return jsonify({"ok": False, "error": "Please select an event first"}), 400

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        event = row_to_dict(conn.execute("SELECT * FROM events WHERE id=?", (event_db_id,)).fetchone())
        if not event:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": "Selected event not found"}), 404
        if not operator_name:
            operator_name = (event.get("owner_name") or "").strip() or "Operator"

        device = device_with_branch(conn, qr_code=qr_code)
        if not device:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Device Not Found (QR read: '{qr_code}')", "code": "NOT_FOUND", "qr_read": qr_code}), 404

        # Check active allocation
        active = conn.execute(
            "SELECT a.*, e.event_name, e.event_id AS event_code FROM allocations a JOIN events e ON e.id=a.event_id WHERE a.device_id=? AND a.allocation_status='Issued'",
            (device["id"],)
        ).fetchone()
        if active:
            conn.rollback(); conn.close()
            a = dict(active)
            return jsonify({"ok": False,
                            "error": f"Device is already allocated to event: {a['event_name']} ({a['event_code']})",
                            "code": "ALREADY_ALLOCATED", "assigned_event": a["event_name"]}), 409

        # Status checks
        if device["status"] in ("Under Maintenance", "Damaged", "Missing"):
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Cannot allocate device. Current status: {device['status']}", "code": "BAD_STATUS"}), 409
        if device["status"] == "At Event":
            # Should not happen without active allocation, but guard anyway
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": "Device is already marked as At Event", "code": "ALREADY_ALLOCATED"}), 409

        prev_status = device["status"]
        ts = now_ts()
        conn.execute(
            """INSERT INTO allocations (device_id, event_id, issue_date, allocation_status, issued_branch, issued_by)
               VALUES (?, ?, ?, 'Issued', ?, ?)""",
            (device["id"], event_db_id, ts, device["branch_id"], operator_name)
        )
        conn.execute("UPDATE devices SET status='At Event', updated_at=? WHERE id=?", (ts, device["id"]))
        conn.execute(
            """INSERT INTO movement_history (device_id, event_id, transaction_type, previous_status, new_status, branch_id, operator_name, transaction_timestamp, remarks)
               VALUES (?, ?, 'OUTWARD', ?, 'At Event', ?, ?, ?, ?)""",
            (device["id"], event_db_id, prev_status, device["branch_id"], operator_name, ts, f"Issued to {event['event_name']}")
        )
        conn.commit()
        updated = device_with_branch(conn, qr_code=qr_code)
        conn.close()
        return jsonify({"ok": True, "message": f"{updated['device_name']} ({updated['device_id']}) issued to {event['event_name']}",
                        "device": updated, "event": event})
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return jsonify({"ok": False, "error": f"Server error: {str(e)}"}), 500


@app.route("/api/scan/outward/event/<int:event_db_id>")
def api_outward_event_devices(event_db_id):
    conn = get_db()
    rows = rows_to_dicts(conn.execute("""
        SELECT a.*, d.device_id AS device_code, d.device_name, d.qr_code, d.category
        FROM allocations a JOIN devices d ON d.id=a.device_id
        WHERE a.event_id=? AND a.allocation_status='Issued'
        ORDER BY a.issue_date DESC, a.id DESC
    """, (event_db_id,)).fetchall())
    conn.close()
    return jsonify(rows)


# -------------------- RETURN SCAN API --------------------
@app.route("/api/scan/return", methods=["POST"])
def api_scan_return():
    data = request.get_json(force=True)
    qr_code = (data.get("qr_code") or "").strip()
    event_db_id = data.get("event_id")
    return_status = normalize_status(data.get("return_status") or "Available")
    receiving_branch_id = data.get("receiving_branch_id")
    operator_name = (data.get("operator_name") or data.get("scanned_by") or "").strip()
    notes = (data.get("notes") or "").strip()

    if not qr_code:
        return jsonify({"ok": False, "error": "QR code is required"}), 400
    if not event_db_id:
        return jsonify({"ok": False, "error": "Please select the event for return"}), 400
    if return_status not in ("Available", "Damaged", "Under Maintenance", "Missing"):
        return jsonify({"ok": False, "error": "Invalid return status"}), 400

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        event = row_to_dict(conn.execute("SELECT * FROM events WHERE id=?", (event_db_id,)).fetchone())
        if not event:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": "Selected event not found"}), 404
        if not operator_name:
            operator_name = (event.get("owner_name") or "").strip() or "Operator"

        device = device_with_branch(conn, qr_code=qr_code)
        if not device:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Device Not Found (QR read: '{qr_code}')", "code": "NOT_FOUND", "qr_read": qr_code}), 404

        active = conn.execute(
            """SELECT a.*, e.event_name, e.event_id AS event_code, e.id AS event_db_id
               FROM allocations a JOIN events e ON e.id=a.event_id
               WHERE a.device_id=? AND a.allocation_status='Issued'""",
            (device["id"],)
        ).fetchone()

        if not active:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": "Device Already Available / Not currently issued to any event",
                            "code": "NOT_ALLOCATED", "device": device}), 409

        active = dict(active)
        if int(active["event_db_id"]) != int(event_db_id):
            conn.rollback(); conn.close()
            return jsonify({"ok": False,
                            "error": f"Device belongs to another event: {active['event_name']} ({active['event_code']})",
                            "code": "WRONG_EVENT", "assigned_event": active["event_name"]}), 409

        if receiving_branch_id in ("", None):
            receiving_branch_id = device["branch_id"]
        else:
            receiving_branch_id = int(receiving_branch_id)

        ts = now_ts()
        prev_status = device["status"]
        conn.execute("""UPDATE allocations SET allocation_status='Returned', return_date=?, received_branch=?, received_by=?, notes=?
                        WHERE id=?""",
                     (ts, receiving_branch_id, operator_name, notes, active["id"]))
        conn.execute("UPDATE devices SET status=?, branch_id=?, updated_at=? WHERE id=?",
                     (return_status, receiving_branch_id, ts, device["id"]))
        conn.execute(
            """INSERT INTO movement_history (device_id, event_id, transaction_type, previous_status, new_status, branch_id, operator_name, transaction_timestamp, remarks)
               VALUES (?, ?, 'RETURN', ?, ?, ?, ?, ?, ?)""",
            (device["id"], event_db_id, prev_status, return_status, receiving_branch_id, operator_name, ts,
             f"Returned from {event['event_name']}. {notes}".strip())
        )
        conn.commit()
        updated = device_with_branch(conn, qr_code=qr_code)
        conn.close()
        return jsonify({"ok": True, "message": f"{updated['device_name']} ({updated['device_id']}) returned successfully",
                        "device": updated, "event": event, "return_status": return_status})
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return jsonify({"ok": False, "error": f"Server error: {str(e)}"}), 500


@app.route("/api/scan/return/event/<int:event_db_id>")
def api_return_event_devices(event_db_id):
    conn = get_db()
    returned = rows_to_dicts(conn.execute("""
        SELECT a.*, d.device_id AS device_code, d.device_name, d.qr_code, d.category, d.status AS device_status
        FROM allocations a JOIN devices d ON d.id=a.device_id
        WHERE a.event_id=? AND a.allocation_status='Returned'
        ORDER BY a.return_date DESC, a.id DESC
    """, (event_db_id,)).fetchall())
    pending = rows_to_dicts(conn.execute("""
        SELECT a.*, d.device_id AS device_code, d.device_name, d.qr_code, d.category
        FROM allocations a JOIN devices d ON d.id=a.device_id
        WHERE a.event_id=? AND a.allocation_status='Issued'
        ORDER BY a.issue_date DESC, a.id DESC
    """, (event_db_id,)).fetchall())
    conn.close()
    return jsonify({"returned": returned, "pending": pending, "returned_count": len(returned), "pending_count": len(pending)})


# -------------------- MOVEMENT HISTORY API --------------------
@app.route("/api/movements")
def api_movements():
    conn = get_db()
    q = (request.args.get("q") or "").strip().lower()
    tx_type = (request.args.get("type") or "").strip()
    event_id = (request.args.get("event_id") or "").strip()
    device_id = (request.args.get("device_id") or "").strip()  # db id
    sql = """
        SELECT mh.*, d.device_id AS device_code, d.device_name, d.qr_code,
               e.event_name, e.event_id AS event_code, e.owner_name AS event_owner, b.branch_name
        FROM movement_history mh
        JOIN devices d ON d.id = mh.device_id
        LEFT JOIN events e ON e.id = mh.event_id
        LEFT JOIN branches b ON b.id = mh.branch_id
        WHERE 1=1
    """
    params = []
    if q:
        like = f"%{q}%"
        sql += " AND (lower(d.device_id) LIKE ? OR lower(d.device_name) LIKE ? OR lower(d.qr_code) LIKE ? OR lower(e.event_name) LIKE ? OR lower(mh.operator_name) LIKE ?)"
        params.extend([like, like, like, like, like])
    if tx_type:
        sql += " AND mh.transaction_type = ?"; params.append(tx_type)
    if event_id:
        sql += " AND mh.event_id = ?"; params.append(event_id)
    if device_id:
        sql += " AND mh.device_id = ?"; params.append(device_id)
    sql += " ORDER BY mh.id DESC LIMIT 1000"
    rows = rows_to_dicts(conn.execute(sql, params).fetchall())
    conn.close()
    return jsonify(rows)


# -------------------- EXCEL IMPORT/EXPORT --------------------
def _clean_cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v
    s = str(v).strip()
    if s.lower() == "nan":
        return ""
    return s


def read_uploaded_excel(file_storage):
    filename = secure_filename(file_storage.filename or "")
    if not filename:
        raise ValueError("No file selected")
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".xlsx", ".xlsm", ".xltx", ".xltm"):
        # allow .xls only if openpyxl cannot handle? openpyxl doesn't support .xls
        if ext == ".xls":
            raise ValueError(".xls files are not supported. Please save as .xlsx and try again.")
        raise ValueError("Only Excel files (.xlsx) are supported")
    path = os.path.join(app.config["UPLOAD_FOLDER"], f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{filename}")
    file_storage.save(path)
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return [], []
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    data_rows = []
    for row in rows[1:]:
        # skip completely empty rows
        if row is None:
            continue
        if all((c is None or str(c).strip() == "") for c in row):
            continue
        item = {}
        for i, h in enumerate(headers):
            if not h:
                continue
            item[h] = _clean_cell(row[i]) if i < len(row) else ""
        data_rows.append(item)
    return headers, data_rows



@app.route("/api/import/devices", methods=["POST"])
def import_devices():
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No file uploaded"}), 400
    try:
        headers, rows = read_uploaded_excel(request.files["file"])
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    required = ["Device ID", "Device Name", "Category", "QR Code Number", "Branch", "Status"]
    missing = [c for c in required if c not in headers]
    if missing:
        return jsonify({"ok": False, "error": f"Missing columns: {', '.join(missing)}. Expected: {', '.join(required)}"}), 400

    conn = get_db()
    success = 0
    failed = 0
    errors = []
    for idx, row in enumerate(rows, start=2):
        device_id = str(row.get("Device ID", "")).strip()
        device_name = str(row.get("Device Name", "")).strip()
        category = str(row.get("Category", "")).strip()
        qr_code = str(row.get("QR Code Number", "")).strip()
        branch_name = str(row.get("Branch", "")).strip()
        status = normalize_status(row.get("Status", "Available"))

        if not device_id or not device_name or not qr_code:
            failed += 1
            errors.append(f"Row {idx}: Device ID, Device Name and QR Code Number are required")
            continue
        if status not in ALLOWED_STATUSES:
            failed += 1
            errors.append(f"Row {idx}: Invalid status '{status}'")
            continue
        try:
            branch_id = get_or_create_branch(conn, branch_name or "Main Office")
            conn.execute("""INSERT INTO devices (device_id, device_name, category, qr_code, branch_id, status, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (device_id, device_name, category, qr_code, branch_id, status, now_ts(), now_ts()))
            conn.commit()
            success += 1
        except sqlite3.IntegrityError as e:
            conn.rollback()
            failed += 1
            msg = "Duplicate Device ID or QR Code"
            em = str(e).lower()
            if "qr_code" in em: msg = "Duplicate QR Code"
            if "device_id" in em: msg = "Duplicate Device ID"
            errors.append(f"Row {idx} ({device_id}): {msg}")
    conn.close()
    return jsonify({"ok": True, "success": success, "failed": failed, "errors": errors[:50]})


@app.route("/api/import/events", methods=["POST"])
def import_events():
    """Import events and their owners. Re-uploading an existing Event ID updates it (including Owner)."""
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No file uploaded"}), 400
    try:
        headers, rows = read_uploaded_excel(request.files["file"])
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    lower_headers = {str(h).strip().lower() for h in headers}
    required = ["Event ID", "Event Name"]
    missing = [c for c in required if c.lower() not in lower_headers]
    if not any(c.lower() in lower_headers for c in OWNER_COLUMNS):
        missing.append("Owner")
    if missing:
        return jsonify({"ok": False, "error": f"Missing columns: {', '.join(missing)}. Expected: {', '.join(required)} and Owner (e.g. 'Owner', 'Event Owner', 'Scanned By'). Optional: Event Date, Location, Status"}), 400

    def cell(row, *names):
        lookup = {str(k).strip().lower(): v for k, v in row.items()}
        for n in names:
            if n.lower() in lookup:
                return str(lookup[n.lower()] or "").strip()
        return ""

    conn = get_db()
    success = 0
    updated = 0
    failed = 0
    errors = []
    for idx, row in enumerate(rows, start=2):
        event_id = cell(row, "Event ID", "Event Code", "Event No")
        event_name = cell(row, "Event Name", "Event")
        event_date = parse_date(cell(row, "Event Date", "Date"))
        location = cell(row, "Location", "Venue")
        status = cell(row, "Status", "Event Status") or "Upcoming"
        owner_name = extract_owner(row)
        if not event_id:
            failed += 1
            errors.append(f"Row {idx}: Event ID is required")
            continue
        existing = conn.execute("SELECT * FROM events WHERE lower(event_id)=lower(?)", (event_id,)).fetchone()
        try:
            if existing:
                if not owner_name and not (existing["owner_name"] or "").strip():
                    failed += 1
                    errors.append(f"Row {idx}: Owner is required")
                    continue
                # Update owner and any other columns supplied in this sheet (blank optional cells keep existing values)
                conn.execute("""UPDATE events SET
                                event_name=?, event_date=CASE WHEN ?!='' THEN ? ELSE event_date END,
                                location=CASE WHEN ?!='' THEN ? ELSE location END,
                                status=CASE WHEN ?!='' THEN ? ELSE status END,
                                owner_name=CASE WHEN ?!='' THEN ? ELSE owner_name END
                                WHERE id=?""",
                             (event_name or existing["event_name"], event_date, event_date,
                              location, location, status, status,
                              owner_name, owner_name, existing["id"]))
                updated += 1
            else:
                if not event_name or not owner_name:
                    failed += 1
                    errors.append(f"Row {idx}: Event Name and Owner are required for new events")
                    continue
                conn.execute("""INSERT INTO events (event_id, event_name, event_date, location, status, owner_name, created_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                             (event_id, event_name, event_date, location, status, owner_name, now_ts()))
                success += 1
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            failed += 1
            errors.append(f"Row {idx} ({event_id}): Could not save event (duplicate ID)")
    conn.close()
    return jsonify({"ok": True, "success": success + updated, "created": success, "updated": updated,
                    "failed": failed, "errors": errors[:50]})


@app.route("/api/import/event-owners", methods=["POST"])
def import_event_owners():
    """Upload a sheet of Event ID + Owner / Scanned By to assign event owners."""
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No file uploaded"}), 400
    try:
        headers, rows = read_uploaded_excel(request.files["file"])
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    lower_headers = {str(h).strip().lower() for h in headers}
    if "event id" not in lower_headers:
        return jsonify({"ok": False, "error": "Missing column: Event ID"}), 400
    if not any(c.lower() in lower_headers for c in OWNER_COLUMNS):
        return jsonify({"ok": False, "error": f"Missing owner column. Use one of: {', '.join(OWNER_COLUMNS[:6])}"}), 400

    def event_id_of(row):
        lookup = {str(k).strip().lower(): v for k, v in row.items()}
        return str(lookup.get("event id", "") or "").strip()

    conn = get_db()
    updated = 0
    failed = 0
    errors = []
    for idx, row in enumerate(rows, start=2):
        eid = event_id_of(row)
        owner = extract_owner(row)
        if not eid or not owner:
            failed += 1
            errors.append(f"Row {idx}: Event ID and Owner are required")
            continue
        cur = conn.execute("UPDATE events SET owner_name=? WHERE lower(event_id)=lower(?)", (owner, eid))
        if cur.rowcount:
            updated += 1
        else:
            failed += 1
            errors.append(f"Row {idx} ({eid}): Event ID not found in database")
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "success": updated, "updated": updated, "failed": failed, "errors": errors[:50]})


def export_excel(headers, rows, filename):
    path = os.path.join(app.config["EXPORT_FOLDER"], filename)
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.append(headers)
    for row in rows:
        ws.append([row.get(h, "") for h in headers])
    wb.save(path)
    return send_file(path, as_attachment=True, download_name=filename)


def query_rows(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    return cols, rows


@app.route("/api/export/devices")
def export_devices():
    conn = get_db()
    status = (request.args.get("status") or "").strip()
    sql = """SELECT d.device_id AS 'Device ID', d.device_name AS 'Device Name', d.category AS 'Category',
                    d.qr_code AS 'QR Code Number', b.branch_name AS 'Branch', d.status AS 'Status',
                    d.updated_at AS 'Last Updated'
             FROM devices d LEFT JOIN branches b ON b.id=d.branch_id"""
    params = []
    if status:
        sql += " WHERE d.status=?"; params.append(status)
    sql += " ORDER BY d.device_id"
    headers, rows = query_rows(conn, sql, params)
    conn.close()
    name = f"devices_{status.lower().replace(' ','_')+'_' if status else ''}{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return export_excel(headers, rows, name)


@app.route("/api/export/events-allocations")
def export_events_allocations():
    conn = get_db()
    headers, rows = query_rows(conn, """
        SELECT e.event_id AS 'Event ID', e.event_name AS 'Event Name', e.event_date AS 'Event Date',
               e.location AS 'Location', e.status AS 'Event Status', e.owner_name AS 'Event Owner',
               d.device_id AS 'Device ID', d.device_name AS 'Device Name', d.qr_code AS 'QR Code',
               a.allocation_status AS 'Allocation Status', a.issue_date AS 'Issue Date', a.return_date AS 'Return Date',
               a.issued_by AS 'Issued By', a.received_by AS 'Received By'
        FROM events e
        LEFT JOIN allocations a ON a.event_id=e.id
        LEFT JOIN devices d ON d.id=a.device_id
        ORDER BY e.event_date DESC, e.event_name, a.issue_date DESC
    """)
    conn.close()
    return export_excel(headers, rows, f"event_allocations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")


@app.route("/api/export/pending-returns")
def export_pending_returns():
    conn = get_db()
    headers, rows = query_rows(conn, """
        SELECT e.event_id AS 'Event ID', e.event_name AS 'Event Name', e.event_date AS 'Event Date',
               e.owner_name AS 'Event Owner',
               d.device_id AS 'Device ID', d.device_name AS 'Device Name', d.qr_code AS 'QR Code',
               d.category AS 'Category', b.branch_name AS 'Issued Branch', a.issue_date AS 'Issue Date',
               a.issued_by AS 'Issued By'
        FROM allocations a
        JOIN events e ON e.id=a.event_id
        JOIN devices d ON d.id=a.device_id
        LEFT JOIN branches b ON b.id=a.issued_branch
        WHERE a.allocation_status='Issued'
        ORDER BY e.event_name, a.issue_date
    """)
    conn.close()
    return export_excel(headers, rows, f"pending_returns_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")


@app.route("/api/export/movements")
def export_movements():
    conn = get_db()
    headers, rows = query_rows(conn, """
        SELECT mh.id AS 'Transaction ID', d.device_id AS 'Device ID', d.device_name AS 'Device Name',
               d.qr_code AS 'QR Code', e.event_id AS 'Event ID', e.event_name AS 'Event Name',
               mh.transaction_type AS 'Transaction Type', mh.previous_status AS 'Previous Status',
               mh.new_status AS 'New Status', b.branch_name AS 'Branch', e.owner_name AS 'Event Owner',
               mh.operator_name AS 'Scanned By', mh.transaction_timestamp AS 'Timestamp', mh.remarks AS 'Remarks'
        FROM movement_history mh
        JOIN devices d ON d.id=mh.device_id
        LEFT JOIN events e ON e.id=mh.event_id
        LEFT JOIN branches b ON b.id=mh.branch_id
        ORDER BY mh.id DESC
    """)
    conn.close()
    return export_excel(headers, rows, f"movement_history_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")


@app.route("/api/export/branch-inventory")
def export_branch_inventory():
    conn = get_db()
    headers, rows = query_rows(conn, """
        SELECT b.branch_name AS 'Branch', b.location AS 'Location',
               d.device_id AS 'Device ID', d.device_name AS 'Device Name', d.category AS 'Category',
               d.qr_code AS 'QR Code', d.status AS 'Status'
        FROM branches b
        LEFT JOIN devices d ON d.branch_id=b.id
        ORDER BY b.branch_name, d.device_name
    """)
    conn.close()
    return export_excel(headers, rows, f"branch_inventory_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")


@app.route("/api/export/event-report/<int:event_db_id>")
def export_event_report(event_db_id):
    conn = get_db()
    headers, rows = query_rows(conn, """
        SELECT e.event_id AS 'Event ID', e.event_name AS 'Event Name', e.owner_name AS 'Event Owner',
               d.device_id AS 'Device ID', d.device_name AS 'Device Name', d.qr_code AS 'QR Code',
               a.allocation_status AS 'Allocation Status', a.issue_date AS 'Issue Date', a.return_date AS 'Return Date',
               a.issued_by AS 'Issued By', a.received_by AS 'Received By',
               b1.branch_name AS 'Issued Branch', b2.branch_name AS 'Received Branch', d.status AS 'Current Device Status'
        FROM allocations a
        JOIN events e ON e.id=a.event_id
        JOIN devices d ON d.id=a.device_id
        LEFT JOIN branches b1 ON b1.id=a.issued_branch
        LEFT JOIN branches b2 ON b2.id=a.received_branch
        WHERE a.event_id=?
        ORDER BY a.allocation_status, a.issue_date
    """, (event_db_id,))
    conn.close()
    return export_excel(headers, rows, f"event_report_{event_db_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")


@app.route("/api/template/devices")
def template_devices():
    headers = ["Device ID", "Device Name", "Category", "QR Code Number", "Branch", "Status"]
    rows = [
        {"Device ID": "DEV001", "Device Name": "Ubidium", "Category": "Timing Device", "QR Code Number": "QR001", "Branch": "Area A", "Status": "Available"},
        {"Device ID": "DEV002", "Device Name": "Decoder", "Category": "Timing Device", "QR Code Number": "QR002", "Branch": "Area A", "Status": "Available"},
        {"Device ID": "DEV003", "Device Name": "Track Box", "Category": "Timing Device", "QR Code Number": "QR003", "Branch": "Area A", "Status": "Available"},
    ]
    return export_excel(headers, rows, "device_import_template.xlsx")


@app.route("/api/template/events")
def template_events():
    headers = ["Event ID", "Event Name", "Event Date", "Location", "Status", "Owner"]
    rows = [
        {"Event ID": "EVT001", "Event Name": "E-City Run 2027", "Event Date": "15-01-2027", "Location": "Bangalore Office", "Status": "Upcoming", "Owner": "Ravi Kumar"},
        {"Event ID": "EVT002", "Event Name": "Marathon Event", "Event Date": "20-02-2027", "Location": "Sivagiri Office", "Status": "Upcoming", "Owner": "Priya Sharma"},
    ]
    return export_excel(headers, rows, "event_import_template.xlsx")


@app.route("/api/template/event-owners")
def template_event_owners():
    headers = ["Event ID", "Owner"]
    rows = [
        {"Event ID": "EVT001", "Owner": "Ravi Kumar"},
        {"Event ID": "EVT002", "Owner": "Priya Sharma"},
    ]
    return export_excel(headers, rows, "event_owners_template.xlsx")


# -------------------- STATUS & RESET --------------------
@app.route("/api/status")
def api_status():
    """Show saved data counts and whether persistent storage is active."""
    conn = get_db()
    counts = {
        "devices": conn.execute("SELECT COUNT(*) c FROM devices").fetchone()["c"],
        "events": conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"],
        "allocations": conn.execute("SELECT COUNT(*) c FROM allocations").fetchone()["c"],
        "movements": conn.execute("SELECT COUNT(*) c FROM movement_history").fetchone()["c"],
        "branches": conn.execute("SELECT COUNT(*) c FROM branches").fetchone()["c"],
        "volunteers": conn.execute("SELECT COUNT(*) c FROM volunteers").fetchone()["c"],
        "challans": conn.execute("SELECT COUNT(*) c FROM challans").fetchone()["c"],
    }
    conn.close()
    return jsonify({"ok": True, "counts": counts, "persistent": is_persistent(),
                    "database": os.path.basename(DB_PATH),
                    "data_dir": DATA_DIR,
                    "db_path": DB_PATH,
                    "volume_mount": os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or ""})


@app.route("/api/backup/db")
def api_backup_db():
    """Download a consistent live copy of the SQLite database (safe online backup)."""
    import tempfile

    src = get_db()
    fd, tmp_path = tempfile.mkstemp(prefix="novarace_backup_", suffix=".db")
    os.close(fd)
    try:
        dst = sqlite3.connect(tmp_path)
        src.backup(dst)
        dst.close()
    finally:
        src.close()

    @after_this_request
    def remove_temp(response):
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        return response

    filename = "novarace_backup_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".db"
    return send_file(tmp_path, mimetype="application/x-sqlite3", as_attachment=True, download_name=filename)


@app.route("/api/reset", methods=["POST"])
def api_reset():
    """Delete all uploaded equipment and events (and their allocations/movement history)."""
    data = request.get_json(force=True) or {}
    confirm = str(data.get("confirm") or "").strip().upper()
    scope = str(data.get("scope") or "uploaded").strip().lower()
    if confirm != "RESET":
        return jsonify({"ok": False, "error": "Type RESET in the confirmation box to proceed"}), 400
    if scope not in ("uploaded", "all"):
        return jsonify({"ok": False, "error": "Invalid reset scope"}), 400
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        deleted = {
            "movements": conn.execute("SELECT COUNT(*) c FROM movement_history").fetchone()["c"],
            "allocations": conn.execute("SELECT COUNT(*) c FROM allocations").fetchone()["c"],
            "devices": conn.execute("SELECT COUNT(*) c FROM devices").fetchone()["c"],
            "events": conn.execute("SELECT COUNT(*) c FROM events").fetchone()["c"],
        }
        conn.execute("DELETE FROM movement_history")
        conn.execute("DELETE FROM allocations")
        conn.execute("DELETE FROM devices")
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM challans")
        conn.execute("DELETE FROM otp_codes")
        conn.execute("DELETE FROM volunteer_sessions")
        if scope == "all":
            conn.execute("DELETE FROM volunteers")
            conn.execute("DELETE FROM branches")
            conn.executemany(
                "INSERT INTO branches (branch_name, location) VALUES (?, ?)",
                [("Bangalore Office", "Bangalore Office"), ("Sivagiri Office", "Sivagiri Office")],
            )
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        return jsonify({"ok": False, "error": f"Reset failed: {e}"}), 500
    conn.close()
    return jsonify({"ok": True, "scope": scope, "deleted": deleted})


# -------------------- INIT & RUN --------------------
# Ensure DB exists when running via `python app.py` or other runners.
init_db()

if __name__ == "__main__":
    # Bind to 0.0.0.0 for LAN/mobile access.
    # Mobile browsers require a secure context (HTTPS) for camera access.
    # Options:
    #   1) Place cert.pem and key.pem in this folder (recommended for LAN testing)
    #   2) Run with: python app.py --https   (uses adhoc self-signed cert; requires pyopenssl)
    import sys
    use_https = "--https" in sys.argv
    ssl_ctx = None
    cert_path = os.path.join(BASE_DIR, "cert.pem")
    key_path = os.path.join(BASE_DIR, "key.pem")
    if os.path.exists(cert_path) and os.path.exists(key_path):
        ssl_ctx = (cert_path, key_path)
        print("Starting with HTTPS using cert.pem/key.pem")
    elif use_https:
        ssl_ctx = "adhoc"
        print("Starting with HTTPS (adhoc self-signed certificate)")
    else:
        print("Starting in HTTP mode. For mobile camera scanning, use HTTPS (see README).")
    port = int(os.environ.get("PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    print(f"Local URL: http://127.0.0.1:{port}" + (" (or https)" if ssl_ctx else ""))
    app.run(host="0.0.0.0", port=port, debug=debug, ssl_context=ssl_ctx)

"""NovaRace Volunteer Portal (attached to the main admin application).

Volunteers log in with Name + Mobile + OTP and get ONLY:
  - Inventory details (read-only)
  - Outward Scan
  - Return Scan
  - Delivery Challan after completing a batch (Print / Save PDF / Download PNG / PDF file)

OTP delivery is SMS-ready via env vars (Twilio, MSG91, or SMS_WEBHOOK_URL).
When no SMS provider is configured, the OTP is displayed on screen for testing.
"""
import base64
import io
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, make_response, redirect, render_template, request, send_file, url_for

from challan_pdf import generate_challan_pdf
from database import get_db, now_ts, row_to_dict, rows_to_dicts

volunteer_bp = Blueprint("volunteer", __name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION_COOKIE = "nr_volunteer_session"
SESSION_HOURS = 12
OTP_MINUTES = 10
OTP_RESEND_SECONDS = 30
MAX_OTP_ATTEMPTS = 5


def _dt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def normalize_mobile(value):
    digits = re.sub(r"\D+", "", str(value or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits


def clean_name(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def logo_data_url():
    path = os.path.join(BASE_DIR, "static", "images", "novarace_logo.png")
    try:
        with open(path, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")
    except OSError:
        return ""


def send_sms(mobile, otp, name):
    """Send OTP SMS if a provider is configured in environment variables."""
    provider = (os.environ.get("SMS_PROVIDER") or "").strip().lower()
    message = f"Your NovaRace volunteer login OTP is {otp}. Valid for {OTP_MINUTES} minutes. Do not share it."
    webhook = (os.environ.get("SMS_WEBHOOK_URL") or "").strip()

    if provider == "twilio":
        sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
        token = os.environ.get("TWILIO_AUTH_TOKEN", "")
        sender = os.environ.get("TWILIO_FROM", "")
        country = os.environ.get("SMS_COUNTRY_CODE", "91").lstrip("+")
        if not (sid and token and sender):
            return {"sent": False, "provider": "twilio", "error": "Twilio credentials missing"}
        to_number = mobile if mobile.startswith(country) and len(mobile) > 10 else country + mobile
        auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
        body = urllib.parse.urlencode({"To": "+" + to_number, "From": sender, "Body": message}).encode()
        req = urllib.request.Request(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            data=body,
            headers={"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return {"sent": resp.status < 300, "provider": "twilio", "error": ""}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            print(f"[SMS twilio] HTTP {e.code}: {detail}", flush=True)
            return {"sent": False, "provider": "twilio", "error": f"HTTP {e.code}: {detail}"}
        except (urllib.error.URLError, OSError) as e:
            print(f"[SMS twilio] Error: {e}", flush=True)
            return {"sent": False, "provider": "twilio", "error": str(e)}

    if provider == "msg91":
        key = os.environ.get("MSG91_AUTH_KEY", "")
        template = os.environ.get("MSG91_TEMPLATE_ID", "")
        country = os.environ.get("SMS_COUNTRY_CODE", "91").lstrip("+")
        if not key:
            return {"sent": False, "provider": "msg91", "error": "MSG91_AUTH_KEY missing"}
        full_mobile = mobile if mobile.startswith(country) and len(mobile) > 10 else country + mobile
        payload = {"authkey": key, "mobile": full_mobile, "otp": otp, "message": message}
        if template:
            payload["template_id"] = template
        req = urllib.request.Request(
            "https://control.msg91.com/api/v5/otp",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "authkey": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return {"sent": resp.status < 300, "provider": "msg91", "error": ""}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            print(f"[SMS msg91] HTTP {e.code}: {detail}", flush=True)
            return {"sent": False, "provider": "msg91", "error": f"HTTP {e.code}: {detail}"}
        except (urllib.error.URLError, OSError) as e:
            print(f"[SMS msg91] Error: {e}", flush=True)
            return {"sent": False, "provider": "msg91", "error": str(e)}

    if webhook:
        payload = {"mobile": mobile, "name": name, "otp": otp, "message": message}
        headers = {"Content-Type": "application/json"}
        hook_token = (os.environ.get("SMS_WEBHOOK_TOKEN") or "").strip()
        if hook_token:
            headers["Authorization"] = "Bearer " + hook_token
        req = urllib.request.Request(
            webhook,
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return {"sent": resp.status < 300, "provider": "webhook", "error": ""}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            print(f"[SMS webhook] HTTP {e.code}: {detail}", flush=True)
            return {"sent": False, "provider": "webhook", "error": f"HTTP {e.code}: {detail}"}
        except (urllib.error.URLError, OSError) as e:
            print(f"[SMS webhook] Error: {e}", flush=True)
            return {"sent": False, "provider": "webhook", "error": str(e)}

    return {"sent": False, "provider": "screen", "error": ""}


def current_volunteer():
    token = request.cookies.get(SESSION_COOKIE) or ""
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    if not token:
        return None
    conn = get_db()
    row = conn.execute(
        """SELECT v.id, v.name, v.mobile, v.approved, s.token, s.expires_at
           FROM volunteer_sessions s JOIN volunteers v ON v.id = s.volunteer_id
           WHERE s.token = ?""",
        (token,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    vol = dict(row)
    if vol["expires_at"] < now_ts() or not vol["approved"]:
        conn = get_db()
        conn.execute("DELETE FROM volunteer_sessions WHERE token=?", (token,))
        conn.commit()
        conn.close()
        return None
    return vol


def volunteer_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_volunteer():
            return jsonify({"ok": False, "code": "AUTH_REQUIRED", "error": "Session expired. Please log in again."}), 401
        return fn(*args, **kwargs)

    return wrapper


def device_with_branch(conn, qr_code):
    return row_to_dict(
        conn.execute(
            """SELECT d.*, b.branch_name FROM devices d
               LEFT JOIN branches b ON b.id = d.branch_id
               WHERE lower(d.qr_code) = lower(?)""",
            (qr_code,),
        ).fetchone()
    )


def challan_row(conn, challan_id):
    row = row_to_dict(conn.execute("""SELECT c.*,
                                      COALESCE(NULLIF(c.event_location, ''), e.location, '') AS place_location
                                      FROM challans c
                                      LEFT JOIN events e ON e.id=c.event_id
                                      WHERE c.id=?""", (challan_id,)).fetchone())
    if row:
        try:
            row["details"] = json.loads(row.get("details") or "[]")
        except Exception:
            row["details"] = []
    return row


def challan_public(row):
    if not row:
        return None
    data = dict(row)
    if isinstance(data.get("details"), str):
        try:
            data["details"] = json.loads(data["details"] or "[]")
        except Exception:
            data["details"] = []
    data["device_count"] = len(data.get("details") or [])
    if not data.get("place_location"):
        data["place_location"] = data.get("event_location") or data.get("branch_name") or ""
    return data


# -------------------- VOLUNTEER PAGES --------------------
@volunteer_bp.route("/volunteer")
def volunteer_login_page():
    if current_volunteer():
        return redirect(url_for("volunteer.volunteer_app_page"))
    return render_template("volunteer_login.html", logo_data=logo_data_url())


@volunteer_bp.route("/volunteer/app")
def volunteer_app_page():
    vol = current_volunteer()
    if not vol:
        return redirect(url_for("volunteer.volunteer_login_page"))
    return render_template("volunteer_app.html", volunteer=vol, logo_data=logo_data_url())


@volunteer_bp.route("/volunteer/challan/<int:challan_id>")
def volunteer_challan_page(challan_id):
    is_admin = request.args.get("admin") == "1"
    vol = current_volunteer()
    if not vol and not is_admin:
        return redirect(url_for("volunteer.volunteer_login_page"))
    conn = get_db()
    row = challan_row(conn, challan_id)
    conn.close()
    if not row or (vol and not is_admin and row["volunteer_mobile"] != vol["mobile"]):
        return "Challan not found", 404
    return render_template(
        "volunteer_challan.html", challan=row, volunteer=vol, logo_data=logo_data_url(),
        is_admin=is_admin, pdf_url=f"/api/challans/{challan_id}/pdf" if is_admin else f"/api/volunteer/challans/{challan_id}/pdf",
    )


@volunteer_bp.route("/challans")
def admin_challans_page():
    conn = get_db()
    rows = rows_to_dicts(conn.execute("SELECT * FROM challans ORDER BY id DESC LIMIT 300").fetchall())
    conn.close()
    for r in rows:
        try:
            r["details"] = json.loads(r.get("details") or "[]")
        except Exception:
            r["details"] = []
        r["device_count"] = len(r["details"])
    return render_template("challans.html", challans=rows, active_page="challans", logo_data=logo_data_url())


# -------------------- OTP AUTH API --------------------
@volunteer_bp.route("/api/volunteer/otp/request", methods=["POST"])
def api_volunteer_otp_request():
    data = request.get_json(force=True) or {}
    name = clean_name(data.get("name"))
    mobile = normalize_mobile(data.get("mobile"))
    if len(name) < 2:
        return jsonify({"ok": False, "error": "Please enter your full name"}), 400
    if not (10 <= len(mobile) <= 15):
        return jsonify({"ok": False, "error": "Please enter a valid 10-digit mobile number"}), 400

    now = datetime.now()
    conn = get_db()
    last = conn.execute(
        "SELECT created_at FROM otp_codes WHERE mobile=? ORDER BY id DESC LIMIT 1", (mobile,)
    ).fetchone()
    if last:
        try:
            elapsed = (now - datetime.strptime(last["created_at"], "%Y-%m-%d %H:%M:%S")).total_seconds()
            if elapsed < OTP_RESEND_SECONDS:
                conn.close()
                wait = int(OTP_RESEND_SECONDS - elapsed) + 1
                return jsonify({"ok": False, "error": f"Please wait {wait} seconds before requesting another OTP"}), 429
        except ValueError:
            pass

    otp = str(secrets.randbelow(900000) + 100000)
    conn.execute(
        "INSERT INTO otp_codes (mobile, otp, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (mobile, otp, _dt(now), _dt(now + timedelta(minutes=OTP_MINUTES))),
    )
    conn.commit()
    conn.close()

    sms = send_sms(mobile, otp, name)
    resp = {
        "ok": True,
        "name": name,
        "mobile": mobile,
        "sms_sent": sms["sent"],
        "provider": sms["provider"],
        "expires_in": OTP_MINUTES * 60,
        "message": "OTP sent to your mobile number" if sms["sent"] else "OTP generated (SMS not configured - shown on screen)",
    }
    if not sms["sent"]:
        resp["dev_otp"] = otp
        if sms["error"]:
            resp["sms_error"] = sms["error"]
    return jsonify(resp)


@volunteer_bp.route("/api/volunteer/otp/verify", methods=["POST"])
def api_volunteer_otp_verify():
    data = request.get_json(force=True) or {}
    name = clean_name(data.get("name"))
    mobile = normalize_mobile(data.get("mobile"))
    otp = re.sub(r"\D+", "", str(data.get("otp") or ""))
    if len(name) < 2 or not (10 <= len(mobile) <= 15):
        return jsonify({"ok": False, "error": "Enter your name and mobile number again"}), 400
    if len(otp) != 6:
        return jsonify({"ok": False, "error": "Enter the 6-digit OTP"}), 400

    conn = get_db()
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute(
        "SELECT * FROM otp_codes WHERE mobile=? AND used=0 ORDER BY id DESC LIMIT 1", (mobile,)
    ).fetchone()
    if not row:
        conn.rollback(); conn.close()
        return jsonify({"ok": False, "error": "No active OTP found. Request a new OTP."}), 400
    rec = dict(row)
    if rec["expires_at"] < now_ts():
        conn.rollback(); conn.close()
        return jsonify({"ok": False, "error": "OTP expired. Request a new OTP."}), 400
    if rec["attempts"] >= MAX_OTP_ATTEMPTS:
        conn.rollback(); conn.close()
        return jsonify({"ok": False, "error": "Too many incorrect attempts. Request a new OTP."}), 429
    if not secrets.compare_digest(rec["otp"], otp):
        conn.execute("UPDATE otp_codes SET attempts=attempts+1 WHERE id=?", (rec["id"],))
        conn.commit(); conn.close()
        left = MAX_OTP_ATTEMPTS - rec["attempts"] - 1
        return jsonify({"ok": False, "error": f"Incorrect OTP. {left} attempt(s) remaining."}), 400

    ts = now_ts()
    existing = conn.execute("SELECT id, approved FROM volunteers WHERE mobile=?", (mobile,)).fetchone()
    if existing:
        vid = existing["id"]
        if not existing["approved"]:
            # Registration complete, but admin approval is required before portal access.
            # Keep the OTP valid so the app can auto-complete login once approved.
            conn.execute("UPDATE volunteers SET name=? WHERE id=?", (name, vid))
            conn.commit(); conn.close()
            return jsonify({"ok": True, "pending_approval": True,
                            "volunteer": {"id": vid, "name": name, "mobile": mobile},
                            "message": "Registration submitted. Waiting for admin approval in the admin portal."}), 202
        conn.execute("UPDATE volunteers SET name=?, last_login=? WHERE id=?", (name, ts, vid))
    else:
        cur = conn.execute(
            "INSERT INTO volunteers (name, mobile, last_login, approved) VALUES (?, ?, ?, 0)",
            (name, mobile, ts),
        )
        vid = cur.lastrowid
        conn.commit(); conn.close()
        return jsonify({"ok": True, "pending_approval": True,
                        "volunteer": {"id": vid, "name": name, "mobile": mobile},
                        "message": "Registration submitted. Waiting for admin approval in the admin portal."}), 202

    conn.execute("UPDATE otp_codes SET used=1 WHERE id=?", (rec["id"],))
    token = secrets.token_urlsafe(32)
    expires = _dt(datetime.now() + timedelta(hours=SESSION_HOURS))
    conn.execute("DELETE FROM volunteer_sessions WHERE expires_at < ?", (ts,))
    conn.execute(
        "INSERT INTO volunteer_sessions (token, volunteer_id, name, mobile, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
        (token, vid, name, mobile, ts, expires),
    )
    conn.commit()
    conn.close()

    resp = make_response(jsonify({"ok": True, "token": token, "volunteer": {"id": vid, "name": name, "mobile": mobile}}))
    resp.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_HOURS * 3600,
        httponly=True, samesite="Lax", secure=request.is_secure, path="/",
    )
    return resp


@volunteer_bp.route("/api/volunteer/me")
@volunteer_required
def api_volunteer_me():
    vol = current_volunteer()
    return jsonify({"ok": True, "volunteer": {"id": vol["id"], "name": vol["name"], "mobile": vol["mobile"]}})


@volunteer_bp.route("/api/volunteer/logout", methods=["POST"])
def api_volunteer_logout():
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        conn = get_db()
        conn.execute("DELETE FROM volunteer_sessions WHERE token=?", (token,))
        conn.commit(); conn.close()
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@volunteer_bp.route("/api/volunteer/otp/status")
def api_volunteer_approval_status():
    """Let a registered volunteer check whether admin has approved their account."""
    mobile = normalize_mobile(request.args.get("mobile"))
    if not (10 <= len(mobile) <= 15):
        return jsonify({"ok": False, "error": "Invalid mobile number"}), 400
    conn = get_db()
    row = row_to_dict(conn.execute("SELECT id, name, mobile, approved FROM volunteers WHERE mobile=?", (mobile,)).fetchone())
    conn.close()
    if not row:
        return jsonify({"ok": False, "error": "Registration not found"}), 404
    return jsonify({"ok": True, "approved": bool(row["approved"]), "name": row["name"], "mobile": row["mobile"]})


# -------------------- ADMIN VOLUNTEER APPROVALS --------------------
@volunteer_bp.route("/volunteers")
def admin_volunteers_page():
    conn = get_db()
    rows = rows_to_dicts(conn.execute(
        """SELECT v.*, (SELECT COUNT(*) FROM volunteer_sessions s WHERE s.volunteer_id=v.id AND s.expires_at>=?) AS active_sessions,
                  (SELECT COUNT(*) FROM challans c WHERE c.volunteer_mobile=v.mobile) AS challan_count
           FROM volunteers v ORDER BY v.approved ASC, v.id DESC""",
        (now_ts(),),
    ).fetchall())
    conn.close()
    pending = sum(1 for r in rows if not r["approved"])
    return render_template("volunteers.html", volunteers=rows, pending_count=pending, active_page="volunteers")


@volunteer_bp.route("/api/volunteers")
def api_admin_volunteers():
    conn = get_db()
    rows = rows_to_dicts(conn.execute(
        """SELECT v.*, (SELECT COUNT(*) FROM challans c WHERE c.volunteer_mobile=v.mobile) AS challan_count
           FROM volunteers v ORDER BY v.approved ASC, v.id DESC"""
    ).fetchall())
    conn.close()
    return jsonify({"ok": True, "pending_count": sum(1 for r in rows if not r["approved"]),
                    "volunteers": [{**r, "approved": bool(r["approved"])} for r in rows]})


@volunteer_bp.route("/api/volunteers/<int:vol_id>/approve", methods=["POST"])
def api_admin_approve_volunteer(vol_id):
    data = request.get_json(force=True) or {}
    approve = bool(data.get("approved", True))
    conn = get_db()
    row = conn.execute("SELECT id, name, mobile FROM volunteers WHERE id=?", (vol_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "Volunteer not found"}), 404
    ts = now_ts()
    if approve:
        conn.execute("UPDATE volunteers SET approved=1, approved_at=?, approved_by='Admin' WHERE id=?", (ts, vol_id))
    else:
        conn.execute("UPDATE volunteers SET approved=0, approved_at=NULL, approved_by='' WHERE id=?", (vol_id,))
        conn.execute("DELETE FROM volunteer_sessions WHERE volunteer_id=?", (vol_id,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "id": vol_id, "approved": approve,
                    "message": f"{row['name']} {'approved' if approve else 'access revoked'}"})


# -------------------- VOLUNTEER READ-ONLY INVENTORY --------------------
@volunteer_bp.route("/api/volunteer/inventory")
@volunteer_required
def api_volunteer_inventory():
    conn = get_db()
    rows = rows_to_dicts(conn.execute("""
        SELECT d.id, d.device_id, d.device_name, d.category, d.qr_code, d.status,
               d.branch_id, b.branch_name, d.created_at, d.updated_at,
               (SELECT e.event_name FROM allocations a JOIN events e ON e.id=a.event_id
                WHERE a.device_id=d.id AND a.allocation_status='Issued' ORDER BY a.id DESC LIMIT 1) AS assigned_event
        FROM devices d LEFT JOIN branches b ON b.id = d.branch_id
        ORDER BY d.device_id COLLATE NOCASE, d.id
    """).fetchall())
    counts = {r["status"]: r["c"] for r in conn.execute("SELECT status, COUNT(*) c FROM devices GROUP BY status").fetchall()}
    conn.close()
    return jsonify({"ok": True, "devices": rows, "counts": counts, "total": len(rows)})


@volunteer_bp.route("/api/volunteer/events")
@volunteer_required
def api_volunteer_events():
    conn = get_db()
    rows = rows_to_dicts(conn.execute(
        "SELECT id, event_id, event_name, event_date, location, status, owner_name FROM events ORDER BY id DESC"
    ).fetchall())
    conn.close()
    return jsonify({"ok": True, "events": rows})


# -------------------- VOLUNTEER SCAN APIs --------------------
@volunteer_bp.route("/api/volunteer/scan/outward", methods=["POST"])
@volunteer_required
def api_volunteer_scan_outward():
    vol = current_volunteer()
    data = request.get_json(force=True) or {}
    qr_code = str(data.get("qr_code") or "").strip()
    event_db_id = data.get("event_id")
    operator_name = vol["name"]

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

        device = device_with_branch(conn, qr_code)
        if not device:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Device Not Found (QR read: '{qr_code}')", "code": "NOT_FOUND", "qr_read": qr_code}), 404

        active = conn.execute(
            "SELECT a.*, e.event_name, e.event_id AS event_code FROM allocations a JOIN events e ON e.id=a.event_id WHERE a.device_id=? AND a.allocation_status='Issued'",
            (device["id"],),
        ).fetchone()
        if active:
            conn.rollback(); conn.close()
            a = dict(active)
            return jsonify({"ok": False, "error": f"Device is already allocated to event: {a['event_name']} ({a['event_code']})", "code": "ALREADY_ALLOCATED"}), 409
        if device["status"] in ("Under Maintenance", "Damaged", "Missing", "At Event"):
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Cannot allocate device. Current status: {device['status']}", "code": "BAD_STATUS"}), 409

        prev_status = device["status"]
        ts = now_ts()
        conn.execute(
            """INSERT INTO allocations (device_id, event_id, issue_date, allocation_status, issued_branch, issued_by)
               VALUES (?, ?, ?, 'Issued', ?, ?)""",
            (device["id"], event_db_id, ts, device["branch_id"], operator_name),
        )
        conn.execute("UPDATE devices SET status='At Event', updated_at=? WHERE id=?", (ts, device["id"]))
        conn.execute(
            """INSERT INTO movement_history (device_id, event_id, transaction_type, previous_status, new_status, branch_id, operator_name, transaction_timestamp, remarks)
               VALUES (?, ?, 'OUTWARD', ?, 'At Event', ?, ?, ?, ?)""",
            (device["id"], event_db_id, prev_status, device["branch_id"], operator_name, ts, f"Issued by volunteer {vol['name']} ({vol['mobile']})"),
        )
        conn.commit()
        updated = device_with_branch(conn, qr_code)
        conn.close()
        return jsonify({"ok": True, "message": f"{updated['device_name']} ({updated['device_id']}) issued to {event['event_name']}",
                        "device": updated, "event": event})
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return jsonify({"ok": False, "error": f"Server error: {e}"}), 500


@volunteer_bp.route("/api/volunteer/scan/return", methods=["POST"])
@volunteer_required
def api_volunteer_scan_return():
    vol = current_volunteer()
    data = request.get_json(force=True) or {}
    qr_code = str(data.get("qr_code") or "").strip()
    event_db_id = data.get("event_id")
    return_status = str(data.get("return_status") or "Available").strip()
    notes = str(data.get("notes") or "").strip()
    operator_name = vol["name"]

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

        device = device_with_branch(conn, qr_code)
        if not device:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Device Not Found (QR read: '{qr_code}')", "code": "NOT_FOUND", "qr_read": qr_code}), 404

        active = conn.execute(
            """SELECT a.*, e.event_name, e.event_id AS event_code, e.id AS event_db_id
               FROM allocations a JOIN events e ON e.id=a.event_id
               WHERE a.device_id=? AND a.allocation_status='Issued'""",
            (device["id"],),
        ).fetchone()
        if not active:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": "Device Already Available / Not currently issued to any event", "code": "NOT_ALLOCATED"}), 409
        active = dict(active)
        if int(active["event_db_id"]) != int(event_db_id):
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": f"Device belongs to another event: {active['event_name']} ({active['event_code']})", "code": "WRONG_EVENT"}), 409

        ts = now_ts()
        prev_status = device["status"]
        conn.execute("""UPDATE allocations SET allocation_status='Returned', return_date=?, received_branch=?, received_by=?, notes=? WHERE id=?""",
                     (ts, device["branch_id"], operator_name, notes, active["id"]))
        conn.execute("UPDATE devices SET status=?, updated_at=? WHERE id=?", (return_status, ts, device["id"]))
        conn.execute(
            """INSERT INTO movement_history (device_id, event_id, transaction_type, previous_status, new_status, branch_id, operator_name, transaction_timestamp, remarks)
               VALUES (?, ?, 'RETURN', ?, ?, ?, ?, ?, ?)""",
            (device["id"], event_db_id, prev_status, return_status, device["branch_id"], operator_name, ts,
             f"Returned by volunteer {vol['name']} ({vol['mobile']}). {notes}".strip()),
        )
        conn.commit()
        updated = device_with_branch(conn, qr_code)
        conn.close()
        return jsonify({"ok": True, "message": f"{updated['device_name']} ({updated['device_id']}) returned successfully",
                        "device": updated, "event": event, "return_status": return_status})
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return jsonify({"ok": False, "error": f"Server error: {e}"}), 500


# -------------------- DELIVERY CHALLAN API --------------------
@volunteer_bp.route("/api/volunteer/challans", methods=["POST"])
@volunteer_required
def api_volunteer_create_challan():
    vol = current_volunteer()
    data = request.get_json(force=True) or {}
    tx_type = str(data.get("transaction_type") or "OUTWARD").strip().upper()
    event_db_id = data.get("event_id")
    qr_codes = data.get("qr_codes") or []
    if tx_type not in ("OUTWARD", "RETURN"):
        return jsonify({"ok": False, "error": "Invalid transaction type"}), 400
    if not event_db_id:
        return jsonify({"ok": False, "error": "Select an event first"}), 400
    if not isinstance(qr_codes, list) or not qr_codes:
        return jsonify({"ok": False, "error": "Scan at least one device before generating the Delivery Challan"}), 400

    # de-duplicate while preserving order
    seen = set()
    codes = []
    for c in qr_codes:
        s = str(c or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            codes.append(s)

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        event = row_to_dict(conn.execute("SELECT * FROM events WHERE id=?", (event_db_id,)).fetchone())
        if not event:
            conn.rollback(); conn.close()
            return jsonify({"ok": False, "error": "Selected event not found"}), 404

        wanted = "Issued" if tx_type == "OUTWARD" else "Returned"
        details = []
        branch_name = ""
        for code in codes:
            dev = device_with_branch(conn, code)
            if not dev:
                conn.rollback(); conn.close()
                return jsonify({"ok": False, "error": f"Device Not Found (QR read: '{code}')"}), 404
            alloc = conn.execute(
                """SELECT a.id, a.allocation_status,
                          (SELECT m.new_status FROM movement_history m
                           WHERE m.device_id=a.device_id AND m.event_id=a.event_id AND m.transaction_type='RETURN'
                           ORDER BY m.id DESC LIMIT 1) AS return_condition
                   FROM allocations a WHERE a.device_id=? AND a.event_id=? AND a.allocation_status=?
                   ORDER BY a.id DESC LIMIT 1""",
                (dev["id"], event_db_id, wanted),
            ).fetchone()
            if not alloc:
                conn.rollback(); conn.close()
                return jsonify({"ok": False, "error": f"{dev['device_id']} was not {wanted.lower()} for this event in this session"}), 400
            if not branch_name:
                branch_name = dev.get("branch_name") or ""
            details.append({
                "device_id": dev["device_id"],
                "device_name": dev["device_name"],
                "category": dev.get("category") or "",
                "qr_code": dev["qr_code"],
                "status": "Issued" if tx_type == "OUTWARD" else (alloc["return_condition"] or dev["status"]),
            })

        today = datetime.now().strftime("%Y%m%d")
        prefix = f"DC-{today}-"
        row = conn.execute("SELECT COUNT(*) c FROM challans WHERE challan_no LIKE ?", (prefix + "%",)).fetchone()
        seq = row["c"] + 1
        while True:
            challan_no = f"{prefix}{seq:03d}"
            if not conn.execute("SELECT 1 FROM challans WHERE challan_no=?", (challan_no,)).fetchone():
                break
            seq += 1

        ts = now_ts()
        event_location = (event.get("location") or "").strip() or branch_name
        cur = conn.execute(
            """INSERT INTO challans (challan_no, transaction_type, event_id, event_code, event_name, event_location, event_owner,
                                     volunteer_id, volunteer_name, volunteer_mobile, branch_name, device_count, details, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (challan_no, tx_type, event["id"], event["event_id"], event["event_name"], event_location,
             event.get("owner_name") or "", vol["id"], vol["name"], vol["mobile"], branch_name,
             len(details), json.dumps(details), ts),
        )
        conn.commit()
        challan_id = cur.lastrowid
        conn.close()
        return jsonify({"ok": True,
                        "challan": {"id": challan_id, "challan_no": challan_no, "transaction_type": tx_type,
                                    "event_code": event["event_id"], "event_name": event["event_name"],
                                    "event_location": event_location, "place_location": event_location,
                                    "event_owner": event.get("owner_name") or "", "volunteer_name": vol["name"],
                                    "volunteer_mobile": vol["mobile"], "branch_name": branch_name,
                                    "device_count": len(details), "details": details, "created_at": ts},
                        "url": f"/volunteer/challan/{challan_id}"})
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return jsonify({"ok": False, "error": f"Server error: {e}"}), 500


@volunteer_bp.route("/api/volunteer/challans")
@volunteer_required
def api_volunteer_list_challans():
    vol = current_volunteer()
    conn = get_db()
    rows = rows_to_dicts(conn.execute(
        "SELECT * FROM challans WHERE volunteer_mobile=? ORDER BY id DESC LIMIT 100", (vol["mobile"],)
    ).fetchall())
    conn.close()
    return jsonify({"ok": True, "challans": [challan_public(r) for r in rows]})


@volunteer_bp.route("/api/challans")
def api_admin_challans():
    conn = get_db()
    rows = rows_to_dicts(conn.execute("SELECT * FROM challans ORDER BY id DESC LIMIT 300").fetchall())
    conn.close()
    return jsonify({"ok": True, "challans": [challan_public(r) for r in rows]})


@volunteer_bp.route("/api/volunteer/challans/<int:challan_id>")
@volunteer_required
def api_volunteer_get_challan(challan_id):
    vol = current_volunteer()
    conn = get_db()
    row = challan_row(conn, challan_id)
    conn.close()
    if not row or row["volunteer_mobile"] != vol["mobile"]:
        return jsonify({"ok": False, "error": "Challan not found"}), 404
    return jsonify({"ok": True, "challan": challan_public(row)})


@volunteer_bp.route("/api/challans/<int:challan_id>")
def api_admin_get_challan(challan_id):
    conn = get_db()
    row = challan_row(conn, challan_id)
    conn.close()
    if not row:
        return jsonify({"ok": False, "error": "Challan not found"}), 404
    return jsonify({"ok": True, "challan": challan_public(row)})


@volunteer_bp.route("/api/volunteer/challans/<int:challan_id>/pdf")
@volunteer_required
def api_volunteer_challan_pdf(challan_id):
    vol = current_volunteer()
    conn = get_db()
    row = challan_row(conn, challan_id)
    conn.close()
    if not row or row["volunteer_mobile"] != vol["mobile"]:
        return jsonify({"ok": False, "error": "Challan not found"}), 404
    pdf = generate_challan_pdf(row)
    return send_file(
        io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
        download_name=f"Delivery_Challan_{row['challan_no']}.pdf",
    )


@volunteer_bp.route("/api/challans/<int:challan_id>/pdf")
def api_admin_challan_pdf(challan_id):
    conn = get_db()
    row = challan_row(conn, challan_id)
    conn.close()
    if not row:
        return jsonify({"ok": False, "error": "Challan not found"}), 404
    pdf = generate_challan_pdf(row)
    return send_file(
        io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
        download_name=f"Delivery_Challan_{row['challan_no']}.pdf",
    )

# NovaRace Equipment Inventory & Event Tracking Management System

A fully functional web-based equipment inventory and event tracking system for NovaRace, built with **Flask + SQLite + Bootstrap 5**.

It supports:
- Equipment master/inventory management (manual + Excel import/export)
- Event management (manual + Excel import/export)
- QR code based **Outward Scan** (issue devices to an event)
- QR code based **Return Scan** (receive devices back from an event)
- Event-wise tracking (issued / returned / pending)
- Permanent movement history (audit log)
- Branch management and branch-wise reports
- Responsive UI for desktop and mobile browsers

---

## 1. Project Structure

```text
novarace_inventory/
│
├── app.py                  # Flask app + API routes + Excel import/export
├── database.py             # SQLite connection + schema initialization
├── requirements.txt        # Python dependencies
├── README.md
│
├── templates/              # Jinja2 HTML pages
│   ├── base.html
│   ├── dashboard.html
│   ├── inventory.html
│   ├── events.html
│   ├── outward_scan.html
│   ├── return_scan.html
│   ├── event_tracking.html
│   ├── movement_history.html
│   ├── branches.html
│   └── reports.html
│
├── static/
│   ├── css/style.css       # NovaRace-themed responsive UI
│   └── js/
│       ├── main.js         # Shared helpers (toasts, API, utils)
│       ├── dashboard.js    # Dashboard charts/data rendering
│       └── scanner.js      # Reusable QR scanner (html5-qrcode)
│
├── uploads/                # Uploaded Excel files (runtime)
├── exports/                # Generated Excel exports (runtime)
└── instance/
    └── inventory.db        # SQLite database (auto-created on first run)
```

---

## 2. Requirements

- Windows 10/11 (instructions below use Windows CMD)
- Python 3.10+ installed and available in PATH (tested with Python 3.14)
- Internet connection on first load (for Bootstrap/Chart.js/html5-qrcode CDN assets)
- A webcam (desktop/laptop) or phone camera (mobile) for QR scanning

---

## 3. Installation (Windows CMD)

1. Open **Command Prompt** (CMD).

2. Go to the project folder:
   ```cmd
   cd "C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory"
   ```

3. (Recommended) Create and activate a virtual environment:
   ```cmd
   python -m venv venv
   venv\Scripts\activate
   ```

4. Upgrade pip (recommended) and install dependencies:
   ```cmd
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

   > Note: This project uses `openpyxl` for Excel import/export (no `pandas` build required), so it installs cleanly on newer Python versions like 3.14.

5. Run the application:
   ```cmd
   python app.py
   ```

6. Open in your browser (desktop):
   ```
   http://127.0.0.1:5000
   ```

The SQLite database is created automatically at:
`novarace_inventory/instance/inventory.db`

---

## 4. Database Initialization

No manual DB setup is required.

- On startup, `app.py` calls `init_db()` (from `database.py`).
- It creates all required tables if they do not exist:
  - `branches`
  - `devices`
  - `events`
  - `allocations`
  - `movement_history`
  - `users` (schema included for future extension)
- It also seeds default office branches (`Bangalore Office`, `Sivagiri Office`) if the branches table is empty.

To reset the database (fresh start): stop the app and delete `instance/inventory.db`, then run `python app.py` again.

---

## 5. Excel Import Formats

### A. Equipment Master Import
Required columns (exact names):

| Device ID | Device Name | Category | QR Code Number | Branch | Status |
|---|---|---|---|---|---|
| DEV001 | Ubidium | Timing Device | QR001 | Bangalore Office | Available |

Rules:
- `Device ID` must be unique
- `QR Code Number` must be unique
- `Status` allowed: `Available`, `Reserved`, `Under Maintenance`, `Damaged`, `Missing`, `At Event`
- Unknown branch names are auto-created

### B. Event Master Import (with Event Owner)
Required columns: `Event ID`, `Event Name`, **`Owner`** (the person who owns / is in charge of that event). Optional: `Event Date`, `Location` (`Bangalore Office` / `Sivagiri Office`), `Status`.

| Event ID | Event Name | Event Date | Location | Status | Owner |
|---|---|---|---|---|---|
| EVT001 | E-City Run 2027 | 15-01-2027 | Bangalore Office | Upcoming | Ravi Kumar |
| EVT002 | Marathon Event | 20-02-2027 | Sivagiri Office | Upcoming | Priya Sharma |

Rules:
- Re-uploading an **existing `Event ID` updates it** (including `Owner`), so you can upload your owner list anytime without duplicating events.
- Owner column aliases accepted: `Owner`, `Owner Name`, `Event Owner`, `In Charge`, `Person In Charge`, `Person`, `Scanned By`, `Operator`.
- A separate 2-column sheet (`Event ID` + `Owner`) also works via `/api/import/event-owners` or the **Owners Template** button.
- Date formats like `DD-MM-YYYY` / `YYYY-MM-DD` are accepted

You can download sample templates from:
- **Inventory page** → "Sample Template"
- **Events page** → "Events Template" and "Owners Template"
- **Reports & Excel** page → template buttons

### C. Event Owner & Who Scanned the QR
- Each event has **one Owner / Person In-Charge**, set manually on the Events page or via Excel upload.
- On **Outward Scan**, **Return Scan**, and **mobile_scanner.html**, the **Scanned By** field is automatically pre-filled with the selected event's owner. The person scanning can edit it if someone else is scanning.
- Every transaction saves the scanner name in `allocations.issued_by` / `received_by` and `movement_history.operator_name`, and it is shown in scan lists, Movement History, and Excel exports alongside the **Event Owner**.

---

## 6. How to Use (Core Workflow)

### Outward Scan (Issue Equipment)
1. Go to **Outward Scan**.
2. Select an event.
3. Click **Start Scanner** and allow camera access (or use manual QR entry).
4. Scan a device QR code.
5. The system validates the device and allocates it to the selected event.
6. Device status becomes **At Event** and a movement history record is created.

Validations:
- Prevents allocating a device already allocated to another event
- Prevents duplicate allocation scans
- Blocks allocation for `Under Maintenance`, `Damaged`, or `Missing`
- Shows "Device Not Found" for unknown QR codes

### Return Scan (Receive Equipment)
1. Go to **Return Scan**.
2. Select the event the device is returning from.
3. Choose receiving branch and return status (Available / Damaged / Under Maintenance).
4. Scan the device QR code (or use manual entry).
5. The system updates allocation to **Returned**, updates device status/branch, and logs history.

Validations:
- Only devices currently issued can be returned
- Prevents double-return
- Warns if scanned device belongs to a different event
- Shows "Device Already Available / Not currently issued..." if not allocated

---

## 7. Accessing from an Android Phone (Same Wi-Fi)

### Step 1: Connect both devices to the same Wi-Fi
- Your Windows PC (running the app) and Android phone must be on the same network.

### Step 2: Find your PC's local IP address
On Windows CMD:
```cmd
ipconfig
```
Look for **IPv4 Address** (example: `192.168.1.10`).

### Step 3: Allow port 5000 through Windows Firewall (if prompted/blocked)
If the phone cannot connect, allow inbound connections for Python/port 5000 in Windows Defender Firewall (or temporarily test on a trusted private network).

### Step 4: Open the app on the phone
In Chrome on Android, open:
```text
http://<YOUR_PC_IP>:5000
```
Example:
```text
http://192.168.1.10:5000
```

### Important: Camera access on mobile requires HTTPS (secure context)
Most mobile browsers block camera access on plain `http://` (except localhost). To use QR camera scanning on an Android phone over LAN, run the app with HTTPS.

#### Option A (recommended for testing): Adhoc self-signed certificate
1. Install dependencies (includes `pyopenssl`).
2. Run:
   ```cmd
   python app.py --https
   ```
3. On your phone open:
   ```text
   https://<YOUR_PC_IP>:5000
   ```
4. Chrome will show a certificate warning (self-signed). Proceed/Advanced -> Continue (trusted local testing only).

#### Option B: Use your own certificate files
Place `cert.pem` and `key.pem` in the `novarace_inventory` folder, then run:
```cmd
python app.py
```
The app will auto-detect and start in HTTPS mode.

> If you cannot use HTTPS immediately, you can still test the workflow on mobile using the **Manual QR Code Entry** field on the scan pages.

---

## 8. Testing the Complete QR Outward and Return Process

Use this checklist (matches the requested scenarios):

### Test 1 - Import 50 devices
- Go to **Reports & Excel** (or Inventory page)
- Import a device Excel with 50 rows
- Confirm success count = 50 and devices appear in **Equipment Inventory**

### Test 2 - Import 5 events
- Import an events Excel with 5 rows
- Confirm they appear in **Event Management**

### Test 3 - Create event "E-City Run 2027"
- Go to **Event Management** → Add Event
- Create event name: `E-City Run 2027`

### Test 4 - Scan 10 different device QR codes (Outward)
- Go to **Outward Scan**
- Select `E-City Run 2027`
- Scan 10 different QR codes (or use manual QR entry)
- Verify all 10 appear in the issued list and dashboard/event tracking counts update

### Test 5 - Scan same device again
- Scan one of the already-issued devices again
- System must reject with "already allocated" message

### Test 6 - Allocate an already issued device to another event
- Create/select another event in Outward Scan
- Try scanning a device already issued to E-City Run 2027
- System must reject and show which event it is assigned to

### Test 7 - Return 6 devices
- Go to **Return Scan**
- Select `E-City Run 2027`
- Scan 6 of the issued devices
- Verify they become `Available` (or selected return status) and appear in Returned list

### Test 8 - Verify 4 pending remain
- Open **Event Tracking** for `E-City Run 2027`
- Confirm Pending Return = 4

### Test 9 - Check movement history
- Go to **Movement History**
- Confirm OUTWARD and RETURN transactions are recorded (with timestamps, operator, branch, status changes)

### Test 10 - Restart persistence check
- Stop the app (`Ctrl + C` in CMD)
- Start it again (`python app.py`)
- Refresh browser and confirm all data is still present (stored in SQLite)

---

## 8A. Single HTML File Scanner (No .in / No HTTPS Required)

A standalone single-file mobile scanner is provided at:

```text
novarace_inventory/mobile_scanner.html
```

You can:
- Open `mobile_scanner.html` directly on a phone/PC, **or**
- Open `http://<YOUR_PC_IP>:5000/mobile-scanner` (served by Flask)

Setup:
1. Start Flask on the PC:
   ```cmd
   python app.py
   ```
2. Put `mobile_scanner.html` on your phone (or open the `/mobile-scanner` URL on the same Wi-Fi).
3. In the app's **Server Connection** box, enter your PC IP, e.g. `http://192.168.1.10:5000`, tap **Test**.
4. Choose **OUTWARD / ISSUE** or **RETURN / RECEIVE**, select the event, enter/scan a QR code.

It calls the Flask API directly (CORS enabled) and updates the same SQLite database.

**Camera note:** Android/Chrome usually blocks camera access on plain `http://` (requires HTTPS or localhost). On plain HTTP, use the **Manual QR Number Entry** field — it still updates the real database immediately. If you later want camera scanning on Android, run the server with HTTPS: `python app.py --https`.

## 8B. Auto-Start on Windows Boot / Login (No Manual Running)

Two launchers are included:
- `start_novarace.vbs` — hidden launcher (no CMD window), for Windows Startup folder
- `start_novarace.bat` — manual hidden launcher

**Install auto-start (run ONCE, no admin needed):**
```cmd
copy /Y "C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory\start_novarace.vbs" "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\"
```

Now every time you log in/open your desktop, NovaRace starts silently in the background at `http://127.0.0.1:5000` (and `http://<PC-IP>:5000` for mobile).

**Test immediately without restarting:**
```cmd
"C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory\start_novarace.vbs"
```

**Check it is running:**
```cmd
netstat -ano | findstr :5000
```

**Stop the running server:**
```cmd
taskkill /F /IM pythonw.exe
```

**Remove auto-start:**
```cmd
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\start_novarace.vbs"
```

**Optional: allow port 5000 through Windows Firewall (run as Administrator):**
```cmd
netsh advfirewall firewall add rule name="NovaRace Port 5000" dir=in action=allow protocol=TCP localport=5000
```

**Alternative (Task Scheduler, run CMD as Administrator):**
```cmd
schtasks /Create /TN "NovaRaceInventory" /TR "\"C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory\venv\Scripts\pythonw.exe\" \"C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory\app.py\"" /SC ONLOGON /F
schtasks /Run /TN "NovaRaceInventory"
schtasks /Query /TN "NovaRaceInventory"
schtasks /Delete /TN "NovaRaceInventory" /F
```

## 9. Notes / Operational Tips

- The app uses a real SQLite database (`instance/inventory.db`), not temporary in-memory data.
- QR scanning uses the browser camera via `html5-qrcode` (CDN). Manual QR entry is available as backup.
- Movement history is append-only (no deletion from the UI).
- Dashboard cards/charts and event tracking pages are computed from live database records.
- For production deployment, use a proper WSGI server and a trusted HTTPS certificate.

---

## 10. Troubleshooting

- **`pip` not recognized**: reinstall Python and check "Add Python to PATH".
- **Camera not opening on phone**: use HTTPS (`python app.py --https`) and allow camera permission.
- **Phone cannot open app**: confirm same Wi-Fi, correct PC IP, firewall allows port 5000.
- **Excel import fails**: verify exact column names (`.xlsx` only).
- **Port already in use**: stop the other process using port 5000 or set the `PORT` environment variable.

---

## 11. Deploy to GitHub + Railway (Public HTTPS URL for Mobile)

Railway gives you a free public HTTPS URL (e.g. `https://novarace.up.railway.app`), so **Android camera QR scanning works directly** with no `.in` domain, no local Wi-Fi, and no self-signed certificate.

### Step 1: Create an empty GitHub repository
1. Go to https://github.com/new
2. Repository name: `novarace-inventory` (choose Public or Private)
3. **Do NOT** add a README / .gitignore / license (we already have them)
4. Click **Create repository**, then copy the HTTPS URL (e.g. `https://github.com/<USER>/novarace-inventory.git`)

### Auto-Generated Device IDs & QR Codes (Manual Device Add)
When you click **Add Device** in Equipment Inventory:
- Select/type the **Device Type / Name** (e.g. `Ubidium`). The app automatically assigns the next unique **Device ID** for that type: `UBD1`, `UBD2`, `UBD3`, `UBD4`, `UBD5`...
- The **QR Code Number** is generated automatically as `NR-<Device ID>` (e.g. `NR-UBD1`).
- After saving, the app automatically opens the **Device QR Code** modal with a real scannable QR image — click **Download PNG** or **Print** to label your device.
- Click the QR icon on any device row anytime to view/download/print its QR code.
- Excel import still accepts your own `Device ID` and `QR Code Number` columns if you have pre-numbered devices.

**Prefix rules:** defined in `DEVICE_PREFIXES` in `app.py` (`Ubidium → UBD`, `Decoder → DEC`, `Track Box → TBX`, etc.). Unknown device names use the first 3 letters uppercased (e.g. `Sensor Pro → SEN`). Add your own device type → prefix entry in `DEVICE_PREFIXES` to customize.

### Step 2: Push this project to GitHub (CMD)

```cmd
cd /d "C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory"
git init
git add .
git commit -m "NovaRace inventory QR tracking app"
git branch -M main
git remote add origin https://github.com/<YOUR_USER>/novarace-inventory.git
git push -u origin main
```

### Step 3: Deploy on Railway
1. Go to https://railway.app → **Login with GitHub**
2. Click **New Project** → **Deploy from GitHub repo** → select `novarace-inventory`
3. Railway detects `Procfile` / `railway.json` and installs from `requirements.txt` automatically
4. Wait for deploy to finish, then click **Generate Domain** under **Settings → Networking**
5. Open `https://<your-app>.up.railway.app` on PC and mobile — works immediately

### Step 4 (IMPORTANT): Persistent SQLite database on Railway — do this ONCE
Railway rebuilds the app container on every deploy, so files inside the code folder are lost. A **Volume** is permanent storage that stays attached across deploys.

**Railway Dashboard (one-time):**
1. Open your Railway project → click **+ New** → **Volume** → name it `data`.
2. Click **Attach** → choose your web service → **Mount Path** = `/data`.
3. Redeploy (or it redeploys automatically).

**Or with Railway CLI:**
```cmd
railway volume add
railway volume attach
```
Choose mount path `/data` when prompted.

That's it — Railway automatically sets `RAILWAY_VOLUME_MOUNT_PATH=/data`, and the app writes `inventory.db` (plus uploads/exports) to `/data`. `init_db()` only creates missing tables and adds missing columns; it **never deletes rows**, and the `.db` file is excluded from Git (`.gitignore`), so `git push` / GitHub auto-deploys never overwrite your data.

**Confirm it worked:** open **Reports & Excel → Reset Uploaded Data**. The badge must say **Persistent Storage · /data/inventory.db** with your saved equipment/event counts. If it says **Local Storage**, the Volume is not attached yet.

**Backup anytime:** on the same panel click **Backup Full Database** to download a consistent copy of `inventory.db` (or use the Excel exports). Keep that file safe locally.

### Reset Uploaded Data (when you want a clean slate)
Go to **Reports & Excel → Reset Uploaded Data** (also linked in the sidebar as **Reset Data**):
- **Reset Events & Equipment** — deletes all equipment, events, allocations and movement history; keeps Branches.
- **Full Reset** — also clears custom branches and restores the two default branches.
- Both require typing `RESET` in the confirmation box. Normal deploys **never** delete data.

### Notes
- `main.py` is the main entry file. `Procfile` / `railway.json` run Gunicorn (`gunicorn main:app --bind 0.0.0.0:$PORT`).
- HTTPS is provided by Railway automatically, so mobile camera scanning works (allow camera permission on first scan).
- `mobile_scanner.html` is also served at `https://<your-app>.up.railway.app/mobile-scanner`.

---

## Volunteer Portal (`/volunteer`)

The main application is the **Admin Portal** (`/`). The **Volunteer Portal** is attached at `/volunteer` (linked from the admin sidebar). It shares the same SQLite database and uses the same equipment, events, allocations, and movement history.

**Volunteer registration & login:** Name + Mobile number → 6-digit OTP → Verify. No password.
**Admin approval is required:** after the volunteer verifies the OTP, their registration appears in the Admin Portal under **Volunteer Approvals** (`/volunteers`) with a **Pending** badge. Only after the admin clicks **Approve** can the volunteer enter the Volunteer Portal. The volunteer's login screen automatically checks approval every 5 seconds and signs them in as soon as it is granted; admin can **Revoke Access** anytime (which immediately ends active volunteer sessions).

**After login, volunteers only see:**
1. **Inventory Details** (read-only list with search and status filter)
2. **Device Out Scan** (camera or manual QR)
3. **Device Return Scan** (camera or manual QR, with return condition & notes)
4. **Delivery Challan** generated after completing an Out/Return batch — **Print / Save as PDF**, **Download PDF**, **Download PNG**, and **Share** (WhatsApp).

Admin can view all volunteer Delivery Challans under **Delivery Challans** (`/challans`).

### OTP SMS setup (link a real SMS gateway)
By default (no SMS provider configured), the OTP is **displayed on the login screen** so you can test immediately. The app already supports sending the OTP by SMS to the mobile number entered on the Volunteer Portal login screen (`/volunteer`). No code changes are needed — just add the environment variables for your chosen provider.

**Where to set them:**
- **Railway (deployed app):** Railway Dashboard → your `nova_inventory` service → **Variables** → add the key/value pairs → Railway automatically redeploys.
- **Local Windows PC:** set them in a `.env`-style launcher or run before starting the server, e.g. in PowerShell:
  ```powershell
  $env:SMS_PROVIDER="msg91"
  $env:MSG91_AUTH_KEY="your_auth_key"
  $env:MSG91_TEMPLATE_ID="your_dlt_template_id"
  python app.py
  ```
  (for permanent local setup, add them via **System Properties → Environment Variables** and restart the PC/server).

#### Option A — MSG91 (recommended for Indian +91 numbers)
1. Create an account at [msg91.com](https://msg91.com), complete KYC, and get your **Auth Key** from the dashboard.
2. Create/approve a **DLT OTP template** (India TRAI DLT requires an approved template before SMS can be delivered). Use a message containing the OTP variable, e.g. `Your NovaRace volunteer login OTP is {{otp}}. Valid for 10 minutes. Do not share it.` Note its **Template ID**.
3. In Railway → **Variables**, set:
   | Key | Value |
   |---|---|
   | `SMS_PROVIDER` | `msg91` |
   | `MSG91_AUTH_KEY` | your MSG91 Auth Key |
   | `MSG91_TEMPLATE_ID` | your approved DLT Template ID |
   | `SMS_COUNTRY_CODE` | `91` (default, optional) |
4. Redeploy, then open `/volunteer`, enter a name + 10-digit mobile, and click **Get OTP**.

#### Option B — Twilio
1. Create a [Twilio](https://www.twilio.com) account and buy a phone number capable of sending SMS to India (India requires a DLT-registered sender/template for SMS; international/messaging services may be needed).
2. Copy **Account SID**, **Auth Token**, and the **From** number (E.164 format, e.g. `+15005550006` or your bought number).
3. In Railway → **Variables**, set:
   | Key | Value |
   |---|---|
   | `SMS_PROVIDER` | `twilio` |
   | `TWILIO_ACCOUNT_SID` | `ACxxxxxxxx...` |
   | `TWILIO_AUTH_TOKEN` | your auth token |
   | `TWILIO_FROM` | `+1...` (your Twilio sender number) |
   | `SMS_COUNTRY_CODE` | `91` (default, optional) |

#### Option C — Any other SMS provider (Fast2SMS, Textlocal, custom gateway, local GSM)
Set `SMS_WEBHOOK_URL` to an HTTPS endpoint that accepts a JSON `POST`:
```json
{"mobile": "9876543210", "name": "Volunteer Name", "otp": "123456", "message": "Your NovaRace volunteer login OTP is 123456. Valid for 10 minutes. Do not share it."}
```
Optional `SMS_WEBHOOK_TOKEN` is sent as `Authorization: Bearer <token>` if your gateway needs a token. Your gateway/middleware then forwards the SMS using its own API. This also works with a small local script/bridge connected to a USB GSM modem.

#### Verify it worked
- After clicking **Get OTP**, the response and login screen show **"OTP sent to your mobile number"** (no on-screen OTP) when `sms_sent` is `true`.
- If delivery fails, the app prints the provider error to the Railway logs and falls back to showing the OTP on screen so volunteers are never locked out. Check Railway → **Logs** for `[SMS ...]` lines (e.g. `HTTP 401`, invalid auth key, unapproved DLT template).
- You can also inspect `POST /api/volunteer/otp/request` in the browser Network tab: it returns `sms_sent`, `provider`, and `sms_error` (when present).

**Note on "registered mobile number":** volunteers register themselves by entering their name and mobile on the login screen; the OTP is sent to that exact number, which is then stored on their volunteer record. To restrict logins to a pre-approved list of mobiles, tell me and I can add an admin-managed volunteer registry that only sends OTPs to registered numbers.

OTP expiry is 10 minutes, 5 attempts max, resend limited to once per 30 seconds; volunteer sessions last 12 hours.
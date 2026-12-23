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
- Python 3.10+ installed and available in PATH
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

4. Install dependencies:
   ```cmd
   pip install -r requirements.txt
   ```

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
- It also seeds default branches (`Main Office`, `Area A`) if the branches table is empty.

To reset the database (fresh start): stop the app and delete `instance/inventory.db`, then run `python app.py` again.

---

## 5. Excel Import Formats

### A. Equipment Master Import
Required columns (exact names):

| Device ID | Device Name | Category | QR Code Number | Branch | Status |
|---|---|---|---|---|---|
| DEV001 | Ubidium | Timing Device | QR001 | Area A | Available |

Rules:
- `Device ID` must be unique
- `QR Code Number` must be unique
- `Status` allowed: `Available`, `Reserved`, `Under Maintenance`, `Damaged`, `Missing`, `At Event`
- Unknown branch names are auto-created

### B. Event Master Import
Required columns (exact names):

| Event ID | Event Name | Event Date | Location | Status |
|---|---|---|---|---|
| EVT001 | E-City Run 2027 | 15-01-2027 | Bengaluru | Upcoming |

Rules:
- `Event ID` must be unique
- Date formats like `DD-MM-YYYY` / `YYYY-MM-DD` are accepted

You can download sample templates from:
- **Inventory page** → "Sample Template"
- **Events page** → "Sample Template"
- **Reports & Excel** page → template buttons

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
- **Excel import fails**: verify exact column names and `.xlsx/.xls` format.
- **Port already in use**: stop the other process using port 5000 or change the port in `app.py`.
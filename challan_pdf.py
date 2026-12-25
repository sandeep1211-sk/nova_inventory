"""Minimal dependency-free PDF generator for NovaRace Delivery Challans.

Uses only standard PDF 1.4 text and vector drawing operators so it works on
Railway / local Python without installing ReportLab or Pillow.
"""
import io
import os
import struct
import zlib

PAGE_W = 595.28  # A4 portrait in points
PAGE_H = 841.89
MARGIN = 40
CONTENT_W = PAGE_W - 2 * MARGIN
DEFAULT_LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images", "novarace_logo.png")


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _png_to_rgb(path):
    """Decode a non-interlaced 8-bit RGB/RGBA PNG to (width, height, rgb_bytes) over white."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG")
    pos, idat, w, h, color_type = 8, [], 0, 0, 6
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk[:13])
            if depth != 8 or interlace != 0 or color_type not in (2, 6):
                raise ValueError("Unsupported PNG format")
        elif ctype == b"IDAT":
            idat.append(chunk)
        elif ctype == b"IEND":
            break
    bpp = 4 if color_type == 6 else 3
    raw = zlib.decompress(b"".join(idat))
    stride = w * bpp
    prev = bytearray(stride)
    rgb = bytearray(w * h * 3)
    p = 0
    for row in range(h):
        filt = raw[p]
        p += 1
        cur = bytearray(raw[p:p + stride])
        p += stride
        for i in range(stride):
            a = cur[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if filt == 1:
                cur[i] = (cur[i] + a) & 255
            elif filt == 2:
                cur[i] = (cur[i] + b) & 255
            elif filt == 3:
                cur[i] = (cur[i] + ((a + b) >> 1)) & 255
            elif filt == 4:
                cur[i] = (cur[i] + _paeth(a, b, c)) & 255
            elif filt != 0:
                raise ValueError("Unknown PNG filter")
        out_off = row * w * 3
        if bpp == 4:
            for x in range(w):
                s = x * 4
                alpha = cur[s + 3]
                if alpha == 255:
                    rgb[out_off + x * 3: out_off + x * 3 + 3] = cur[s:s + 3]
                elif alpha == 0:
                    rgb[out_off + x * 3: out_off + x * 3 + 3] = b"\xff\xff\xff"
                else:
                    inv = 255 - alpha
                    for k in range(3):
                        rgb[out_off + x * 3 + k] = (cur[s + k] * alpha + 255 * inv) // 255
        else:
            rgb[out_off:out_off + w * 3] = cur
        prev = cur
    return w, h, bytes(rgb)


def _esc(text):
    s = str(text if text is not None else "").encode("latin-1", "replace").decode("latin-1")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _fit(text, max_chars):
    s = str(text if text is not None else "")
    return s if len(s) <= max_chars else s[: max_chars - 1] + "…".encode("latin-1", "replace").decode("latin-1")


class _Canvas:
    def __init__(self):
        self.ops = []

    def text(self, x, y, value, size=10, bold=False, color=(0, 0, 0)):
        font = "F2" if bold else "F1"
        r, g, b = color
        self.ops.append(
            f"BT /{font} {size} Tf {r:.3f} {g:.3f} {b:.3f} rg 1 0 0 1 {x:.2f} {y:.2f} Tm ({_esc(value)}) Tj ET"
        )

    def line(self, x1, y1, x2, y2, width=0.6, color=(0.7, 0.7, 0.7)):
        r, g, b = color
        self.ops.append(
            f"{r:.3f} {g:.3f} {b:.3f} RG {width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S"
        )

    def rect(self, x, y, w, h, fill=(0.94, 0.95, 0.97)):
        r, g, b = fill
        self.ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")

    def image(self, x, y, w, h):
        self.ops.append(f"q {w:.2f} 0 0 {h:.2f} {x:.2f} {y:.2f} cm /Im0 Do Q")


def generate_challan_pdf(challan, logo_path=DEFAULT_LOGO):
    """Return PDF bytes for a challan dict (with `details` list of device dicts)."""
    details = challan.get("details") or []
    if isinstance(details, str):
        import json
        try:
            details = json.loads(details)
        except Exception:
            details = []

    col_w = [26, 74, 116, 96, 120, 83]  # sum = 515
    headers = ["#", "Device ID", "Device Name", "Category", "QR Code", "Status"]
    row_h = 22
    rows_per_page = 20

    logo_img = None
    if logo_path and os.path.exists(logo_path):
        try:
            lw, lh, lrgb = _png_to_rgb(logo_path)
            logo_img = (lw, lh, zlib.compress(lrgb, 9))
        except Exception:
            logo_img = None

    pages = []
    total_pages = max(1, (len(details) + rows_per_page - 1) // rows_per_page)
    for page_idx in range(total_pages):
        c = _Canvas()
        y = PAGE_H - MARGIN

        if page_idx == 0:
            if logo_img:
                lw, lh, _ = logo_img
                scale = min(100.0 / lw, 46.0 / lh)
                img_w, img_h = lw * scale, lh * scale
                c.image(PAGE_W - MARGIN - img_w, y - img_h, img_w, img_h)
                c.text(MARGIN, y - 26, "NOVARACE", 16, True, (0.06, 0.19, 0.39))
                c.text(MARGIN, y - 44, "EQUIPMENT DELIVERY CHALLAN", 11, True, (0.35, 0.40, 0.48))
            else:
                c.text(MARGIN, y, "NOVARACE", 20, True, (0.06, 0.19, 0.39))
                c.text(MARGIN, y - 18, "EQUIPMENT DELIVERY CHALLAN", 11, True, (0.35, 0.40, 0.48))
            c.text(PAGE_W - MARGIN - 150, y - 68, f"Challan No: {_fit(challan.get('challan_no', ''), 24)}", 10, True)
            c.text(PAGE_W - MARGIN - 150, y - 82, f"Date: {_fit(challan.get('created_at', ''), 24)}", 9)
            y -= 98
            c.line(MARGIN, y, PAGE_W - MARGIN, y, 1.2, (0.06, 0.19, 0.39))
            y -= 18

            tx_type = str(challan.get("transaction_type") or "").upper()
            place = (challan.get("place_location") or challan.get("event_location")
                     or challan.get("branch_name") or "-")
            meta = [
                ("Event", challan.get("event_name"), "Place / Location", place),
                ("Event Date", challan.get("event_date") or "-", "Event Owner", challan.get("event_owner") or "-"),
                ("Volunteer", challan.get("volunteer_name"), "Mobile", challan.get("volunteer_mobile")),
                ("Transaction", tx_type, "Branch", challan.get("branch_name") or "-"),
            ]
            for k1, v1, k2, v2 in meta:
                c.text(MARGIN, y, f"{k1}:", 9, True, (0.35, 0.40, 0.48))
                c.text(MARGIN + 62, y, _fit(v1, 36), 9)
                c.text(MARGIN + 270, y, f"{k2}:", 9, True, (0.35, 0.40, 0.48))
                c.text(MARGIN + 330, y, _fit(v2, 30), 9)
                y -= 17
            y -= 8
        else:
            if logo_img:
                lw, lh, _ = logo_img
                scale = min(56.0 / lw, 28.0 / lh)
                c.image(MARGIN, y - lh * scale, lw * scale, lh * scale)
                c.text(MARGIN + 66, y - 16, f"NOVARACE - DELIVERY CHALLAN (Continued) - {challan.get('challan_no', '')}", 10, True)
            else:
                c.text(MARGIN, y, f"NOVARACE - DELIVERY CHALLAN (Continued) - {challan.get('challan_no', '')}", 11, True)
            y -= 32

        # Table header
        c.rect(MARGIN, y - 20, CONTENT_W, 20, (0.06, 0.19, 0.39))
        x = MARGIN
        for i, h in enumerate(headers):
            c.text(x + 4, y - 14, h, 9, True, (1, 1, 1))
            x += col_w[i]
        y -= 20

        chunk = details[page_idx * rows_per_page : (page_idx + 1) * rows_per_page]
        for idx, d in enumerate(chunk):
            if idx % 2 == 1:
                c.rect(MARGIN, y - row_h, CONTENT_W, row_h, (0.97, 0.98, 0.99))
            vals = [
                str(page_idx * rows_per_page + idx + 1),
                _fit(d.get("device_id"), 12),
                _fit(d.get("device_name"), 20),
                _fit(d.get("category"), 18),
                _fit(d.get("qr_code"), 20),
                _fit(d.get("status") or d.get("condition") or "-", 12),
            ]
            x = MARGIN
            for i, v in enumerate(vals):
                c.text(x + 4, y - 15, v, 8.5, i == 1)
                x += col_w[i]
            y -= row_h
            c.line(MARGIN, y, PAGE_W - MARGIN, y, 0.4, (0.85, 0.87, 0.90))

        x = MARGIN
        for w in col_w:
            c.line(x, y + (len(chunk) * row_h), x, y, 0.5, (0.85, 0.87, 0.90))
            x += w
        c.line(PAGE_W - MARGIN, y + (len(chunk) * row_h), PAGE_W - MARGIN, y, 0.5, (0.85, 0.87, 0.90))

        y -= 24
        c.text(MARGIN, y, f"Total Devices: {len(details)}", 10, True)

        # Signature block only on last page
        is_last = page_idx == total_pages - 1
        if is_last:
            y -= 38
            sig_y = max(80, y)
            sig_w = 150
            positions = [MARGIN + 370]
            labels = ["Authorized Signatory"]
            for sx, label in zip(positions, labels):
                c.line(sx, sig_y, sx + sig_w, sig_y, 0.8, (0.35, 0.40, 0.48))
                c.text(sx, sig_y - 14, label, 9, True, (0.35, 0.40, 0.48))
            c.text(MARGIN, 42, "Generated by NovaRace Volunteer Portal - QR Equipment Inventory & Event Tracking", 8, color=(0.5, 0.53, 0.58))
        c.text(PAGE_W - MARGIN - 60, 42, f"Page {page_idx + 1}", 8, color=(0.5, 0.53, 0.58))
        pages.append(c.ops)

    # Assemble PDF objects
    objects = []
    def add_obj(body):
        objects.append(body)
        return len(objects)

    font1 = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font2 = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    img_id = None
    if logo_img:
        lw, lh, compressed = logo_img
        stream = (
            f"<< /Type /XObject /Subtype /Image /Width {lw} /Height {lh} /ColorSpace /DeviceRGB "
            f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
        ).encode() + compressed + b"\nendstream"
        img_id = add_obj(stream)

    page_ids = []
    content_ids = []
    for ops in pages:
        stream = ("\n".join(ops) + "\n").encode("latin-1", "replace")
        cid = add_obj(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream")
        content_ids.append(cid)

    xobjects = f" /XObject << /Im0 {img_id} 0 R >>" if img_id else ""
    pages_id = len(objects) + len(pages) + 1
    for cid in content_ids:
        pid = add_obj(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_W:.2f} {PAGE_H:.2f}] "
                f"/Resources << /Font << /F1 {font1} 0 R /F2 {font2} 0 R >>{xobjects} >> /Contents {cid} 0 R >>"
            ).encode()
        )
        page_ids.append(pid)

    pages_obj = add_obj(
        ("<< /Type /Pages /Kids [" + " ".join(f"{p} 0 R" for p in page_ids) + f"] /Count {len(page_ids)} >>").encode()
    )
    catalog = add_obj(f"<< /Type /Catalog /Pages {pages_obj} 0 R >>".encode())

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for num, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{num} 0 obj\n".encode() + body + b"\nendobj\n")
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return out.getvalue()

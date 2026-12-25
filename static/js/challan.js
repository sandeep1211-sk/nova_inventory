/* NovaRace Delivery Challan - client-side PNG / Share helpers */
(function () {
  function wrapText(ctx, text, maxWidth, maxLines) {
    const words = String(text || '').split(/\s+/);
    const lines = [];
    let line = '';
    for (const w of words) {
      const test = line ? line + ' ' + w : w;
      if (ctx.measureText(test).width > maxWidth && line) {
        lines.push(line);
        line = w;
        if (lines.length >= maxLines) break;
      } else { line = test; }
    }
    if (line && lines.length < maxLines) lines.push(line);
    if (lines.length === maxLines) {
      let last = lines[maxLines - 1];
      while (last.length > 1 && ctx.measureText(last + '…').width > maxWidth) last = last.slice(0, -1);
      lines[maxLines - 1] = last + '…';
    }
    return lines;
  }

  window.renderChallanCanvas = function (challan, logoData) {
    return new Promise((resolve) => {
      const W = 900;
      const pad = 48;
      const rowH = 40;
      const details = challan.details || [];
      const headerH = 400;
      const footerH = 180;
      const H = Math.max(1160, headerH + 50 + Math.max(1, details.length) * rowH + footerH);
      const canvas = document.createElement('canvas');
      canvas.width = W; canvas.height = H;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, W, H);
      const stripe = ctx.createLinearGradient(0, 0, W, 0);
      stripe.addColorStop(0, '#f2b61f'); stripe.addColorStop(0.35, '#e2007a');
      stripe.addColorStop(0.65, '#b9d432'); stripe.addColorStop(1, '#17a9e5');
      ctx.fillStyle = stripe; ctx.fillRect(0, 0, W, 10);

      const draw = () => {
        let y = 46;
        // Logo + title
        if (logoData) {
          try {
            const img = new Image();
            // logo is drawn synchronously only when already loaded; handled via callback below
            img.src = logoData;
          } catch (e) {}
        }
        ctx.fillStyle = '#1e1e5a';
        ctx.font = 'bold 34px Arial, sans-serif';
        ctx.textAlign = 'left';
        ctx.fillText('NOVARACE', pad, y);
        ctx.fillStyle = '#5a6675';
        ctx.font = 'bold 18px Arial, sans-serif';
        ctx.fillText('EQUIPMENT DELIVERY CHALLAN', pad, y + 28);
        ctx.textAlign = 'right';
        ctx.fillStyle = '#111827';
        ctx.font = 'bold 17px Arial, sans-serif';
        ctx.fillText('Challan No: ' + (challan.challan_no || ''), W - pad, 88);
        ctx.font = '14px Arial, sans-serif';
        ctx.fillStyle = '#5a6675';
        ctx.fillText('Date: ' + (challan.created_at || ''), W - pad, 110);
        y = 134;
        ctx.strokeStyle = '#1e1e5a'; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.moveTo(pad, y); ctx.lineTo(W - pad, y); ctx.stroke();
        y += 28;

        const place = challan.place_location || challan.event_location || challan.branch_name || '-';
        const meta = [
          ['Event Name', challan.event_name || '-', 'Place / Location', place],
          ['Event Owner', challan.event_owner || '-', 'Transaction', (challan.transaction_type || '').toUpperCase()],
          ['Volunteer', challan.volunteer_name || '-', 'Mobile', challan.volunteer_mobile || '-'],
          ['Branch', challan.branch_name || '-', 'Total Devices', String(details.length)],
        ];
        ctx.textAlign = 'left';
        for (const [k1, v1, k2, v2] of meta) {
          ctx.font = 'bold 14px Arial, sans-serif'; ctx.fillStyle = '#5a6675';
          ctx.fillText(k1 + ':', pad, y);
          ctx.font = '15px Arial, sans-serif'; ctx.fillStyle = '#111827';
          ctx.fillText(String(v1).slice(0, 42), pad + 110, y);
          ctx.font = 'bold 14px Arial, sans-serif'; ctx.fillStyle = '#5a6675';
          ctx.fillText(k2 + ':', pad + 430, y);
          ctx.font = '15px Arial, sans-serif'; ctx.fillStyle = '#111827';
          ctx.fillText(String(v2).slice(0, 30), pad + 540, y);
          y += 28;
        }
        y += 12;

        // Table header
        const cols = [pad, pad + 50, pad + 190, pad + 400, pad + 530, pad + 690, W - pad];
        ctx.fillStyle = '#1e1e5a'; ctx.fillRect(pad, y, W - 2 * pad, 36);
        ctx.fillStyle = '#ffffff'; ctx.font = 'bold 14px Arial, sans-serif';
        ['#', 'Device ID', 'Device Name', 'Category', 'QR Code', 'Status'].forEach((h, i) => ctx.fillText(h, cols[i] + 8, y + 24));
        y += 36;

        ctx.font = '14px Arial, sans-serif';
        details.forEach((d, idx) => {
          if (idx % 2 === 1) { ctx.fillStyle = '#f4f7fb'; ctx.fillRect(pad, y, W - 2 * pad, rowH); }
          ctx.fillStyle = '#111827';
          const vals = [String(idx + 1), d.device_id || '', d.device_name || '', d.category || '', d.qr_code || '', d.status || ''];
          vals.forEach((v, i) => {
            const lines = wrapText(ctx, v, (cols[i + 1] || W - pad) - cols[i] - 14, 1);
            ctx.fillText(lines[0] || '', cols[i] + 8, y + 25);
          });
          ctx.strokeStyle = '#e3e8ef'; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(pad, y + rowH); ctx.lineTo(W - pad, y + rowH); ctx.stroke();
          y += rowH;
        });

        y += 34;
        ctx.fillStyle = '#111827'; ctx.font = 'bold 17px Arial, sans-serif';
        ctx.fillText('Total Devices: ' + details.length, pad, y);

        // Signature line (Authorized Signatory only)
        const sigY = H - 105;
        ctx.strokeStyle = '#5a6675'; ctx.lineWidth = 1.2;
        const sigX = W - pad - 250;
        ctx.beginPath(); ctx.moveTo(sigX, sigY); ctx.lineTo(sigX + 250, sigY); ctx.stroke();
        ctx.fillStyle = '#5a6675'; ctx.font = 'bold 14px Arial, sans-serif';
        ctx.textAlign = 'left';
        ctx.fillText('Authorized Signatory', sigX, sigY + 24);
        ctx.fillStyle = '#8b95a3'; ctx.font = '12px Arial, sans-serif';
        ctx.fillText('Generated by NovaRace Volunteer Portal - QR Equipment Inventory & Event Tracking', pad, H - 28);
        resolve(canvas);
      };

      if (logoData) {
        const img = new Image();
        img.onload = () => {
          // draw a small logo at top right, well above the challan number
          const maxW = 130, scale = Math.min(maxW / img.width, 44 / img.height);
          ctx.drawImage(img, W - pad - img.width * scale, 14, img.width * scale, img.height * scale);
          draw();
        };
        img.onerror = draw;
        img.src = logoData;
      } else {
        draw();
      }
    });
  };

  window.downloadChallanPng = async function (challan, logoData, onDone) {
    const canvas = await window.renderChallanCanvas(challan, logoData);
    const blob = await new Promise(r => canvas.toBlob(r, 'image/png'));
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'Delivery_Challan_' + (challan.challan_no || '').replace(/[^A-Za-z0-9_-]/g, '_') + '.png';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    if (onDone) onDone();
  };

  window.shareChallan = async function (challan, logoData, onDone) {
    const canvas = await window.renderChallanCanvas(challan, logoData);
    const blob = await new Promise(r => canvas.toBlob(r, 'image/png'));
    const file = new File([blob], 'Delivery_Challan_' + (challan.challan_no || '') + '.png', { type: 'image/png' });
    if (navigator.share && navigator.canShare && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({ files: [file], title: 'NovaRace Delivery Challan ' + challan.challan_no,
                                text: 'Delivery Challan ' + challan.challan_no + ' - ' + (challan.event_name || '') });
        return;
      } catch (err) { if (err && err.name === 'AbortError') return; }
    }
    await window.downloadChallanPng(challan, logoData, onDone);
    if (onDone) onDone('Saved PNG. Share it on WhatsApp.');
  };

  window.challanPdfUrl = function (id, admin) {
    return (admin ? '/api/challans/' : '/api/volunteer/challans/') + id + '/pdf';
  };
  window.challanPageUrl = function (id, admin) {
    return admin ? ('/volunteer/challan/' + id + '?admin=1') : ('/volunteer/challan/' + id);
  };
})();

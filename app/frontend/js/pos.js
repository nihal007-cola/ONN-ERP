// ==============================================================
// ONNerp POS — standalone counter screen
// ==============================================================
const POS = {
    token: localStorage.getItem('access_token'),
    user: JSON.parse(localStorage.getItem('user') || '{}'),
    storeId: null,
    sessionId: null,
    cart: [],
    history: [],
    quote: null,
    couponCode: '',
    billDiscount: 0,
};

function posHeaders(extra = {}) {
    return Object.assign({
        'Content-Type': 'application/json',
        'Authorization': 'Bearer ' + POS.token,
    }, extra);
}

async function posApi(path, opts = {}) {
    const r = await fetch('/api' + path, Object.assign({
        headers: posHeaders(),
    }, opts));
    const text = await r.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) {}
    if (!r.ok) throw new Error((data && (data.detail || data.message)) || ('HTTP ' + r.status));
    return data;
}

function showPosMsg(msg, isError = false) {
    const el = document.getElementById('scanMsg');
    if (!el) return;
    el.style.color = isError ? '#ea4335' : '#f59e0b';
    el.textContent = msg || '';
    if (msg) setTimeout(() => { if (el.textContent === msg) el.textContent = ''; }, 5000);
}

// ---------- Init ----------
async function posInit() {
    if (!POS.token) { window.location.href = '/login'; return; }

    // Determine store: retail user has store_id in JWT; tenant admin picks from stores
    let storeId = null;
    try {
        const payload = JSON.parse(atob(POS.token.split('.')[1]));
        storeId = payload.store_id || null;
    } catch (e) {}

    if (!storeId) {
        const saved = localStorage.getItem('pos_selected_store');
        if (saved) storeId = saved;
    }
    if (!storeId) {
        await openStorePicker();
        return;
    }

    POS.storeId = storeId;
    if (storeId) localStorage.setItem('pos_selected_store', storeId);
    document.getElementById('posStoreId').textContent = storeId || '—';
    document.getElementById('posStoreName').textContent = storeId || 'No Store';
    await loadCurrentSession();
    renderCart();
    updateOfflineCount();
    wireScanInput();
    flushOfflineQueue();

    window.addEventListener('online', () => { flushOfflineQueue(); });
}

async function loadCurrentSession() {
    if (!POS.storeId) return;
    try {
        const res = await posApi('/pos/session/current?store_id=' + encodeURIComponent(POS.storeId));
        const sess = res && res.session;
        const pill = document.getElementById('posSessionPill');
        if (sess) {
            POS.sessionId = sess.id;
            pill.textContent = 'Session #' + sess.id + ' OPEN · Float ₹' + Number(sess.opening_cash || 0).toFixed(2);
            pill.classList.add('open');
        } else {
            POS.sessionId = null;
            pill.textContent = 'No open session';
            pill.classList.remove('open');
        }
    } catch (e) { console.warn(e); }
}

let _wedgeInstalled = false;

function wireScanInput() {
    const inp = document.getElementById('scanInput');
    if (inp) {
        inp.addEventListener('keydown', (ev) => {
            if (ev.key === 'Enter') { ev.preventDefault(); scanUnit(); }
        });
        inp.focus();
    }
    if (_wedgeInstalled) return;
    _wedgeInstalled = true;
    // Document-level keyboard-wedge scanner buffer.
    // A USB/BT barcode gun types fast (<80ms between keys) and ends with Enter.
    // We only treat a run of >=6 chars + Enter as a scan, and never when focus
    // is in another editable field (so manual typing is not hijacked).
    let buf = '';
    let lastT = 0;
    document.addEventListener('keydown', (ev) => {
        const t = ev.target;
        if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) {
            // let the input's own handler deal with it
            return;
        }
        const now = Date.now();
        if (ev.key === 'Enter') {
            if (buf.length >= 6) {
                ev.preventDefault();
                const code = buf;
                buf = '';
                lastT = 0;
                addUnitByCode(code);
            }
            return;
        }
        if (ev.key && ev.key.length === 1) {
            if (now - lastT > 200) buf = '';   // gap too long -> new sequence
            buf += ev.key;
            lastT = now;
        }
    }, true);
}

async function scanUnit() {
    const inp = document.getElementById('scanInput');
    const code = (inp.value || '').trim();
    if (!code) return;
    inp.value = '';
    await addUnitByCode(code);
}

function _normalizeScanCode(code) {
    code = (code || '').trim();
    if (!code) return '';
    // QR payload is a full URL: https://<host>/s/<scan_token> — extract the token.
    if (/^https?:\/\//i.test(code)) {
        try {
            const u = new URL(code);
            const segs = u.pathname.split('/').filter(Boolean);
            if (segs.length) return decodeURIComponent(segs[segs.length - 1]);
        } catch (e) { /* fall through */ }
        const m = code.match(/\/s\/([A-Za-z0-9_-]+)/);
        if (m) return m[1];
    }
    return code;
}

async function addUnitByCode(code) {
    code = _normalizeScanCode(code);
    if (!code) return;
    try {
        const u = await posApi('/fg-unit/lookup/' + encodeURIComponent(code));
        if (u.status !== 'IN_STOCK') {
            showPosMsg(`Unit ${u.barcode_id} is ${u.status} — cannot sell`, true);
            return;
        }
        if (POS.storeId && (u.store_id || '') !== POS.storeId) {
            const where = u.store_id || 'Master Godown';
            showPosMsg(`Unit ${u.barcode_id} is at ${where}, not this store (${POS.storeId}). Transfer it first.`, true);
            return;
        }
        if (POS.cart.find(c => c.barcode_id === u.barcode_id)) {
            showPosMsg('Already in cart', true);
            return;
        }
        POS.cart.push({
            barcode_id: u.barcode_id,
            fg_code: u.fg_code || '',
            design_name: u.design_name || '',
            color: u.color || '',
            unit_price: Number(u.unit_price || 0),
        });
        renderCart();
        showPosMsg('Added ' + u.barcode_id);
        const inp = document.getElementById('scanInput');
        if (inp) { inp.value = ''; inp.focus(); }
    } catch (e) {
        showPosMsg('Lookup failed: ' + e.message, true);
    }
}

function renderCart() {
    const el = document.getElementById('posCart');
    if (!el) return;
    if (!POS.cart.length) {
        el.innerHTML = '<div style="text-align:center;color:#8b949e;padding:24px;">Cart is empty. Scan a unit to begin.</div>';
    } else {
        el.innerHTML = POS.cart.map((c, i) => `
            <div class="pos-cart-item">
                <div>
                    <div style="font-weight:600;">${c.design_name || c.fg_code || c.barcode_id}</div>
                    <div class="meta">${c.barcode_id} · ${c.color || ''}</div>
                </div>
                <div style="display:flex;align-items:center;gap:10px;">
                    <div class="price">₹${Number(c.unit_price).toFixed(2)}</div>
                    <button onclick="removeCartItem(${i})" title="Remove">&times;</button>
                </div>
            </div>
        `).join('');
    }
    // refresh quote from backend (GST/discount breakdown)
    refreshQuote();
    const total = POS.quote ? Number(POS.quote.grand_total || 0)
                             : POS.cart.reduce((s, c) => s + Number(c.unit_price || 0), 0);
    document.getElementById('posTotal').textContent = '₹' + total.toFixed(2);
}

let _quoteTimer = null;
function refreshQuote() {
    if (_quoteTimer) clearTimeout(_quoteTimer);
    _quoteTimer = setTimeout(async () => {
        const el = document.getElementById('posBreakdown');
        if (!POS.cart.length) {
            POS.quote = null;
            if (el) el.innerHTML = '';
            document.getElementById('posTotal').textContent = '₹0.00';
            return;
        }
        try {
            const body = {
                store_id: POS.storeId,
                lines: POS.cart.map(c => ({ barcode: c.barcode_id, unit_price: c.unit_price, qty: 1 })),
                bill_discount: POS.billDiscount || 0,
                bill_discount_type: 'AMOUNT',
                coupon_code: POS.couponCode || null,
                customer_gstin: document.getElementById('posCustGstin')?.value?.trim() || null,
            };
            const r = await posApi('/pos/quote', { method: 'POST', body: JSON.stringify(body) });
            const b = r.breakdown;
            POS.quote = b;
            if (el) {
                const promo = b.promotion ? `<div style="color:#34d399;">Promo: ${b.promotion.name} (-${b.promotion.value}${b.promotion.rule_type.includes('PERCENT')||b.promotion.rule_type==='COUPON'?'%':'₹'})</div>` : '';
                el.innerHTML = `
                    <div>Taxable: ₹${Number(b.taxable_value).toFixed(2)}${b.discount_total ? ' · Discount: ₹'+Number(b.discount_total).toFixed(2) : ''}</div>
                    <div>CGST: ₹${Number(b.cgst_total).toFixed(2)} · SGST: ₹${Number(b.sgst_total).toFixed(2)}${b.igst_total ? ' · IGST: ₹'+Number(b.igst_total).toFixed(2) : ''}</div>
                    <div>Round-off: ₹${Number(b.round_off).toFixed(2)}</div>
                    ${promo}`;
            }
            document.getElementById('posTotal').textContent = '₹' + Number(b.grand_total).toFixed(2);
        } catch (e) {
            // leave cart total as-is on quote failure
        }
    }, 150);
}

function removeCartItem(idx) {
    POS.cart.splice(idx, 1);
    renderCart();
}


// ---------- Camera scan (native BarcodeDetector -> Html5Qrcode fallback) ----------
let _camStream = null;
let _camLoopToken = 0;
let _camFallback = null;

const _CAM_FORMATS_NATIVE = ['qr_code', 'code_128', 'code_39', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'itf'];

async function openCameraScan() {
    const modal = document.getElementById('camScanModal');
    const msg = document.getElementById('camScanMsg');
    if (!modal) return;
    modal.style.display = 'flex';
    if (msg) msg.textContent = 'Starting camera...';
    _camLoopToken++;
    const myToken = _camLoopToken;

    try {
        if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
            _camStream = await navigator.mediaDevices.getUserMedia({
                video: { facingMode: { ideal: 'environment' } }, audio: false
            });
        } else {
            throw new Error('Camera API unavailable');
        }

        // Prefer native BarcodeDetector (Chrome / Android WebView)
        if (typeof window.BarcodeDetector === 'function') {
            try {
                const supported = await (window.BarcodeDetector.getSupportedFormats ? window.BarcodeDetector.getSupportedFormats() : Promise.resolve([]));
                const use = _CAM_FORMATS_NATIVE.filter(f => !supported.length || supported.includes(f));
                const detector = new window.BarcodeDetector({ formats: use.length ? use : undefined });
                await _runNativeScanner(detector, myToken);
                return;
            } catch (e) {
                // fall through to html5-qrcode
            }
        }
        await _runFallbackScanner(myToken);
    } catch (e) {
        if (myToken !== _camLoopToken) return; // superseded
        if (msg) msg.textContent = 'Camera error: ' + (e.message || e);
        _stopCamera();
    }
}

async function _runNativeScanner(detector, myToken) {
    const reader = document.getElementById('camScanReader');
    const msg = document.getElementById('camScanMsg');
    reader.innerHTML = '<video id="camScanVideo" autoplay playsinline muted style="width:100%;height:auto;border-radius:8px;"></video>';
    const video = document.getElementById('camScanVideo');
    video.srcObject = _camStream;
    await video.play();
    if (msg) msg.textContent = 'Point the camera at a code...';
    const loop = async () => {
        if (myToken !== _camLoopToken) return;
        try {
            const codes = await detector.detect(video);
            if (codes && codes.length) {
                const text = codes[0].rawValue || '';
                if (text) {
                    _cameraDecoded(text);
                    return;
                }
            }
        } catch (e) {}
        setTimeout(loop, 200);
    };
    loop();
}

async function _runFallbackScanner(myToken) {
    const reader = document.getElementById('camScanReader');
    const msg = document.getElementById('camScanMsg');
    if (typeof window.Html5Qrcode !== 'function') {
        throw new Error('No camera decoder available');
    }
    reader.innerHTML = '<div id="camScanReaderInner" style="width:100%;"></div>';
    if (msg) msg.textContent = 'Point the camera at a code...';
    _camFallback = new window.Html5Qrcode('camScanReaderInner');
    let done = false;
    const onScan = (text) => {
        if (done) return;
        done = true;
        _cameraDecoded(text);
    };
    const config = { fps: 10, qrbox: (vw, vh) => ({ width: Math.min(vw * 0.8, 300), height: Math.min(vh * 0.8, 300) }) };
    const formats = window.Html5QrcodeSupportedFormats
        ? [window.Html5QrcodeSupportedFormats.QR_CODE, window.Html5QrcodeSupportedFormats.CODE_128,
           window.Html5QrcodeSupportedFormats.CODE_39, window.Html5QrcodeSupportedFormats.EAN_13,
           window.Html5QrcodeSupportedFormats.EAN_8, window.Html5QrcodeSupportedFormats.UPC_A,
           window.Html5QrcodeSupportedFormats.UPC_E, window.Html5QrcodeSupportedFormats.ITF]
        : undefined;
    await _camFallback.start({ facingMode: 'environment' }, config, onScan, () => {});
    // note: html5-qrcode opens its own stream; close our duplicate if any
    if (_camStream) { _camStream.getTracks().forEach(t => t.stop()); _camStream = null; }
}

function _cameraDecoded(text) {
    closeCameraScan();
    addUnitByCode(text);
}

function _stopCamera() {
    _camLoopToken++;
    if (_camFallback) {
        try { _camFallback.stop().then(() => _camFallback.clear()).catch(() => {}); } catch (e) {}
        _camFallback = null;
    }
    if (_camStream) {
        try { _camStream.getTracks().forEach(t => t.stop()); } catch (e) {}
        _camStream = null;
    }
    const reader = document.getElementById('camScanReader');
    if (reader) reader.innerHTML = '';
}

function closeCameraScan() {
    _stopCamera();
    const modal = document.getElementById('camScanModal');
    if (modal) modal.style.display = 'none';
    const msg = document.getElementById('camScanMsg');
    if (msg) msg.textContent = '';
    const inp = document.getElementById('scanInput');
    if (inp) inp.focus();
}

window.openCameraScan = openCameraScan;
window.closeCameraScan = closeCameraScan;
window.addUnitByCode = addUnitByCode;

// ---------- Session ----------
function openSessionModal() {
    document.getElementById('openCash').value = '0';
    document.getElementById('sessionModal').classList.add('active');
}
async function doOpenSession() {
    const opening = parseFloat(document.getElementById('openCash').value) || 0;
    if (!POS.storeId) { showPosMsg('No store selected', true); return; }
    try {
        const r = await posApi('/pos/session/open', { method: 'POST', body: JSON.stringify({ store_id: POS.storeId, opening_cash: opening }) });
        POS.sessionId = r.session_id;
        document.getElementById('sessionModal').classList.remove('active');
        await loadCurrentSession();
    } catch (e) { showPosMsg('Open session failed: ' + e.message, true); }
}
function closeSession() {
    if (!POS.sessionId) { showPosMsg('No open session', true); return; }
    document.getElementById('closeCash').value = '0';
    document.getElementById('posCloseSessionModal').classList.add('active');
}
async function confirmCloseSession() {
    const closing = parseFloat(document.getElementById('closeCash').value) || 0;
    try {
        await posApi('/pos/session/close', { method: 'POST', body: JSON.stringify({ session_id: POS.sessionId, closing_cash: closing }) });
        document.getElementById('posCloseSessionModal').classList.remove('active');
        await loadCurrentSession();
        showPosMsg('Session closed');
    } catch (e) { showPosMsg('Close failed: ' + e.message, true); }
}

// ---------- Payment ----------
function _payGrandTotal() {
    return POS.quote ? Number(POS.quote.grand_total || 0)
                     : POS.cart.reduce((s, c) => s + Number(c.unit_price || 0), 0);
}

function addTenderRow(method = 'CASH', amount = null, ref = '') {
    const wrap = document.getElementById('payTenderRows');
    if (!wrap) return;
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;gap:6px;align-items:center;';
    row.innerHTML = `
        <select class="t-method" style="flex:1;padding:8px;border-radius:6px;border:1px solid #30363d;background:#0d1117;color:#e6edf3;">
            <option>CASH</option><option>UPI</option><option>CARD</option><option>GIFT</option><option>WALLET</option><option>CREDIT</option>
        </select>
        <input type="number" class="t-amount" step="0.01" placeholder="Amount" style="width:110px;padding:8px;border-radius:6px;border:1px solid #30363d;background:#0d1117;color:#e6edf3;">
        <input type="text" class="t-ref" placeholder="Ref/Voucher" style="width:100px;padding:8px;border-radius:6px;border:1px solid #30363d;background:#0d1117;color:#e6edf3;">
        <button class="btn btn-outline" style="padding:6px 10px;" onclick="this.parentElement.remove(); updatePayChange();">&times;</button>`;
    wrap.appendChild(row);
    row.querySelector('.t-method').value = method;
    const amtEl = row.querySelector('.t-amount');
    if (amount !== null) amtEl.value = Number(amount).toFixed(2);
    row.querySelector('.t-ref').value = ref || '';
    row.querySelector('.t-amount').addEventListener('input', updatePayChange);
    updatePayChange();
}

function updatePayChange() {
    const el = document.getElementById('payChange');
    if (!el) return;
    let sum = 0;
    document.querySelectorAll('#payTenderRows .t-amount').forEach(i => { sum += parseFloat(i.value) || 0; });
    const total = _payGrandTotal();
    const diff = sum - total;
    el.textContent = Math.abs(diff) < 0.01 ? 'Exact ✓' : (diff > 0 ? 'Change: ₹' + diff.toFixed(2) : 'Short: ₹' + Math.abs(diff).toFixed(2));
    el.style.color = diff >= -0.01 ? '#34d399' : '#ea4335';
}

function openPayModal(method) {
    if (!POS.cart.length) { showPosMsg('Cart is empty', true); return; }
    const total = _payGrandTotal();
    document.getElementById('payGrandTotal').textContent = '₹' + total.toFixed(2);
    const wrap = document.getElementById('payTenderRows');
    if (wrap) wrap.innerHTML = '';
    addTenderRow(method === 'SPLIT' ? 'CASH' : method, total);
    document.getElementById('payModal').classList.add('active');
}

function genOfflineId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'off-' + Date.now() + '-' + Math.random().toString(16).slice(2, 10);
}

async function commitSale() {
    const tenders = [];
    document.querySelectorAll('#payTenderRows > div').forEach(row => {
        const method = row.querySelector('.t-method')?.value || 'CASH';
        const amount = parseFloat(row.querySelector('.t-amount')?.value) || 0;
        const ref = row.querySelector('.t-ref')?.value?.trim() || null;
        if (amount > 0) tenders.push({ method, amount, ref });
    });
    const total = _payGrandTotal();
    const sum = tenders.reduce((s, t) => s + t.amount, 0);
    if (Math.abs(sum - total) > 0.01) { showPosMsg('Tender sum must equal grand total', true); return; }

    const payload = {
        store_id: POS.storeId,
        session_id: POS.sessionId,
        offline_id: genOfflineId(),
        channel: 'STORE',
        payment_method: tenders.length === 1 ? tenders[0].method : 'SPLIT',
        paid_amount: sum,
        lines: POS.cart.map(c => ({ barcode: c.barcode_id, unit_price: c.unit_price, qty: 1 })),
        tenders,
        coupon_code: POS.couponCode || null,
        bill_discount: POS.billDiscount || 0,
        bill_discount_type: 'AMOUNT',
        customer_name: document.getElementById('posCustName')?.value?.trim() || null,
        customer_phone: document.getElementById('posCustPhone')?.value?.trim() || null,
        customer_gstin: document.getElementById('posCustGstin')?.value?.trim() || null,
        discount_request_id: (typeof POS.discountRequestId !== 'undefined' && POS.discountRequestId) ? POS.discountRequestId : undefined,
    };

    document.getElementById('payModal').classList.remove('active');
    try {
        const r = await posApi('/pos/sale', { method: 'POST', body: JSON.stringify(payload) });
        recordHistory(r, payload);
        POS.cart = [];
        POS.quote = null;
        POS.couponCode = '';
        POS.billDiscount = 0;
        if (typeof POS.discountRequestId !== 'undefined') POS.discountRequestId = null;
        document.getElementById('posCoupon').value = '';
        document.getElementById('posBillDisc').value = '';
        renderCart();
        showPosMsg('Sale complete · ' + (r.invoice_number || ('Order #' + r.order_id)));
        printReceipt(r, payload);
    } catch (e) {
        queueOfflineSale(payload);
        POS.cart = [];
        renderCart();
        showPosMsg('Offline — sale queued for sync', false);
    }
}

function recordHistory(r, payload) {
    POS.history.unshift({ id: r.order_id, total: r.total, method: payload.payment_method, invoice: r.erpnext_invoice });
    const el = document.getElementById('posHistory');
    if (!el) return;
    el.innerHTML = POS.history.map(h => `
        <div class="pos-history-item">
            <span>#${h.id} · ${h.method}</span>
            <span>₹${Number(h.total || 0).toFixed(2)} ${h.invoice ? '· ' + h.invoice : ''}</span>
        </div>`).join('');
}

// ---------- Return ----------
function openReturnModal() {
    document.getElementById('returnBarcode').value = '';
    document.getElementById('returnModal').classList.add('active');
    setTimeout(() => document.getElementById('returnBarcode').focus(), 50);
}
async function commitReturn() {
    const bc = (document.getElementById('returnBarcode').value || '').trim();
    if (!bc) return;
    try {
        const r = await posApi('/pos/return', { method: 'POST', body: JSON.stringify({ barcode: bc, store_id: POS.storeId }) });
        document.getElementById('returnModal').classList.remove('active');
        showPosMsg('Returned ' + r.barcode);
    } catch (e) { showPosMsg('Return failed: ' + e.message, true); }
}

// ---------- Offline Queue (localStorage) ----------
function offlineQueueKey() { return 'pos_offline_queue'; }
function queueOfflineSale(payload) {
    const q = JSON.parse(localStorage.getItem(offlineQueueKey()) || '[]');
    q.push(payload);
    localStorage.setItem(offlineQueueKey(), JSON.stringify(q));
    updateOfflineCount();
}
function updateOfflineCount() {
    const q = JSON.parse(localStorage.getItem(offlineQueueKey()) || '[]');
    const el = document.getElementById('posOfflineCount');
    if (el) el.textContent = q.length;
}
async function flushOfflineQueue() {
    const q = JSON.parse(localStorage.getItem(offlineQueueKey()) || '[]');
    if (!q.length) return;
    const remaining = [];
    for (const p of q) {
        try {
            const r = await posApi('/pos/sale', { method: 'POST', body: JSON.stringify(p) });
            recordHistory(r, p);
        } catch (e) {
            remaining.push(p);
        }
    }
    localStorage.setItem(offlineQueueKey(), JSON.stringify(remaining));
    updateOfflineCount();
}

// ---------- Receipt Print ----------
function printReceipt(r, payload) {
    const w = window.open('', '_blank', 'width=380,height=700');
    if (!w) return;
    const t = r.tenant || {};
    const st = r.store || {};
    const cust = r.customer || {};
    const lines = (r.lines || []).map(l => {
        const disc = l.discount_amount ? ` (-₹${Number(l.discount_amount).toFixed(2)})` : '';
        return `<tr>
            <td>${l.design_name || l.fg_code || l.barcode_id}<br><span style="font-size:10px;color:#555;">${l.barcode_id} · HSN ${l.hsn_code || '-'} · ${l.tax_rate}%</span></td>
            <td style="text-align:right;">${l.qty}<br>₹${Number(l.unit_price).toFixed(2)}${disc}</td>
        </tr>`;
    }).join('');
    const tenders = (r.tenders || []).map(tn => `<div>${tn.method}${tn.ref ? ' (' + tn.ref + ')' : ''}: ₹${Number(tn.amount).toFixed(2)}</div>`).join('');
    const gstBlock = r.igst
        ? `<div>IGST: ₹${Number(r.igst).toFixed(2)}</div>`
        : `<div>CGST: ₹${Number(r.cgst).toFixed(2)} &nbsp; SGST: ₹${Number(r.sgst).toFixed(2)}</div>`;

    w.document.write(`<html><head><title>Invoice ${r.invoice_number || r.order_id}</title>
      <style>
        body{font-family:monospace;padding:10px;font-size:12px;color:#000;}
        .hdr{text-align:center;margin-bottom:6px;}
        .hdr h3{margin:0;font-size:15px;}
        .hdr div{font-size:11px;}
        table{width:100%;border-collapse:collapse;margin:6px 0;}
        td,th{padding:3px 0;text-align:left;vertical-align:top;border-bottom:1px dashed #999;}
        .tot{display:flex;justify-content:space-between;font-weight:bold;margin-top:4px;}
        .row{display:flex;justify-content:space-between;font-size:11px;}
        hr{border:none;border-top:1px dashed #333;margin:5px 0;}
      </style></head><body>
      <div class="hdr">
        <h3>${t.legal_name || t.name || 'ONN Apparel'}</h3>
        <div>${t.address || ''}</div>
        <div>GSTIN: ${t.gstin || '-'} · ${t.state || ''}</div>
      </div>
      <hr>
      <div><b>Store:</b> ${st.name || st.id || POS.storeId} (${st.id || ''})</div>
      <div>${st.address || ''}${st.gstin ? ' · GSTIN: ' + st.gstin : ''}</div>
      <hr>
      <div><b>Tax Invoice:</b> ${r.invoice_number || ('#' + r.order_id)}</div>
      <div>Date: ${new Date().toLocaleString()}</div>
      ${cust.name ? `<div>Customer: ${cust.name}${cust.phone ? ' · ' + cust.phone : ''}${cust.gstin ? ' · GSTIN: ' + cust.gstin : ''}</div>` : ''}
      <hr>
      <table><thead><tr><th>Item</th><th style="text-align:right;">Qty / Rate</th></tr></thead><tbody>${lines}</tbody></table>
      <div class="row"><span>Taxable</span><span>₹${Number(r.taxable).toFixed(2)}</span></div>
      ${r.discount_total ? `<div class="row"><span>Discount</span><span>-₹${Number(r.discount_total).toFixed(2)}</span></div>` : ''}
      ${gstBlock}
      <div class="row"><span>Round-off</span><span>₹${Number(r.round_off || 0).toFixed(2)}</span></div>
      <hr>
      <div class="tot"><span>GRAND TOTAL</span><span>₹${Number(r.total).toFixed(2)}</span></div>
      <hr>
      <div style="font-size:11px;"><b>Tenders</b>${tenders || '<div>' + (payload.payment_method || 'CASH') + '</div>'}</div>
      ${r.erpnext_invoice ? `<hr><div style="font-size:10px;color:#555;">ERPNext: ${r.erpnext_invoice}</div>` : ''}
      <p style="text-align:center;font-size:11px;">Thank you!</p>
      <script>window.onload=function(){window.print();}<\/script>
      </body></html>`);
    w.document.close();
}

document.addEventListener('DOMContentLoaded', posInit);


async function openStorePicker() {
    const sel = document.getElementById('posStoreSelect');
    sel.innerHTML = '<option value="">Loading...</option>';
    document.getElementById('posStoreModal').classList.add('active');
    try {
        const stores = await posApi('/stores');
        const list = (stores || []).filter(s => s.type === 'RETAIL' || s.type === 'POS');
        const target = list.length ? list : (stores || []);
        sel.innerHTML = target.map(s => `<option value="${s.id}">${s.name} (${s.id})</option>`).join('') || '<option value="">No stores found</option>';
    } catch (e) {
        sel.innerHTML = '<option value="">Error loading stores</option>';
    }
}

async function confirmStoreSelection() {
    const val = document.getElementById('posStoreSelect').value;
    if (!val) return;
    localStorage.setItem('pos_selected_store', val);
    document.getElementById('posStoreModal').classList.remove('active');
    POS.storeId = val;
    document.getElementById('posStoreId').textContent = val;
    document.getElementById('posStoreName').textContent = val;
    await loadCurrentSession();
    renderCart();
    updateOfflineCount();
    wireScanInput();
    flushOfflineQueue();
}

window.confirmStoreSelection = confirmStoreSelection;
window.addTenderRow = addTenderRow;
window.updatePayChange = updatePayChange;

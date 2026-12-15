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

function wireScanInput() {
    const inp = document.getElementById('scanInput');
    if (!inp) return;
    inp.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') { ev.preventDefault(); scanUnit(); }
    });
    inp.focus();
}

async function scanUnit() {
    const inp = document.getElementById('scanInput');
    const code = (inp.value || '').trim();
    if (!code) return;
    inp.value = '';
    try {
        const u = await posApi('/fg-unit/lookup/' + encodeURIComponent(code));
        if (u.status !== 'IN_STOCK') {
            showPosMsg(`Unit ${u.barcode_id} is ${u.status} — cannot sell`, true);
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
    const total = POS.cart.reduce((s, c) => s + Number(c.unit_price || 0), 0);
    document.getElementById('posTotal').textContent = '₹' + total.toFixed(2);
}

function removeCartItem(idx) {
    POS.cart.splice(idx, 1);
    renderCart();
}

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
function openPayModal(method) {
    if (!POS.cart.length) { showPosMsg('Cart is empty', true); return; }
    const total = POS.cart.reduce((s, c) => s + Number(c.unit_price || 0), 0);
    document.getElementById('payMethod').value = method;
    document.getElementById('payAmount').value = total.toFixed(2);
    document.getElementById('payChange').textContent = '';
    document.getElementById('payModal').classList.add('active');
    const amt = document.getElementById('payAmount');
    amt.oninput = () => {
        const diff = (parseFloat(amt.value) || 0) - total;
        document.getElementById('payChange').textContent = diff >= 0 ? 'Change: ₹' + diff.toFixed(2) : 'Short: ₹' + Math.abs(diff).toFixed(2);
    };
}

function genOfflineId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'off-' + Date.now() + '-' + Math.random().toString(16).slice(2, 10);
}

async function commitSale() {
    const method = document.getElementById('payMethod').value;
    const paid = parseFloat(document.getElementById('payAmount').value) || 0;
    const total = POS.cart.reduce((s, c) => s + Number(c.unit_price || 0), 0);
    if (paid < total) { showPosMsg('Paid amount is less than total', true); return; }

    const payload = {
        store_id: POS.storeId,
        session_id: POS.sessionId,
        offline_id: genOfflineId(),
        payment_method: method,
        paid_amount: paid,
        lines: POS.cart.map(c => ({ barcode: c.barcode_id, unit_price: c.unit_price })),
    };

    document.getElementById('payModal').classList.remove('active');
    try {
        const r = await posApi('/pos/sale', { method: 'POST', body: JSON.stringify(payload) });
        recordHistory(r, payload);
        POS.cart = [];
        renderCart();
        showPosMsg('Sale complete · Order #' + r.order_id + (r.erpnext_invoice ? ' · Inv ' + r.erpnext_invoice : ''));
        printReceipt(r, payload);
    } catch (e) {
        // offline fallback: queue locally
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
    const w = window.open('', '_blank', 'width=360,height=600');
    if (!w) return;
    const lines = payload.lines.map(l => `<tr><td>${l.barcode}</td><td>₹${Number(l.unit_price).toFixed(2)}</td></tr>`).join('');
    w.document.write(`<html><head><title>Receipt #${r.order_id}</title>
      <style>body{font-family:monospace;padding:10px;font-size:12px;}table{width:100%;border-collapse:collapse;}td,th{padding:2px 0;text-align:left;}</style>
      </head><body>
      <h3>ONNerp POS</h3>
      <div>Store: ${POS.storeId}</div>
      <div>Order #${r.order_id} · ${payload.payment_method}</div>
      <div>${new Date().toLocaleString()}</div>
      <hr>
      <table><thead><tr><th>Barcode</th><th>Amount</th></tr></thead><tbody>${lines}</tbody></table>
      <hr>
      <div><b>Total: ₹${Number(r.total).toFixed(2)}</b></div>
      ${r.erpnext_invoice ? `<div>ERPNext Invoice: ${r.erpnext_invoice}</div>` : ''}
      <p>Thank you!</p>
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

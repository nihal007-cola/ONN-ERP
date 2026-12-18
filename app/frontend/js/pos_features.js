// ==============================================================
// ONNerp POS — Phase 4/5 feature UI (additive module)
// Manual discount OTP, layaways, petty expenses, gift vouchers,
// exchange, cash denominations + X/Z, order list/void, held bills.
// Uses pos.js globals: POS, posApi(), showPosMsg(), refreshQuote().
// ==============================================================
(function () {
  const F = {};

  function el(id) { return document.getElementById(id); }
  function money(n) { return '₹' + Number(n || 0).toFixed(2); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

  // ---------- tiny modal helper (own DOM) ----------
  function featureModal(id, title, bodyHtml, footerHtml) {
    let m = el(id);
    if (!m) {
      m = document.createElement('div');
      m.className = 'modal';
      m.id = id;
      m.style.cssText = 'display:none;position:fixed;inset:0;background:rgba(0,0,0,0.75);z-index:9000;align-items:center;justify-content:center;';
      m.innerHTML = '<div class="modal-box" style="background:#161b22;border:1px solid #30363d;border-radius:10px;padding:18px;max-width:560px;width:94%;max-height:88vh;overflow:auto;color:#e6edf3;">' +
        '<button class="modal-close" onclick="POSF.close(\'' + id + '\')" style="float:right;background:none;border:none;color:#8b949e;font-size:22px;cursor:pointer;">&times;</button>' +
        '<h2 style="margin:0 0 10px;font-size:17px;">' + title + '</h2>' +
        '<div data-body></div><div data-footer style="margin-top:12px;display:flex;gap:8px;justify-content:flex-end;"></div></div>';
      document.body.appendChild(m);
    }
    m.querySelector('[data-body]').innerHTML = bodyHtml || '';
    m.querySelector('[data-footer]').innerHTML = footerHtml || '';
    m.style.display = 'flex';
    return m;
  }
  F.close = function (id) { const m = el(id); if (m) m.style.display = 'none'; };

  // ---------- toolbar injected into POS ----------
  function injectToolbar() {
    if (el('posFeatureBar')) return;
    const host = document.querySelector('.pos-cart') || document.querySelector('.pos-left') || document.body;
    const bar = document.createElement('div');
    bar.id = 'posFeatureBar';
    bar.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin:8px 0;';
    const btns = [
      ['Manual Discount (OTP)', 'POSF.openDiscount()'],
      ['Layaways', 'POSF.openLayaways()'],
      ['Petty Expense', 'POSF.openPetty()'],
      ['Gift Vouchers', 'POSF.openVouchers()'],
      ['Exchange', 'POSF.openExchange()'],
      ['Held Bills', 'POSF.openHeld()'],
      ['Orders', 'POSF.openOrders()'],
      ['X/Z Report', 'POSF.openXZ()'],
      ['BOPIS / Stock', 'POSF.openBopis()'],
    ];
    btns.forEach(([label, fn]) => {
      const b = document.createElement('button');
      b.className = 'btn btn-outline';
      b.style.cssText = 'padding:6px 10px;font-size:12px;';
      b.textContent = label;
      b.setAttribute('onclick', fn);
      bar.appendChild(b);
    });
    host.insertBefore(bar, host.firstChild);
  }

  // ============================================================
  // 1) MANUAL DISCOUNT (OTP APPROVAL)
  // ============================================================
  F.openDiscount = function () {
    const body = `
      <div style="font-size:13px;color:#8b949e;margin-bottom:8px;">Request a manual discount. A manager/admin approves with a 6-digit OTP.</div>
      <div class="form-group"><label>Type</label>
        <select id="fdDiscType" style="font-size:14px;padding:8px;width:100%;">
          <option value="PCT">Percent (%)</option><option value="AMOUNT">Amount (₹)</option>
        </select></div>
      <div class="form-group"><label>Value</label><input id="fdDiscValue" type="number" step="0.01" style="font-size:14px;padding:8px;width:100%;"></div>
      <div class="form-group"><label>Reason</label><input id="fdDiscReason" type="text" placeholder="optional" style="font-size:14px;padding:8px;width:100%;"></div>
      <div id="fdDiscOut" style="font-size:13px;color:#f59e0b;margin-top:8px;"></div>`;
    const footer = `
      <button class="btn btn-outline" onclick="POSF.close('fdDiscModal')">Close</button>
      <button class="btn btn-primary" onclick="POSF.requestDiscount()">Request OTP</button>
      <button class="btn btn-success" onclick="POSF.approveDiscount()">Approve (manager)</button>`;
    featureModal('fdDiscModal', 'Manual Discount (OTP)', body, footer);
  };
  F.requestDiscount = async function () {
    try {
      const type = el('fdDiscType').value;
      const value = parseFloat(el('fdDiscValue').value) || 0;
      if (value <= 0) { el('fdDiscOut').textContent = 'Enter a discount value'; return; }
      const lines = (POS.cart || []).map(c => ({ barcode: c.barcode_id, qty: 1 }));
      if (!lines.length) { el('fdDiscOut').textContent = 'Cart is empty'; return; }
      const r = await posApi('/pos/discount/request', { method: 'POST', body: JSON.stringify({
        store_id: POS.storeId, discount_type: type, discount_value: value,
        lines, reason: el('fdDiscReason').value || null,
      })});
      F._discRequestId = r.request_id;
      el('fdDiscOut').innerHTML = 'Request #' + r.request_id + ' created. OTP (dev): <b>' + esc(r.otp_debug) + '</b>';
    } catch (e) { el('fdDiscOut').textContent = 'Error: ' + e.message; }
  };
  F.approveDiscount = async function () {
    const rid = F._discRequestId;
    const otp = prompt('Enter manager OTP for request #' + rid);
    if (!rid || !otp) return;
    try {
      const r = await posApi('/pos/discount/approve', { method: 'POST', body: JSON.stringify({ request_id: rid, otp }) });
      POS.discountRequestId = rid;
      el('fdDiscOut').innerHTML = '<span style="color:#34d399;">Approved ✓</span> — will apply at sale.';
      showPosMsg('Discount approved — applies at checkout');
    } catch (e) { el('fdDiscOut').textContent = 'Approve error: ' + e.message; }
  };

  // ============================================================
  // 2) LAYAWAYS
  // ============================================================
  F.openLayaways = async function () {
    featureModal('fdLayModal', 'Layaways', '<div id="fdLayBody">Loading…</div>',
      '<button class="btn btn-outline" onclick="POSF.close(\'fdLayModal\')">Close</button><button class="btn btn-primary" onclick="POSF.openLayCreate()">+ New Layaway</button>');
    await F._loadLayaways();
  };
  F._loadLayaways = async function () {
    try {
      const rows = await posApi('/pos/layaways');
      const b = el('fdLayBody');
      if (!rows.length) { b.innerHTML = '<div style="color:#8b949e;">No layaways.</div>'; return; }
      b.innerHTML = rows.map(l => `<div style="border:1px solid #30363d;border-radius:6px;padding:8px;margin-bottom:6px;font-size:13px;">
        <b>#${l.id}</b> ${esc(l.customer_name)} · ${l.status} · total ${money(l.total_amount)} · paid ${money(l.paid_amount)} · <span style="color:#f59e0b;">bal ${money(l.balance_amount)}</span>
        <div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;">
          ${l.status === 'ACTIVE' ? `<button class="btn btn-outline" style="font-size:11px;padding:3px 8px;" onclick="POSF.layPay(${l.id})">Pay</button>
          <button class="btn btn-success" style="font-size:11px;padding:3px 8px;" onclick="POSF.layComplete(${l.id})">Complete</button>
          <button class="btn btn-danger" style="font-size:11px;padding:3px 8px;" onclick="POSF.layCancel(${l.id})">Cancel</button>` : ''}
        </div></div>`).join('');
    } catch (e) { el('fdLayBody').textContent = 'Error: ' + e.message; }
  };
  F.openLayCreate = function () {
    const lines = (POS.cart || []).map(c => c.barcode_id);
    const body = `
      <div class="form-group"><label>Customer name</label><input id="fdLayName" style="width:100%;"></div>
      <div class="form-group"><label>Phone</label><input id="fdLayPhone" style="width:100%;"></div>
      <div class="form-group"><label>Initial payment ₹</label><input id="fdLayInitial" type="number" step="0.01" value="0" style="width:100%;"></div>
      <div style="font-size:12px;color:#8b949e;">Reserves cart units: ${lines.length ? esc(lines.join(', ')) : '(cart empty)'}</div>
      <div id="fdLayOut" style="color:#f59e0b;font-size:13px;margin-top:8px;"></div>`;
    featureModal('fdLayCreate', 'New Layaway', body,
      '<button class="btn btn-outline" onclick="POSF.close(\'fdLayCreate\')">Cancel</button><button class="btn btn-primary" onclick="POSF.createLayaway()">Create</button>');
  };
  F.createLayaway = async function () {
    try {
      const lines = (POS.cart || []).map(c => ({ barcode: c.barcode_id, qty: 1 }));
      if (!lines.length) { el('fdLayOut').textContent = 'Cart empty'; return; }
      const r = await posApi('/pos/layaways', { method: 'POST', body: JSON.stringify({
        store_id: POS.storeId, customer_name: el('fdLayName').value || 'Customer',
        customer_phone: el('fdLayPhone').value || null, lines,
        initial_payment: parseFloat(el('fdLayInitial').value) || 0,
      })});
      F.close('fdLayCreate'); POS.cart = []; renderCart(); refreshQuote();
      showPosMsg('Layaway #' + r.layaway.id + ' created');
      await F._loadLayaways();
    } catch (e) { el('fdLayOut').textContent = 'Error: ' + e.message; }
  };
  F.layPay = async function (id) {
    const amt = parseFloat(prompt('Payment amount') || '0'); if (!amt) return;
    try { await posApi('/pos/layaways/' + id + '/payment', { method: 'POST', body: JSON.stringify({ amount: amt, method: 'CASH' }) }); await F._loadLayaways(); } catch (e) { alert(e.message); }
  };
  F.layComplete = async function (id) { try { await posApi('/pos/layaways/' + id + '/complete', { method: 'POST' }); await F._loadLayaways(); } catch (e) { alert(e.message); } };
  F.layCancel = async function (id) { try { await posApi('/pos/layaways/' + id + '/cancel', { method: 'POST' }); await F._loadLayaways(); } catch (e) { alert(e.message); } };

  // ============================================================
  // 3) PETTY EXPENSES
  // ============================================================
  F.openPetty = async function () {
    const body = `
      <div class="form-group"><label>Category</label><input id="fdPetCat" placeholder="COURIER / STATIONERY / TEA …" style="width:100%;"></div>
      <div class="form-group"><label>Amount ₹</label><input id="fdPetAmt" type="number" step="0.01" style="width:100%;"></div>
      <div class="form-group"><label>Method</label><select id="fdPetMethod" style="width:100%;"><option>CASH</option><option>UPI</option><option>CARD</option></select></div>
      <div class="form-group"><label>Paid to</label><input id="fdPetPayee" style="width:100%;"></div>
      <div id="fdPetOut" style="font-size:13px;color:#f59e0b;"></div>`;
    featureModal('fdPetModal', 'Petty Expenses', body,
      '<button class="btn btn-outline" onclick="POSF.close(\'fdPetModal\')">Close</button><button class="btn btn-primary" onclick="POSF.addPetty()">Add</button><button class="btn btn-outline" onclick="POSF._loadPetty()">Refresh</button>');
  };
  F.addPetty = async function () {
    try {
      const r = await posApi('/pos/petty-expenses', { method: 'POST', body: JSON.stringify({
        store_id: POS.storeId, session_id: POS.sessionId, category: el('fdPetCat').value || 'MISC',
        amount: parseFloat(el('fdPetAmt').value) || 0, payment_method: el('fdPetMethod').value,
        paid_to: el('fdPetPayee').value || null,
      })});
      el('fdPetOut').textContent = 'Added #' + r.expense.id; el('fdPetAmt').value = '';
    } catch (e) { el('fdPetOut').textContent = 'Error: ' + e.message; }
  };
  F._loadPetty = async function () {
    try {
      const q = POS.sessionId ? ('?session_id=' + POS.sessionId) : ('?store_id=' + POS.storeId);
      const rows = await posApi('/pos/petty-expenses' + q);
      el('fdPetOut').innerHTML = rows.length ? rows.slice(0, 20).map(r => `<div>#${r.id} ${esc(r.category)} ${money(r.amount)} ${r.payment_method}</div>`).join('') : 'No petty expenses.';
    } catch (e) { el('fdPetOut').textContent = 'Error: ' + e.message; }
  };

  // ============================================================
  // 4) GIFT VOUCHERS
  // ============================================================
  F.openVouchers = async function () {
    const body = `
      <div class="form-group"><label>Issue amount ₹</label><input id="fdGvAmt" type="number" step="0.01" style="width:100%;"></div>
      <div class="form-group"><label>Expires in days</label><input id="fdGvDays" type="number" value="30" style="width:100%;"></div>
      <div class="form-group"><label>Issuer</label><select id="fdGvType" style="width:100%;"><option value="IN_HOUSE">IN_HOUSE</option><option value="THIRD_PARTY">THIRD_PARTY</option></select></div>
      <div class="form-group"><label>Approval ref (third-party)</label><input id="fdGvRef" style="width:100%;"></div>
      <div class="form-group"><label>Voucher code (void / balance)</label><input id="fdGvCode" placeholder="GV-XXXX" style="width:100%;"></div>
      <div id="fdGvOut" style="font-size:13px;color:#f59e0b;"></div>`;
    featureModal('fdGvModal', 'Gift Vouchers', body,
      '<button class="btn btn-outline" onclick="POSF.close(\'fdGvModal\')">Close</button><button class="btn btn-primary" onclick="POSF.issueVoucher()">Issue</button><button class="btn btn-outline" onclick="POSF.checkVoucher()">Balance</button><button class="btn btn-danger" onclick="POSF.voidVoucher()">Void</button>');
  };
  F.issueVoucher = async function () {
    try {
      const r = await posApi('/pos/gift-vouchers', { method: 'POST', body: JSON.stringify({
        amount: parseFloat(el('fdGvAmt').value) || 0, expires_in_days: parseInt(el('fdGvDays').value) || 30,
        issuer_type: el('fdGvType').value, approval_ref: el('fdGvRef').value || null,
      })});
      el('fdGvOut').innerHTML = 'Issued <b>' + esc(r.code) + '</b> (' + money(r.balance) + ')';
    } catch (e) { el('fdGvOut').textContent = 'Error: ' + e.message; }
  };
  F.checkVoucher = async function () {
    try { const r = await posApi('/pos/gift-vouchers/' + encodeURIComponent(el('fdGvCode').value.trim())); el('fdGvOut').textContent = r.code + ' · ' + r.status + ' · ' + money(r.balance_amount); }
    catch (e) { el('fdGvOut').textContent = 'Error: ' + e.message; }
  };
  F.voidVoucher = async function () {
    try { const r = await posApi('/pos/gift-vouchers/' + encodeURIComponent(el('fdGvCode').value.trim()) + '/void', { method: 'POST' }); el('fdGvOut').textContent = r.code + ' → ' + r.status; }
    catch (e) { el('fdGvOut').textContent = 'Error: ' + e.message; }
  };

  // ============================================================
  // 5) EXCHANGE
  // ============================================================
  F.openExchange = function () {
    const body = `
      <div class="form-group"><label>Original (sold) barcode</label><input id="fdExOrig" style="width:100%;"></div>
      <div class="form-group"><label>New (in-stock) barcode</label><input id="fdExNew" style="width:100%;"></div>
      <div id="fdExOut" style="font-size:13px;color:#f59e0b;"></div>`;
    featureModal('fdExModal', 'Exchange', body,
      '<button class="btn btn-outline" onclick="POSF.close(\'fdExModal\')">Close</button><button class="btn btn-primary" onclick="POSF.doExchange()">Exchange</button>');
  };
  F.doExchange = async function () {
    try {
      const r = await posApi('/pos/exchange', { method: 'POST', body: JSON.stringify({
        store_id: POS.storeId, original_barcode: el('fdExOrig').value.trim(), new_barcode: el('fdExNew').value.trim(),
      })});
      el('fdExOut').innerHTML = 'Exchange done · ' + r.direction + ' ' + money(r.difference) + ' · CN ' + esc(r.credit_note_number) + ' · Inv ' + esc(r.new_invoice_number);
    } catch (e) { el('fdExOut').textContent = 'Error: ' + e.message; }
  };

  // ============================================================
  // 6) HELD BILLS
  // ============================================================
  F.openHeld = async function () {
    featureModal('fdHeldModal', 'Held Bills', '<div id="fdHeldBody">Loading…</div>',
      '<button class="btn btn-outline" onclick="POSF.close(\'fdHeldModal\')">Close</button><button class="btn btn-primary" onclick="POSF.holdCurrent()">Hold Current Cart</button>');
    await F._loadHeld();
  };
  F.holdCurrent = async function () {
    try {
      const lines = (POS.cart || []).map(c => ({ barcode: c.barcode_id, qty: 1 }));
      if (!lines.length) { alert('Cart empty'); return; }
      await posApi('/pos/held-bills', { method: 'POST', body: JSON.stringify({ store_id: POS.storeId, session_id: POS.sessionId, lines }) });
      POS.cart = []; renderCart(); refreshQuote(); await F._loadHeld();
    } catch (e) { alert(e.message); }
  };
  F._loadHeld = async function () {
    try {
      const rows = await posApi('/pos/held-bills');
      const b = el('fdHeldBody');
      b.innerHTML = rows.length ? rows.map(h => `<div style="border:1px solid #30363d;border-radius:6px;padding:8px;margin-bottom:6px;font-size:13px;">
        #${h.id} ${h.label ? esc(h.label) : ''} · ${h.status}
        ${h.status === 'HOLD' ? `<div style="margin-top:6px;"><button class="btn btn-success" style="font-size:11px;padding:3px 8px;" onclick="POSF.resumeHeld(${h.id})">Resume</button>
          <button class="btn btn-danger" style="font-size:11px;padding:3px 8px;" onclick="POSF.cancelHeld(${h.id})">Cancel</button></div>` : ''}</div>`).join('') : 'No held bills.';
    } catch (e) { el('fdHeldBody').textContent = 'Error: ' + e.message; }
  };
  F.resumeHeld = async function (id) {
    try {
      const r = await posApi('/pos/held-bills/' + id + '/resume', { method: 'POST' });
      const lines = r.held_bill.lines || [];
      POS.cart = [];
      for (const ln of lines) { try { await addUnitByCode(ln.barcode); } catch (e) {} }
      renderCart(); refreshQuote(); F.close('fdHeldModal'); showPosMsg('Resumed held bill #' + id);
    } catch (e) { alert(e.message); }
  };
  F.cancelHeld = async function (id) { try { await posApi('/pos/held-bills/' + id + '/cancel', { method: 'POST' }); await F._loadHeld(); } catch (e) { alert(e.message); } };

  // ============================================================
  // 7) ORDERS (list / void)
  // ============================================================
  F.openOrders = async function () {
    featureModal('fdOrdModal', 'Orders', '<div id="fdOrdBody">Loading…</div>',
      '<button class="btn btn-outline" onclick="POSF.close(\'fdOrdModal\')">Close</button><button class="btn btn-outline" onclick="POSF._loadOrders()">Refresh</button>');
    await F._loadOrders();
  };
  F._loadOrders = async function () {
    try {
      const r = await posApi('/pos/orders?store_id=' + encodeURIComponent(POS.storeId) + '&limit=25');
      const rows = r.orders || [];
      el('fdOrdBody').innerHTML = rows.length ? rows.map(o => `<div style="border:1px solid #30363d;border-radius:6px;padding:8px;margin-bottom:6px;font-size:13px;">
        #${o.id} ${esc(o.invoice_number || '')} · ${o.status} · ${money(o.grand_total)} · ${esc(o.customer_name || '')}
        ${o.status === 'PAID' ? `<div style="margin-top:6px;"><button class="btn btn-danger" style="font-size:11px;padding:3px 8px;" onclick="POSF.voidOrder(${o.id})">Void</button></div>` : ''}</div>`).join('') : 'No orders.';
    } catch (e) { el('fdOrdBody').textContent = 'Error: ' + e.message; }
  };
  F.voidOrder = async function (id) { if (!confirm('Void order #' + id + '? (manager/admin only)')) return; try { await posApi('/pos/orders/' + id + '/void', { method: 'POST' }); await F._loadOrders(); } catch (e) { alert(e.message); } };

  // ============================================================
  // 8) X/Z REPORT
  // ============================================================
  F.openXZ = async function () {
    featureModal('fdXzModal', 'Shift X/Z Report', '<div id="fdXzBody">Loading…</div>',
      '<button class="btn btn-outline" onclick="POSF.close(\'fdXzModal\')">Close</button>');
    try {
      if (!POS.sessionId) { el('fdXzBody').textContent = 'No open session.'; return; }
      const d = await posApi('/pos/reports/xz/' + POS.sessionId);
      el('fdXzBody').innerHTML = `<div style="font-size:13px;line-height:1.7;">
        <div>Type: <b>${esc(d.report_type)}</b> · Status: ${esc(d.status)}</div>
        <div>Opening cash: ${money(d.opening_cash)}</div>
        <div>Cash in: ${money(d.cash_in)} · Petty out: ${money(d.petty_cash_out || 0)}</div>
        <div>Expected: ${money(d.expected_cash)} · Closing: ${d.closing_cash == null ? '—' : money(d.closing_cash)}</div>
        <div>Difference: ${d.cash_difference == null ? '—' : money(d.cash_difference)}</div>
        <div>Orders: ${d.order_count} · Sales: ${money(d.sales_total)}</div>
        <div>Tenders: ${esc(JSON.stringify(d.tender_totals || {}))}</div>
      </div>`;
    } catch (e) { el('fdXzBody').textContent = 'Error: ' + e.message; }
  };

  // ============================================================
  // 9) BOPIS + STOCK-ELSEWHERE
  // ============================================================
  F.openBopis = async function () {
    const body = `
      <div class="form-group"><label>Reserve barcode (for BOPIS)</label><input id="fdBopisBc" style="width:100%;"></div>
      <div class="form-group"><label>Customer name</label><input id="fdBopisName" style="width:100%;"></div>
      <div class="form-group"><label>Customer phone</label><input id="fdBopisPhone" style="width:100%;"></div>
      <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;">
        <button class="btn btn-primary" onclick="POSF.reserveBopis()">Reserve</button>
        <button class="btn btn-outline" onclick="POSF._loadBopis()">Refresh</button>
      </div>
      <div class="form-group" style="margin-top:10px;"><label>Check stock elsewhere (barcode)</label><input id="fdStockBc" style="width:100%;"></div>
      <button class="btn btn-outline" onclick="POSF.stockElsewhere()">Stock Elsewhere</button>
      <div id="fdBopisOut" style="font-size:13px;color:#f59e0b;margin-top:8px;"></div>`;
    featureModal('fdBopisModal', 'BOPIS + Stock Elsewhere', body,
      '<button class="btn btn-outline" onclick="POSF.close(\'fdBopisModal\')">Close</button>');
    await F._loadBopis();
  };
  F.reserveBopis = async function () {
    try {
      const r = await posApi('/pos/bopis/reserve', { method: 'POST', body: JSON.stringify({
        barcode: el('fdBopisBc').value.trim(), store_id: POS.storeId,
        customer_name: el('fdBopisName').value || null, customer_phone: el('fdBopisPhone').value || null,
      })});
      el('fdBopisOut').textContent = 'Reserved #' + r.reservation_id; await F._loadBopis();
    } catch (e) { el('fdBopisOut').textContent = 'Error: ' + e.message; }
  };
  F._loadBopis = async function () {
    try {
      const rows = await posApi('/pos/bopis');
      const b = el('fdBopisOut');
      if (!rows.length) { b.textContent = 'No BOPIS reservations.'; return; }
      b.innerHTML = rows.slice(0, 20).map(r => `<div style="border-top:1px solid #30363d;padding:4px 0;">
        #${r.id} ${esc(r.barcode)} ${r.status}
        ${r.status === 'RESERVED' ? `<button class="btn btn-success" style="font-size:10px;padding:2px 6px;" onclick="POSF.fulfillBopis(${r.id})">Fulfill</button>
          <button class="btn btn-danger" style="font-size:10px;padding:2px 6px;" onclick="POSF.cancelBopis(${r.id})">Cancel</button>` : ''}</div>`).join('');
    } catch (e) { el('fdBopisOut').textContent = 'Error: ' + e.message; }
  };
  F.fulfillBopis = async function (id) { try { await posApi('/pos/bopis/' + id + '/fulfill', { method: 'POST' }); await F._loadBopis(); } catch (e) { alert(e.message); } };
  F.cancelBopis = async function (id) { try { await posApi('/pos/bopis/' + id + '/cancel', { method: 'POST' }); await F._loadBopis(); } catch (e) { alert(e.message); } };
  F.stockElsewhere = async function () {
    try {
      const d = await posApi('/pos/stock-elsewhere/' + encodeURIComponent(el('fdStockBc').value.trim()));
      el('fdBopisOut').innerHTML = 'SKU ' + esc(d.fg_code) + ' — ' + d.available_at.map(a => `${esc(a.store_name)}: ${a.count}`).join(' · ');
    } catch (e) { el('fdBopisOut').textContent = 'Error: ' + e.message; }
  };

  // ---------- boot: inject toolbar once POS is ready ----------
  function boot() {
    if (!window.POS) { return setTimeout(boot, 200); }
    injectToolbar();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  window.POSF = F;
})();

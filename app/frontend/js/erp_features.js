// ==============================================================
// ONNerp ERP — additive feature UI screens (Phases 3–7)
// Rendered into module-content placeholders. Loaded after app.js.
// Uses app.js globals: API_TOKEN (or localStorage), fetch helpers.
// ==============================================================
(function () {
  const FE = {};

  function tok() { return localStorage.getItem('access_token') || ''; }
  function hdr(extra) { return Object.assign({ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok() }, extra || {}); }
  async function api(path, opts) {
    const r = await fetch('/api' + path, Object.assign({ headers: hdr() }, opts || {}));
    const t = await r.text(); let d = null; try { d = t ? JSON.parse(t) : null; } catch (e) {}
    if (!r.ok) throw new Error((d && (d.detail || d.message)) || ('HTTP ' + r.status));
    return d;
  }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
  function money(n) { return '₹' + Number(n || 0).toFixed(2); }
  function $(id) { return document.getElementById(id); }
  function body(module, html) { const el = $('module-' + module); if (!el) return null; const b = el.querySelector('[data-feature-body]') || el; b.innerHTML = html; return b; }

  // ============ PURCHASE (FG) ============
  FE.initPurchaseVendorPO = async function () {
    const el = $('module-PURCHASE_VENDOR_PO'); if (!el) return;
    body('PURCHASE_VENDOR_PO', `<div data-feature-body>Loading…</div>`);
    try {
      const [vendors, pos] = await Promise.all([api('/purchase/vendors'), api('/purchase/pos')]);
      let vOpts = (vendors || []).map(v => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join('');
      const rows = (pos || []).map(p => `<tr><td>${p.id}</td><td>${esc(p.po_number)}</td><td>${esc(p.vendor_name || p.vendor_id)}</td><td>${p.total_qty}</td><td>${p.received_qty}</td><td>${esc(p.status)}</td></tr>`).join('');
      body('PURCHASE_VENDOR_PO', `<div data-feature-body>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px;align-items:end;">
          <div class="form-group"><label>Vendor</label><select id="fePOVendor">${vOpts || '<option value="">(no FG_SUPPLIER)</option>'}</select></div>
          <div class="form-group"><label>Qty</label><input id="fePOQty" type="number" value="1" style="width:90px;"></div>
          <button class="btn btn-primary" onclick="ERPFeature.createPO()">Create PO</button>
          <button class="btn btn-outline" onclick="ERPFeature.initPurchaseVendorPO()">Refresh</button>
        </div>
        <div id="fePOOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>PO No</th><th>Vendor</th><th>Total Qty</th><th>Received</th><th>Status</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="6" style="text-align:center;color:#8b949e;">No POs.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('PURCHASE_VENDOR_PO', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.createPO = async function () {
    try {
      const vendor_id = $('fePOVendor').value; const qty = parseInt($('fePOQty').value) || 1;
      if (!vendor_id) { $('fePOOut').textContent = 'Pick a vendor'; return; }
      // create with a default FG line: fetch master_fg via /master-fg? Use id 1 fallback if unknown
      let fgId = '1';
      try { const fgs = await api('/master-fg'); if (fgs && fgs[0]) fgId = String(fgs[0].id); } catch (e) {}
      const r = await api('/purchase/po', { method: 'POST', body: JSON.stringify({ vendor_id, lines: [{ master_fg_id: fgId, qty, rate: 0 }] }) });
      $('fePOOut').textContent = 'PO ' + r.po_number + ' created'; await FE.initPurchaseVendorPO();
    } catch (e) { $('fePOOut').textContent = 'Error: ' + e.message; }
  };

  FE.initPurchaseGRN = async function () {
    body('PURCHASE_GRN', `<div data-feature-body>Loading…</div>`);
    try {
      const pos = await api('/purchase/pos');
      const opts = (pos || []).filter(p => p.status !== 'RECEIVED').map(p => `<option value="${p.id}">PO ${esc(p.po_number)} (${esc(p.status)})</option>`).join('');
      body('PURCHASE_GRN', `<div data-feature-body>
        <div class="form-group"><label>PO</label><select id="feGrnPO">${opts || '<option value="">(no open PO)</option>'}</select></div>
        <div class="form-group"><label>Line ID (PO line)</label><input id="feGrnLine" type="number" placeholder="line id"></div>
        <div class="form-group"><label>Received qty</label><input id="feGrnQty" type="number" value="1"></div>
        <div class="form-group"><label>Bin/Rack (optional)</label><input id="feGrnBin" placeholder="R3-B02"></div>
        <div class="form-group"><label>Freight ₹</label><input id="feGrnFreight" type="number" step="0.01" value="0"></div>
        <div class="form-group"><label>Allocation</label><select id="feGrnAlloc"><option>QTY</option><option>VALUE</option></select></div>
        <button class="btn btn-primary" onclick="ERPFeature.createGRN()">Receive GRN</button>
        <button class="btn btn-outline" onclick="ERPFeature.initPurchaseGRN()">Refresh</button>
        <div id="feGrnOut" style="color:#f59e0b;font-size:13px;margin-top:8px;"></div></div>`);
    } catch (e) { body('PURCHASE_GRN', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.createGRN = async function () {
    try {
      const po_id = parseInt($('feGrnPO').value); const line_id = parseInt($('feGrnLine').value);
      const received_qty = parseInt($('feGrnQty').value) || 0;
      if (!po_id || !line_id) { $('feGrnOut').textContent = 'PO + line id required'; return; }
      const r = await api('/purchase/grn', { method: 'POST', body: JSON.stringify({
        po_id, lines: [{ line_id, received_qty, binLocation: $('feGrnBin').value || null }],
        freight: parseFloat($('feGrnFreight').value) || 0, allocation_method: $('feGrnAlloc').value,
      }) });
      $('feGrnOut').textContent = 'GRN ok · minted ' + (r.minted || r.units_minted || 0) + ' units'; await FE.initPurchaseGRN();
    } catch (e) { $('feGrnOut').textContent = 'Error: ' + e.message; }
  };

  // ============ PROCUREMENT: INDENTS / RATE CONTRACTS / RETURNS / AP ============
  FE.initProcurement = async function (module) {
    const map = {
      PROCUREMENT_INDENTS: { title: 'Purchase Indents', path: '/procurement/indents' },
      PROCUREMENT_RATES: { title: 'Vendor Rate Contracts', path: '/procurement/rate-contracts' },
      PROCUREMENT_RETURNS: { title: 'Purchase Returns', path: '/procurement/purchase-returns' },
      PROCUREMENT_AP: { title: 'Accounts Payable', path: '/procurement/ap' },
    };
    const cfg = map[module]; if (!cfg) return;
    body(module, `<div data-feature-body>Loading…</div>`);
    try {
      const rows = await api(cfg.path);
      const list = Array.isArray(rows) ? rows : (rows.items || rows.rows || []);
      let html = `<div data-feature-body><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;"><b>${esc(cfg.title)}</b><button class="btn btn-outline" onclick="ERPFeature.initProcurement('${module}')">Refresh</button></div>`;
      if (!list.length) html += '<div style="color:#8b949e;">None yet.</div>';
      else {
        const cols = Object.keys(list[0]).slice(0, 8);
        html += '<table class="data-table"><thead><tr>' + cols.map(c => `<th>${esc(c)}</th>`).join('') + '</tr></thead><tbody>' +
          list.map(r => '<tr>' + cols.map(c => `<td>${esc(typeof r[c] === 'object' ? JSON.stringify(r[c]) : r[c])}</td>`).join('') + '</tr>').join('') + '</tbody></table>';
      }
      html += '</div>'; body(module, html);
    } catch (e) { body(module, `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };

  // ============ PRICE LISTS ============
  FE.initPriceLists = async function () {
    body('PRICE_LISTS', `<div data-feature-body>Loading…</div>`);
    try {
      const lists = await api('/pricing/price-lists');
      const rows = (lists || []).map(l => `<tr><td>${l.id}</td><td>${esc(l.name)}</td><td>${esc(l.price_type)}</td><td>${l.is_active}</td></tr>`).join('');
      body('PRICE_LISTS', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Name</label><input id="fePlName" placeholder="Wholesale"></div>
          <div class="form-group"><label>Type</label><select id="fePlType"><option>RSP</option><option>WSP</option><option>MRP</option><option>STANDARD</option></select></div>
          <button class="btn btn-primary" onclick="ERPFeature.createPriceList()">Create List</button>
          <button class="btn btn-outline" onclick="ERPFeature.initPriceLists()">Refresh</button>
        </div>
        <div id="fePlOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Name</th><th>Type</th><th>Active</th></tr></thead><tbody>${rows || '<tr><td colspan="4" style="text-align:center;color:#8b949e;">No price lists.</td></tr>'}</tbody></table>
        <hr style="margin:14px 0;border-color:#30363d;">
        <b>Set Price (design+colour)</b>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-top:8px;">
          <div class="form-group"><label>MasterFG ID</label><input id="feSpFg" type="number" placeholder="1"></div>
          <div class="form-group"><label>Type</label><select id="feSpType"><option>RSP</option><option>WSP</option></select></div>
          <div class="form-group"><label>Rate ₹</label><input id="feSpRate" type="number" step="0.01"></div>
          <div class="form-group"><label>Store (override, optional)</label><input id="feSpStore" placeholder="ST-RETAIL-01"></div>
          <button class="btn btn-primary" onclick="ERPFeature.setPrice()">Set Price</button>
        </div>
        <div id="feSpOut" style="color:#f59e0b;font-size:13px;margin-top:6px;"></div></div>`);
    } catch (e) { body('PRICE_LISTS', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.createPriceList = async function () {
    try {
      const r = await api('/pricing/price-lists', { method: 'POST', body: JSON.stringify({ name: $('fePlName').value || 'List', price_type: $('fePlType').value }) });
      $('fePlOut').textContent = 'Created ' + (r.name || r.id); await FE.initPriceLists();
    } catch (e) { $('fePlOut').textContent = 'Error: ' + e.message; }
  };
  FE.setPrice = async function () {
    try {
      const r = await api('/pricing/set-rate', { method: 'POST', body: JSON.stringify({
        master_fg_id: parseInt($('feSpFg').value), price_type: $('feSpType').value,
        rate: parseFloat($('feSpRate').value), store_id: $('feSpStore').value || null,
      }) });
      $('feSpOut').textContent = 'Set ₹' + r.rate + ' (' + (r.price_type || 'override') + ')';
    } catch (e) { $('feSpOut').textContent = 'Error: ' + e.message; }
  };

  // ============ DOCUMENT NUMBERING ============
  FE.initDocNumbering = async function () {
    body('DOC_NUMBERING', `<div data-feature-body>Loading…</div>`);
    try {
      const rows = await api('/document-numbering');
      const tbl = (rows || []).map(r => `<tr><td>${r.id}</td><td>${esc(r.doc_type)}</td><td>${esc(r.basis)}</td><td>${esc(r.site_id || '')}</td><td>${esc(r.prefix)}</td><td>${esc(r.suffix || '')}</td><td>${r.auto_length}</td><td>${r.next_seq}</td></tr>`).join('');
      body('DOC_NUMBERING', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Doc Type</label><select id="feDnType"><option>INVOICE</option><option>CHALLAN</option><option>GRN</option><option>PO</option><option>CN</option></select></div>
          <div class="form-group"><label>Basis</label><select id="feDnBasis"><option>ORG</option><option>SITE</option><option>ORG_GROUP</option></select></div>
          <div class="form-group"><label>Site (optional)</label><input id="feDnSite" placeholder="ST-RETAIL-01"></div>
          <div class="form-group"><label>Prefix</label><input id="feDnPrefix" placeholder="INV/"></div>
          <button class="btn btn-primary" onclick="ERPFeature.createDocNum()">Create Scheme</button>
          <button class="btn btn-outline" onclick="ERPFeature.initDocNumbering()">Refresh</button>
        </div>
        <div id="feDnOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Doc Type</th><th>Basis</th><th>Site</th><th>Prefix</th><th>Suffix</th><th>Len</th><th>Next</th></tr></thead><tbody>${tbl || '<tr><td colspan="8" style="text-align:center;color:#8b949e;">No schemes.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('DOC_NUMBERING', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.createDocNum = async function () {
    try {
      const r = await api('/document-numbering', { method: 'POST', body: JSON.stringify({
        doc_type: $('feDnType').value, basis: $('feDnBasis').value,
        site_id: $('feDnSite').value || null, prefix: $('feDnPrefix').value || '',
        suffix: null, auto_length: 4, next_seq: 1, is_active: true,
      }) });
      $('feDnOut').textContent = 'Created scheme #' + r.id; await FE.initDocNumbering();
    } catch (e) { $('feDnOut').textContent = 'Error: ' + e.message; }
  };

  // ============ FG DISPATCH SIZE-MATRIX (FD7.8) ============
  FE.openMatrixDispatch = async function (buyerOrderId) {
    // ensure a modal host exists
    let m = $('fdMatrixModal');
    if (!m) {
      m = document.createElement('div'); m.className = 'modal'; m.id = 'fdMatrixModal';
      m.style.cssText = 'display:none;position:fixed;inset:0;background:rgba(0,0,0,0.75);z-index:9200;align-items:center;justify-content:center;';
      m.innerHTML = '<div class="modal-box" style="background:#161b22;border:1px solid #30363d;border-radius:10px;padding:18px;max-width:760px;width:96%;max-height:88vh;overflow:auto;color:#e6edf3;">' +
        '<button class="modal-close" onclick="POSF?POSF.close(\'fdMatrixModal\'):document.getElementById(\'fdMatrixModal\').style.display=\'none\'" style="float:right;background:none;border:none;color:#8b949e;font-size:22px;cursor:pointer;">&times;</button>' +
        '<h2 style="margin:0 0 10px;font-size:17px;">Dispatch (Size Matrix) — ' + esc(buyerOrderId) + '</h2>' +
        '<div id="fdMatrixBody">Loading…</div>' +
        '<div style="margin-top:10px;display:flex;gap:8px;justify-content:flex-end;"><button class="btn btn-outline" onclick="document.getElementById(\'fdMatrixModal\').style.display=\'none\'">Close</button><button class="btn btn-primary" onclick="ERPFeature.createMatrixChallan(\'' + esc(buyerOrderId) + '\')">Create Challan</button></div>' +
        '</div>';
      document.body.appendChild(m);
    }
    m.style.display = 'flex';
    try {
      const d = await api('/fg-dispatch/matrix/' + encodeURIComponent(buyerOrderId));
      const sizes = d.sizes || [];
      let html = '';
      if (!d.rows || !d.rows.length) html = '<div style="color:#8b949e;">No dispatchable rows.</div>';
      else {
        html += '<table class="data-table"><thead><tr><th>Design</th><th>Color</th>' + sizes.map(s => `<th>${esc(s)}</th>`).join('') + '</tr></thead><tbody>';
        d.rows.forEach((r, ri) => {
          html += `<tr data-ri="${ri}" data-design="${esc(r.design)}" data-color="${esc(r.color)}"><td>${esc(r.design)}</td><td>${esc(r.color)}</td>`;
          sizes.forEach(s => {
            const cell = r.sizes[s] || { order_qty: 0, remaining: 0, available_units: 0 };
            const max = Math.min(cell.remaining || 0, cell.available_units || 0);
            html += `<td><input type="number" class="mx-qty" data-size="${esc(s)}" min="0" max="${max}" value="0" style="width:60px;" title="rem ${cell.remaining} avail ${cell.available_units}"></td>`;
          });
          html += '</tr>';
        });
        html += '</tbody></table>';
      }
      const b = $('fdMatrixBody');
      if (b) b.innerHTML = html;
    } catch (e) { const b = $('fdMatrixBody'); if (b) b.innerHTML = 'Error: ' + esc(e.message); }
  };
  FE.createMatrixChallan = async function (buyerOrderId) {
    try {
      const rows = [];
      document.querySelectorAll('#fdMatrixBody tr[data-ri]').forEach(tr => {
        const design = tr.dataset.design, color = tr.dataset.color; const sizes = {};
        tr.querySelectorAll('.mx-qty').forEach(inp => { const q = parseInt(inp.value) || 0; if (q > 0) sizes[inp.dataset.size] = q; });
        if (Object.keys(sizes).length) rows.push({ design, color, sizes });
      });
      if (!rows.length) { alert('Enter dispatch qty'); return; }
      const r = await api('/fg-dispatch/challan', { method: 'POST', body: JSON.stringify({ buyer_order_id: buyerOrderId, rows }) });
      alert('Challan ' + r.challan_no + ' · grand ' + money(r.grand_total) + ' · units ' + r.units_dispatched);
      // offer to invoice
      if (confirm('Generate Sales Invoice for ' + r.challan_no + ' now?')) {
        const inv = await api('/fg-dispatch/challan/' + r.challan_id + '/invoice', { method: 'POST' });
        alert('Invoice ' + inv.invoice_no + ' · ERPNext ' + (inv.erpnext_invoice || '—'));
      }
      const m = $('fdMatrixModal'); if (m) m.style.display = 'none';
    } catch (e) { alert('Error: ' + e.message); }
  };

  // ============ SET PRICE (from FG Inventory row) ============
  FE.openSetPrice = async function (masterFgId) {
    const type = prompt('Price type (RSP/WSP)', 'RSP'); if (!type) return;
    const rate = parseFloat(prompt('Rate ₹') || '0'); if (!rate) return;
    try {
      const r = await api('/pricing/set-rate', { method: 'POST', body: JSON.stringify({ master_fg_id: parseInt(masterFgId), price_type: type, rate }) });
      alert('Price set: ' + type + ' = ' + money(r.rate));
    } catch (e) { alert('Error: ' + e.message); }
  };

  // ---------- dispatcher ----------
  FE.init = function (module) {
    if (module === 'PURCHASE_VENDOR_PO') return FE.initPurchaseVendorPO();
    if (module === 'PURCHASE_GRN') return FE.initPurchaseGRN();
    if (['PROCUREMENT_INDENTS', 'PROCUREMENT_RATES', 'PROCUREMENT_RETURNS', 'PROCUREMENT_AP'].includes(module)) return FE.initProcurement(module);
    if (module === 'PRICE_LISTS') return FE.initPriceLists();
    if (module === 'DOC_NUMBERING') return FE.initDocNumbering();
    // other module handlers added in later steps
    return null;
  };

  window.ERPFeature = FE;
})();

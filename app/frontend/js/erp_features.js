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

  // ============ WMS: BINS ============
  FE.initWmsBins = async function () {
    body('WMS_BINS', `<div data-feature-body>Loading…</div>`);
    try {
      const bins = await api('/bins');
      const rows = (bins || []).map(b => `<tr><td>${b.id}</td><td>${esc(b.store_id)}</td><td>${esc(b.label)}</td><td>${esc(b.zone || '')}</td><td>${b.unit_count ?? 0}</td></tr>`).join('');
      body('WMS_BINS', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Store</label><input id="feBinStore" placeholder="ST-RETAIL-01"></div>
          <div class="form-group"><label>Rack</label><input id="feBinRack" placeholder="R3"></div>
          <div class="form-group"><label>Bin</label><input id="feBinBin" placeholder="B02"></div>
          <div class="form-group"><label>Zone</label><input id="feBinZone" placeholder="AISLE-A"></div>
          <button class="btn btn-primary" onclick="ERPFeature.createBin()">Create Bin</button>
          <button class="btn btn-outline" onclick="ERPFeature.initWmsBins()">Refresh</button>
        </div>
        <div id="feBinOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Store</th><th>Label</th><th>Zone</th><th>Units</th></tr></thead><tbody>${rows || '<tr><td colspan="5" style="text-align:center;color:#8b949e;">No bins.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('WMS_BINS', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.createBin = async function () {
    try {
      const r = await api('/bins', { method: 'POST', body: JSON.stringify({ store_id: $('feBinStore').value, rack_code: $('feBinRack').value, bin_code: $('feBinBin').value || null, zone: $('feBinZone').value || null }) });
      $('feBinOut').textContent = 'Bin ' + r.bin.label + ' created'; await FE.initWmsBins();
    } catch (e) { $('feBinOut').textContent = 'Error: ' + e.message; }
  };

  // ============ WMS: PICK LIST ============
  FE.initWmsPick = async function () {
    body('WMS_PICK', `<div data-feature-body>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
        <div class="form-group"><label>Store</label><input id="fePickStore" placeholder="ST-RETAIL-01"></div>
        <div class="form-group"><label>Ref type</label><select id="fePickType"><option>ORDER</option><option>B2B_DISPATCH</option><option>TRANSFER</option></select></div>
        <div class="form-group"><label>Ref id</label><input id="fePickRef" placeholder="ORDER-42"></div>
        <button class="btn btn-primary" onclick="ERPFeature.buildPickList()">Build Pick List</button>
      </div>
      <div id="fePickOut" style="font-size:13px;"></div></div>`);
  };
  FE.buildPickList = async function () {
    try {
      const r = await api('/wms/pick-list', { method: 'POST', body: JSON.stringify({ store_id: $('fePickStore').value, reference_type: $('fePickType').value, reference_id: $('fePickRef').value || null }) });
      let html = 'Total: ' + r.total + '<br>';
      (r.bins || []).forEach(b => { html += '<b>' + esc(b.bin_label) + '</b> (' + b.count + '): ' + b.units.map(u => esc(u.barcode)).join(', ') + '<br>'; });
      $('fePickOut').innerHTML = html || 'No reserved units.';
    } catch (e) { $('fePickOut').textContent = 'Error: ' + e.message; }
  };

  // ============ WMS: CYCLE COUNT ============
  FE.initWmsCycle = async function () {
    body('WMS_CYCLE', `<div data-feature-body>Loading…</div>`);
    try {
      const rows = await api('/wms/cycle-counts');
      const tbl = (rows || []).map(c => `<tr><td>${c.id}</td><td>${esc(c.store_id)}</td><td>${esc(c.bin_label || '(store)')}</td><td>${c.status}</td><td>${c.expected_total}</td><td>${c.counted_total}</td><td>${c.variance_total}</td></tr>`).join('');
      body('WMS_CYCLE', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Store</label><input id="feCcStore" placeholder="ST-RETAIL-01"></div>
          <div class="form-group"><label>Bin (optional)</label><input id="feCcBin" placeholder="R3-B02"></div>
          <button class="btn btn-primary" onclick="ERPFeature.startCycleCount()">Start Count</button>
          <button class="btn btn-outline" onclick="ERPFeature.initWmsCycle()">Refresh</button>
        </div>
        <div id="feCcOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Store</th><th>Bin</th><th>Status</th><th>Expected</th><th>Counted</th><th>Variance</th></tr></thead><tbody>${tbl || '<tr><td colspan="7" style="text-align:center;color:#8b949e;">No cycle counts.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('WMS_CYCLE', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.startCycleCount = async function () {
    try {
      const r = await api('/wms/cycle-counts', { method: 'POST', body: JSON.stringify({ store_id: $('feCcStore').value, bin_label: $('feCcBin').value || null }) });
      $('feCcOut').textContent = 'Cycle count #' + r.cycle_count_id + ' started (expected ' + r.expected_total + ')'; await FE.initWmsCycle();
    } catch (e) { $('feCcOut').textContent = 'Error: ' + e.message; }
  };

  // ============ WMS: RECONCILE ============
  FE.initWmsReconcile = async function () {
    body('WMS_RECONCILE', `<div data-feature-body>Loading…</div>`);
    try {
      const inv = await api('/wms/unified-inventory');
      const stale = await api('/wms/stale-transfers?hours=1');
      let invRows = (inv.rows || []).map(r => `<tr><td>${esc(r.sku)}</td><td>${esc(r.store_id || 'GODOWN')}</td><td>${r.IN_STOCK}</td><td>${r.RESERVED}</td><td>${r.SOLD}</td><td>${r.total}</td></tr>`).join('');
      let stRows = (stale.stale || []).map(s => `<tr><td>${s.transfer_id}</td><td>${esc(s.barcode)}</td><td>${esc(s.from_store_id)}→${esc(s.to_store_id)}</td><td>${esc(s.unit_status || '')}</td></tr>`).join('');
      body('WMS_RECONCILE', `<div data-feature-body>
        <div style="margin-bottom:8px;"><button class="btn btn-primary" onclick="ERPFeature.runReconcile()">Run Reconcile (fix stuck IN_TRANSIT)</button> <button class="btn btn-outline" onclick="ERPFeature.initWmsReconcile()">Refresh</button></div>
        <div id="feRecOut" style="color:#f59e0b;font-size:13px;margin-bottom:10px;"></div>
        <b>Unified Inventory</b>
        <table class="data-table"><thead><tr><th>SKU</th><th>Store</th><th>IN_STOCK</th><th>RESERVED</th><th>SOLD</th><th>Total</th></tr></thead><tbody>${invRows || '<tr><td colspan="6" style="text-align:center;color:#8b949e;">—</td></tr>'}</tbody></table>
        <b style="display:block;margin-top:12px;">Stale Transfers (&gt;1h)</b>
        <table class="data-table"><thead><tr><th>Transfer</th><th>Barcode</th><th>From→To</th><th>Unit Status</th></tr></thead><tbody>${stRows || '<tr><td colspan="4" style="text-align:center;color:#8b949e;">None</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('WMS_RECONCILE', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.runReconcile = async function () {
    try {
      const r = await api('/wms/reconcile', { method: 'POST', body: JSON.stringify({ fix: true }) });
      $('feRecOut').textContent = 'Fixed ' + r.fixed_count + ' of ' + r.stale_count + ' stale transfers'; await FE.initWmsReconcile();
    } catch (e) { $('feRecOut').textContent = 'Error: ' + e.message; }
  };

  // ============ FG DISPATCH CHALLANS (list/detail/invoice/cancel) ============
  FE.initDispatchChallans = async function () {
    body('FG_DISPATCH_CHALLANS', `<div data-feature-body>Loading…</div>`);
    try {
      const rows = await api('/fg-dispatch/challans');
      const tbl = (rows || []).map(c => `<tr>
        <td>${c.id}</td><td>${esc(c.challan_no)}</td><td>${esc(c.invoice_no || '—')}</td>
        <td>${esc(c.buyer_name || '')}</td><td>${money(c.grand_total)}</td><td>${esc(c.status)}</td>
        <td>${c.status === 'OPEN' ? `<button class="btn btn-success btn-xs" onclick="ERPFeature.invoiceChallan(${c.id})">Invoice</button> <button class="btn btn-danger btn-xs" onclick="ERPFeature.cancelChallan(${c.id})">Cancel</button>` : ''}</td>
      </tr>`).join('');
      body('FG_DISPATCH_CHALLANS', `<div data-feature-body>
        <div style="margin-bottom:8px;"><button class="btn btn-outline" onclick="ERPFeature.initDispatchChallans()">Refresh</button></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Challan</th><th>Invoice</th><th>Buyer</th><th>Grand</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>${tbl || '<tr><td colspan="7" style="text-align:center;color:#8b949e;">No challans.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('FG_DISPATCH_CHALLANS', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.invoiceChallan = async function (id) {
    try { const r = await api('/fg-dispatch/challan/' + id + '/invoice', { method: 'POST' }); alert('Invoice ' + r.invoice_no + ' · ERPNext ' + (r.erpnext_invoice || '—')); await FE.initDispatchChallans(); }
    catch (e) { alert('Error: ' + e.message); }
  };
  FE.cancelChallan = async function (id) {
    if (!confirm('Cancel challan #' + id + '? Units released back to stock.')) return;
    try { await api('/fg-dispatch/challan/' + id + '/cancel', { method: 'POST' }); await FE.initDispatchChallans(); }
    catch (e) { alert('Error: ' + e.message); }
  };

  // ============ E-INVOICE CONFIG ============
  FE.initEinvoice = async function () {
    body('EINVOICE_CONFIG', `<div data-feature-body>Loading…</div>`);
    try {
      const c = await api('/einvoice/config');
      body('EINVOICE_CONFIG', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Enabled</label><select id="feEiEnabled"><option value="true">true</option><option value="false">false</option></select></div>
          <div class="form-group"><label>GSP</label><input id="feEiGsp" value="${esc(c.einvoice_gsp || 'NIC')}"></div>
          <div class="form-group"><label>e-Way enabled</label><select id="feEwEnabled"><option value="true">true</option><option value="false">false</option></select></div>
          <div class="form-group"><label>e-Way threshold ₹</label><input id="feEwThr" value="${c.eway_threshold || 50000}"></div>
          <button class="btn btn-primary" onclick="ERPFeature.saveEinvoiceConfig()">Save</button>
        </div>
        <div id="feEiOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <div style="font-size:13px;color:#8b949e;">Current: enabled=${c.enabled}, eway=${c.eway_enabled}, gsp=${esc(c.einvoice_gsp || '—')}</div>
        <hr style="margin:12px 0;border-color:#30363d;">
        <b>e-Way Bills</b>
        <div id="feEwbList" style="margin-top:6px;font-size:13px;">Loading…</div>
        <div style="margin-top:6px;display:flex;gap:6px;align-items:end;">
          <div class="form-group"><label>Order id</label><input id="feEwbOrder" type="number" placeholder="20"></div>
          <button class="btn btn-outline" onclick="ERPFeature.createEwayBill()">Generate e-Way (stub)</button>
        </div></div>`);
      await FE._loadEwayBills();
    } catch (e) { body('EINVOICE_CONFIG', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.saveEinvoiceConfig = async function () {
    try {
      const r = await api('/einvoice/config', { method: 'POST', body: JSON.stringify({
        einvoice_enabled: $('feEiEnabled').value, einvoice_gsp: $('feEiGsp').value,
        eway_enabled: $('feEwEnabled').value, eway_threshold: $('feEwThr').value,
      }) });
      $('feEiOut').textContent = 'Saved. enabled=' + r.config.enabled + ' eway=' + r.config.eway_enabled;
    } catch (e) { $('feEiOut').textContent = 'Error: ' + e.message; }
  };
  FE._loadEwayBills = async function () {
    try {
      const rows = await api('/eway-bills');
      $('feEwbList').innerHTML = (rows || []).length ? rows.map(r => `<div>#${r.id} ${esc(r.eway_number)} order=${r.pos_order_id || '—'} ${esc(r.status)}</div>`).join('') : 'None.';
    } catch (e) { $('feEwbList').textContent = 'Error: ' + e.message; }
  };
  FE.createEwayBill = async function () {
    try { const r = await api('/eway-bills', { method: 'POST', body: JSON.stringify({ pos_order_id: parseInt($('feEwbOrder').value) || null }) }); alert('e-Way ' + r.eway_bill.eway_number); await FE._loadEwayBills(); }
    catch (e) { alert('Error: ' + e.message); }
  };

  // ============ MARKETPLACE INTAKE ============
  FE.initMarketplace = async function () {
    body('MARKETPLACE_INTAKE', `<div data-feature-body>Loading…</div>`);
    try {
      const rows = await api('/marketplace/orders');
      const tbl = (rows || []).map(o => `<tr>
        <td>${o.id}</td><td>${esc(o.channel)}</td><td>${esc(o.external_order_id)}</td><td>${esc(o.buyer_name || '')}</td>
        <td>${money(o.total_amount)}</td><td>${esc(o.status)}</td>
        <td>${o.status === 'NEW' ? `<button class="btn btn-success btn-xs" onclick="ERPFeature.convertMP(${o.id})">To Ship Request</button>` : ''}
        ${o.status === 'NEW' || o.status === 'PROCESSING' ? `<button class="btn btn-danger btn-xs" onclick="ERPFeature.cancelMP(${o.id})">Cancel</button>` : ''}</td>
      </tr>`).join('');
      body('MARKETPLACE_INTAKE', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Channel</label><select id="feMpCh"><option>AMAZON</option><option>FLIPKART</option><option>MYNTRA</option><option>SHOPIFY</option><option>OTHER</option></select></div>
          <div class="form-group"><label>External Order ID</label><input id="feMpExt" placeholder="AMZ-1001"></div>
          <div class="form-group"><label>Buyer</label><input id="feMpBuyer" placeholder="Buyer"></div>
          <button class="btn btn-primary" onclick="ERPFeature.intakeMP()">Intake Order</button>
          <button class="btn btn-outline" onclick="ERPFeature.initMarketplace()">Refresh</button>
        </div>
        <div id="feMpOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Channel</th><th>Ext Order</th><th>Buyer</th><th>Total</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>${tbl || '<tr><td colspan="7" style="text-align:center;color:#8b949e;">No marketplace orders.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('MARKETPLACE_INTAKE', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.intakeMP = async function () {
    try {
      const r = await api('/marketplace/orders', { method: 'POST', body: JSON.stringify({
        channel: $('feMpCh').value, external_order_id: $('feMpExt').value, buyer_name: $('feMpBuyer').value || null,
        total_amount: 0, lines: [],
      }) });
      $('feMpOut').textContent = 'Intake created=' + r.created + ' id=' + r.order.id; await FE.initMarketplace();
    } catch (e) { $('feMpOut').textContent = 'Error: ' + e.message; }
  };
  FE.convertMP = async function (id) {
    try { const r = await api('/marketplace/orders/' + id + '/convert-to-ship-request', { method: 'POST', body: JSON.stringify({}) }); alert('Ship request #' + r.ship_request_id + ' at ' + r.store_id); await FE.initMarketplace(); }
    catch (e) { alert('Error: ' + e.message); }
  };
  FE.cancelMP = async function (id) { try { await api('/marketplace/orders/' + id + '/cancel', { method: 'POST' }); await FE.initMarketplace(); } catch (e) { alert('Error: ' + e.message); } };

  // ============ SHIP-FROM-STORE ============
  FE.initShipRequests = async function () {
    body('SHIP_FROM_STORE', `<div data-feature-body>Loading…</div>`);
    try {
      const rows = await api('/wms/ship-requests');
      const tbl = (rows || []).map(s => `<tr><td>${s.id}</td><td>${esc(s.store_id)}</td><td>${esc(s.channel)}</td><td>${esc(s.external_order_ref || '')}</td><td>${esc(s.barcode || '—')}</td><td>${esc(s.status)}</td>
        <td>${s.status === 'RESERVED' ? `<button class="btn btn-success btn-xs" onclick="ERPFeature.shipReq(${s.id})">Ship</button>` : ''}
        ${s.status === 'OPEN' || s.status === 'RESERVED' ? `<button class="btn btn-danger btn-xs" onclick="ERPFeature.cancelShipReq(${s.id})">Cancel</button>` : ''}</td></tr>`).join('');
      body('SHIP_FROM_STORE', `<div data-feature-body>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:10px;">
          <div class="form-group"><label>Store</label><input id="feSrStore" placeholder="ST-RETAIL-01"></div>
          <div class="form-group"><label>Ref</label><input id="feSrRef" placeholder="AMZ-1001"></div>
          <div class="form-group"><label>Barcode (assign, optional)</label><input id="feSrBc" placeholder="ONN-ONN-000013"></div>
          <button class="btn btn-primary" onclick="ERPFeature.createShipReq()">Create Ship Request</button>
          <button class="btn btn-outline" onclick="ERPFeature.initShipRequests()">Refresh</button>
        </div>
        <div id="feSrOut" style="color:#f59e0b;font-size:13px;margin-bottom:8px;"></div>
        <table class="data-table"><thead><tr><th>ID</th><th>Store</th><th>Channel</th><th>Ref</th><th>Barcode</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>${tbl || '<tr><td colspan="7" style="text-align:center;color:#8b949e;">No ship requests.</td></tr>'}</tbody></table></div>`);
    } catch (e) { body('SHIP_FROM_STORE', `<div data-feature-body>Error: ${esc(e.message)}</div>`); }
  };
  FE.createShipReq = async function () {
    try {
      const r = await api('/wms/ship-requests', { method: 'POST', body: JSON.stringify({ store_id: $('feSrStore').value, external_order_ref: $('feSrRef').value || null, channel: 'ONLINE' }) });
      const id = r.ship_request.id;
      const bc = $('feSrBc').value.trim();
      if (bc) { try { await api('/wms/ship-requests/' + id + '/assign', { method: 'POST', body: JSON.stringify({ barcode: bc }) }); } catch (e2) { $('feSrOut').textContent = 'Assigned fail: ' + e2.message; } }
      $('feSrOut').textContent = 'Ship request #' + id + ' created'; await FE.initShipRequests();
    } catch (e) { $('feSrOut').textContent = 'Error: ' + e.message; }
  };
  FE.shipReq = async function (id) {
    try { const r = await api('/wms/ship-requests/' + id + '/ship', { method: 'POST', body: JSON.stringify({ carrier: 'Manual', tracking_no: '' }) }); alert('Shipped · invoice ' + (r.invoice_number || '—')); await FE.initShipRequests(); }
    catch (e) { alert('Error: ' + e.message); }
  };
  FE.cancelShipReq = async function (id) { try { await api('/wms/ship-requests/' + id + '/cancel', { method: 'POST' }); await FE.initShipRequests(); } catch (e) { alert('Error: ' + e.message); } };

  // ---------- dispatcher ----------
  FE.init = function (module) {
    if (module === 'PURCHASE_VENDOR_PO') return FE.initPurchaseVendorPO();
    if (module === 'PURCHASE_GRN') return FE.initPurchaseGRN();
    if (['PROCUREMENT_INDENTS', 'PROCUREMENT_RATES', 'PROCUREMENT_RETURNS', 'PROCUREMENT_AP'].includes(module)) return FE.initProcurement(module);
    if (module === 'PRICE_LISTS') return FE.initPriceLists();
    if (module === 'DOC_NUMBERING') return FE.initDocNumbering();
    if (module === 'WMS_BINS') return FE.initWmsBins();
    if (module === 'WMS_PICK') return FE.initWmsPick();
    if (module === 'WMS_CYCLE') return FE.initWmsCycle();
    if (module === 'WMS_RECONCILE') return FE.initWmsReconcile();
    if (module === 'FG_DISPATCH_CHALLANS') return FE.initDispatchChallans();
    if (module === 'EINVOICE_CONFIG') return FE.initEinvoice();
    if (module === 'MARKETPLACE_INTAKE') return FE.initMarketplace();
    if (module === 'SHIP_FROM_STORE') return FE.initShipRequests();
    // other module handlers added in later steps
    return null;
  };

  window.ERPFeature = FE;
})();

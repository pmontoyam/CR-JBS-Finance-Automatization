// ===================== MÓDULO CASH APPLICATION =====================
// Usa helpers globales de app.js: $, esc, fmt, fmt0, ME, ROLE_LABELS

const STATE_LABELS = {draft:'Borrador',review:'Por revisar',approved:'Aprobado',rejected:'Rechazado',processed:'Procesado'};
function stateTag(s){ return `<span class="state-tag state-${s}">${STATE_LABELS[s]||s}</span>`; }
function hasRole(r){ return ME && (ME.is_admin || (ME.roles||[]).includes(r)); }

// ---------- catálogo de cuentas (cache para el form de cash app) ----------
let ACCOUNTS_CACHE = [];
let ACCOUNT_FIELDS = [];
async function loadAccountsCache(){
  const d = await (await fetch('/api/bank-accounts')).json();
  ACCOUNTS_CACHE = d.accounts || [];
  ACCOUNT_FIELDS = d.fields || [];
  return d;
}

// =====================================================================
//  CASH APPLICATIONS
// =====================================================================
let CA_STATE_FILTER = '';
async function initCashApp(){
  await loadAccountsCache();
  await loadWithholdingsCache();
  loadCashApps();
}
async function loadCashApps(){
  const url = '/api/cash-apps' + (CA_STATE_FILTER ? '?state='+CA_STATE_FILTER : '');
  const d = await (await fetch(url)).json();
  // chips de filtro por estado
  const total = Object.values(d.stats||{}).reduce((a,b)=>a+b,0);
  const chips = [`<div class="ca-chip ${CA_STATE_FILTER===''?'active':''}" onclick="filterCA('')">Todos<b>${total}</b></div>`];
  (d.states||[]).forEach(s=>{
    chips.push(`<div class="ca-chip ${CA_STATE_FILTER===s.key?'active':''}" onclick="filterCA('${s.key}')">${s.label}<b>${d.stats[s.key]||0}</b></div>`);
  });
  $('ca_state_filters').innerHTML = chips.join('');
  // filas
  const rows = d.cash_apps||[];
  if(!rows.length){ $('ca_rows').innerHTML='<tr><td colspan="11" class="empty">Sin cash applications.</td></tr>'; return; }
  $('ca_rows').innerHTML = rows.map(ca=>`
    <tr>
      <td class="mono">#${ca.id}</td>
      <td class="mono">${esc(ca.bank_account||'')}</td>
      <td>${esc(ca.client||'')}</td>
      <td>${esc(ca.project||'')}</td>
      <td class="amt">${fmtMoney(ca.amount)}</td>
      <td class="amt credit">${fmtMoney(ca.total_invoices)}</td>
      <td class="amt debit">${fmtMoney(ca.total_withholdings)}</td>
      <td class="amt">${fmtMoney(ca.adjustment)}</td>
      <td style="text-align:center">${ca.n_attachments?('📎 '+ca.n_attachments):'—'}</td>
      <td>${stateTag(ca.state)}</td>
      <td>${caActions(ca)}</td>
    </tr>`).join('');
}
function filterCA(s){ CA_STATE_FILTER=s; loadCashApps(); }

function caActions(ca){
  const btns = [`<span class="ev" onclick="viewCashApp(${ca.id})">ver</span>`];
  // Client Finance: edita y envía si está en borrador o rechazado
  if(hasRole('client_finance')){
    if(ca.state==='draft'||ca.state==='rejected'){
      btns.push(`<span class="ev" onclick="editCashApp(${ca.id})">editar</span>`);
      btns.push(`<span class="ev" onclick="submitCashApp(${ca.id})">enviar</span>`);
    }
  }
  // R2R: aprueba/rechaza si está en revisión
  if(hasRole('r2r') && ca.state==='review'){
    btns.push(`<span class="ev" onclick="approveCashApp(${ca.id})">aprobar</span>`);
    btns.push(`<span class="ev" onclick="rejectCashApp(${ca.id})">rechazar</span>`);
  }
  // O2C: procesa si está aprobado
  if(hasRole('o2c_india') && ca.state==='approved'){
    btns.push(`<span class="ev" onclick="processCashApp(${ca.id})">procesar</span>`);
  }
  // Admin: puede cambiar/devolver el estado manualmente (punto 2)
  if(ME && ME.is_admin){
    btns.push(`<span class="ev" onclick="revertCashApp(${ca.id},'${ca.state}')">cambiar estado</span>`);
  }
  return btns.join(' ');
}
async function revertCashApp(id, current){
  const opts=[
    {value:'draft',label:'Borrador',color:'draft'},
    {value:'review',label:'Por revisar',color:'review'},
    {value:'approved',label:'Aprobado',color:'approved'},
    {value:'rejected',label:'Rechazado',color:'rejected'},
    {value:'processed',label:'Procesado',color:'processed'},
  ];
  const ns = await uiSelect(`Estado actual: <b>${current}</b>. Elige el nuevo estado:`, opts, {title:`Cambiar estado · Cash App #${id}`, icon:'🔄'});
  if(!ns) return;
  const comments = await uiPrompt('Comentario del cambio', {title:'Comentario (opcional)', multiline:true, okText:'Aplicar', placeholder:'Motivo o nota del cambio…'});
  if(comments===null) return;
  const r = await fetch(`/api/cash-apps/${id}/revert`,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({state:ns,comments})});
  if(!r.ok){ const d=await r.json(); uiToast(d.error||'Error', {type:'err'}); return; }
  uiToast('Estado actualizado', {type:'ok'});
  loadCashApps();
}

// ---------- ver detalle (solo lectura) ----------
async function viewCashApp(id){
  const ca = await (await fetch('/api/cash-apps/'+id)).json();
  const snap = ca.snapshot||{};
  const inv = (ca.invoices||[]).map(i=>`<tr><td>${esc(i.document_number||'')}</td><td class="amt">${esc(i.total_with_vat||'')}</td><td style="font-size:12px;color:var(--ink-soft)">${esc(i.comments||'')}</td></tr>`).join('') || '<tr><td colspan="3" style="color:var(--ink-soft)">sin facturas</td></tr>';
  const wh = (ca.withholdings||[]).map(w=>`<tr><td>${esc(w.wh_label||'')}</td><td class="amt">${esc(w.amount||'')}</td><td style="font-size:12px;color:var(--ink-soft)">${esc(w.comments||'')}</td></tr>`).join('') || '<tr><td colspan="3" style="color:var(--ink-soft)">sin retenciones</td></tr>';
  // validación de monto
  let val = null;
  try { val = await (await fetch(`/api/cash-apps/${id}/validate`)).json(); } catch(e){}
  const valBox = val ? `<div class="snap-box" style="border-color:${val.ok?'var(--credit)':'var(--accent)'}">
      <b>Validación de monto:</b> ${val.ok?'<span style="color:var(--credit)">✓ Calza</span>':'<span style="color:var(--accent)">✗ '+esc(val.message)+'</span>'}</div>` : '';
  $('formTitle').textContent = `Cash Application #${ca.id}`;
  $('formBody').innerHTML = `
    <div class="snap-box">
      <b>Movimiento origen:</b> ${esc(snap.bank||'')} · ${esc(snap.date||'')} · ${esc(snap.description||'')}<br>
      <b>Cuenta:</b> ${esc(ca.bank_account||'')} &nbsp; <b>Estado:</b> ${stateTag(ca.state)}
      ${ca.review_comments?`<br><b>Comentarios R2R:</b> ${esc(ca.review_comments)}`:''}
    </div>
    <div class="fm-grid">
      <div><label>Cliente</label><div>${esc(ca.client||'—')}</div></div>
      <div><label>Proyecto</label><div>${esc(ca.project||'—')}</div></div>
      <div class="full"><label>Comentarios</label><div>${esc(ca.comments||'—')}</div></div>
      <div><label>Monto transacción</label><div>${fmt(ca.transaction_amount)}</div></div>
      <div><label>Ajuste menor</label><div>${fmt(ca.adjustment)}</div></div>
    </div>
    <div class="fm-section"><h4>Billing recognition</h4>
      <table><thead><tr><th>Document Number</th><th class="amt">Total with VAT</th><th>Comentarios</th></tr></thead><tbody>${inv}</tbody></table></div>
    <div class="fm-section"><h4>Withholding</h4>
      <table><thead><tr><th>Retención</th><th class="amt">Monto</th><th>Comentarios</th></tr></thead><tbody>${wh}</tbody></table></div>
    <div style="margin-top:14px">${valBox}</div>
    <div class="fm-section"><h4>Adjuntos</h4>
      <div id="ca_view_attachments" class="att-list"></div></div>
    <div class="fm-section"><h4>Historial de cambios</h4>
      <div id="ca_history"><div class="att-empty">Cargando…</div></div></div>
    <div class="fm-section"><h4>Versiones</h4>
      <div id="ca_versions"><div class="att-empty">Cargando…</div></div></div>`;
  $('formModal').classList.add('show');
  renderAttachments(ca.attachments||[], false);
  // reusar el contenedor de solo lectura
  const av = document.getElementById('ca_view_attachments');
  if(av){
    const atts = ca.attachments||[];
    av.innerHTML = atts.length ? atts.map(a=>`<div class="att-item">
      <span class="att-ico-sm">📎</span>
      <a href="/api/attachments/${a.id}/download" target="_blank" class="att-name">${esc(a.filename)}</a>
      <span class="att-size">${(a.size/1024).toFixed(0)} KB</span></div>`).join('')
      : '<div class="att-empty">Sin adjuntos.</div>';
  }
  loadEntityHistory('cash_app', id, 'ca_history');
  loadCaVersions(id);
}
async function loadCaVersions(caId){
  const box=document.getElementById('ca_versions'); if(!box) return;
  try{
    const d=await (await fetch('/api/cash-apps/'+caId+'/versions')).json();
    const vs=d.versions||[];
    if(!vs.length){ box.innerHTML='<div class="att-empty">Sin versiones.</div>'; return; }
    const actLabel={create:'creación',update:'edición',submit:'envío',approve:'aprobación',reject:'rechazo',process:'procesamiento',revert:'cambio de estado'};
    box.innerHTML='<div class="hist-list">'+vs.map(v=>`
      <div class="hist-item"><div class="hist-dot"></div><div class="hist-body">
        <div><b>v${v.version}</b> · ${actLabel[v.action]||esc(v.action)} <span class="state-tag state-${v.state}" style="margin-left:6px">${esc(v.state)}</span></div>
        <div class="hist-det">por ${esc(v.user_name||'—')} · <span class="ev" onclick="viewVersion(${v.id})">ver snapshot</span></div>
        <div class="hist-ts">${esc((v.ts||'').replace('T',' ').slice(0,16))}</div>
      </div></div>`).join('')+'</div>';
  }catch(e){ box.innerHTML='<div class="att-empty">No se pudo cargar.</div>'; }
}
async function viewVersion(versionId){
  const v=await (await fetch('/api/cash-app-versions/'+versionId)).json();
  const d=v.data||{};
  const inv=(d.invoices||[]).map(i=>`${esc(i.document_number||'')}: ${fmtMoney(i.total_with_vat)}`).join('<br>')||'—';
  const wh=(d.withholdings||[]).map(w=>`${esc(w.wh_label||'')}: ${fmtMoney(w.amount)}`).join('<br>')||'—';
  const body=`<div style="font-size:13px">
    <table style="width:100%;border-collapse:collapse">
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Versión</td><td style="padding:4px 8px"><b>v${v.version}</b> (${esc(v.action)})</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Estado</td><td style="padding:4px 8px">${esc(d.state||'')}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Cliente</td><td style="padding:4px 8px">${esc(d.client||'—')}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Monto transacción</td><td style="padding:4px 8px">${fmtMoney(d.transaction_amount)}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Σ Facturas</td><td style="padding:4px 8px">${fmtMoney(d.total_invoices)}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Σ Retenciones</td><td style="padding:4px 8px">${fmtMoney(d.total_withholdings)}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft)">Ajuste</td><td style="padding:4px 8px">${fmtMoney(d.adjustment)}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft);vertical-align:top">Facturas</td><td style="padding:4px 8px">${inv}</td></tr>
    <tr><td style="padding:4px 8px;color:var(--ink-soft);vertical-align:top">Retenciones</td><td style="padding:4px 8px">${wh}</td></tr>
    </table></div>`;
  uiAlert(body, {title:`Snapshot v${v.version}`, icon:'🕑', okText:'Cerrar'});
}

// historial de cambios de una entidad (cash app, cuenta, retención, etc.)
async function loadEntityHistory(entity, entityId, containerId){
  const box = document.getElementById(containerId);
  if(!box) return;
  try{
    const d = await (await fetch(`/api/logs?entity=${entity}&entity_id=${entityId}`)).json();
    const logs = d.logs||[];
    if(!logs.length){ box.innerHTML='<div class="att-empty">Sin cambios registrados.</div>'; return; }
    const actLabel = {create:'creó',update:'editó',delete:'eliminó',submit:'envió a revisión',
      approve:'aprobó',reject:'rechazó',process:'procesó',revert:'cambió estado',
      status:'cambió estado',attach:'adjuntó',attach_delete:'quitó adjunto'};
    box.innerHTML = `<div class="hist-list">` + logs.map(l=>{
      let det=''; try{ const o=JSON.parse(l.detail||''); det=Object.entries(o).map(([k,v])=>`${k}: ${v}`).join(' · '); }catch(e){ det=l.detail||''; }
      return `<div class="hist-item">
        <div class="hist-dot"></div>
        <div class="hist-body">
          <div><b>${esc(l.user_name||'—')}</b> ${actLabel[l.action]||esc(l.action)}</div>
          ${det?`<div class="hist-det">${esc(det)}</div>`:''}
          <div class="hist-ts">${esc((l.ts||'').replace('T',' ').slice(0,16))}</div>
        </div></div>`;
    }).join('') + `</div>`;
  }catch(e){ box.innerHTML='<div class="att-empty">No se pudo cargar el historial.</div>'; }
}

// ---------- crear / editar ----------
let CA_EDITING = null;
let caInvoices = [];
let caWH = [];
function openCashAppForm(){ CA_EDITING=null; caInvoices=[{document_number:'',total_with_vat:'',comments:''}]; caWH=[]; caSeed={}; renderCashAppForm({}); }
async function editCashApp(id){
  const ca = await (await fetch('/api/cash-apps/'+id)).json();
  CA_EDITING = id;
  caInvoices = (ca.invoices||[]).map(i=>({document_number:i.document_number,total_with_vat:i.total_with_vat,comments:i.comments||''}));
  if(!caInvoices.length) caInvoices=[{document_number:'',total_with_vat:'',comments:''}];
  caWH = (ca.withholdings||[]).map(w=>({withholding_id:w.withholding_id,wh_label:w.wh_label,amount:w.amount,comments:w.comments||''}));
  caSeed={};
  renderCashAppForm(ca);
}
let caSeed = {};
function caCanEditAttachments(ca){
  // estado "razonable": borrador o rechazado (Client Finance aún trabaja)
  const st = ca.state || 'draft';
  return (st==='draft' || st==='rejected');
}
function renderCashAppForm(ca){
  const accOpts = ['<option value="">— elige cuenta —</option>'].concat(
    ACCOUNTS_CACHE.map(a=>`<option value="${esc(a.bank_account)}" ${ca.bank_account===a.bank_account?'selected':''}>${esc(a.bank_account)}${a.bank_name?' · '+esc(a.bank_name):''}</option>`)).join('');
  $('formTitle').textContent = CA_EDITING? `Editar Cash Application #${CA_EDITING}` : 'Nuevo Cash Application';
  const editable = !CA_EDITING || caCanEditAttachments(ca);
  $('formBody').innerHTML = `
    <div class="fm-grid">
      <div class="full"><label>Cuenta de la transacción</label>
        <select id="ca_account" onchange="onAccountPick()">${accOpts}</select></div>
      <div class="full"><div id="ca_account_info" class="snap-box" style="display:none"></div></div>
    </div>
    <!-- ADJUNTOS arriba -->
    <div class="fm-section" id="ca_attach_section" style="display:none">
      <h4>Soportes / adjuntos <span id="ca_attach_lock" style="font-size:11px;color:var(--ink-soft);text-transform:none;letter-spacing:0"></span></h4>
      <div id="ca_dropzone" class="att-drop">
        <div class="att-drop-inner">
          <span class="att-ico">📎</span>
          <div>Arrastra archivos aquí o <span class="att-link">haz clic para elegir</span></div>
          <div class="att-hint">PDF, imágenes y documentos de soporte</div>
        </div>
        <input type="file" id="ca_attach_input" multiple style="display:none">
      </div>
      <div id="ca_attachments" class="att-list"></div>
    </div>
    <div class="fm-grid" style="margin-top:14px">
      <div><label>ID movimiento (opcional)</label><input id="ca_txid" value="${ca.transaction_id||''}" placeholder="nº de movimiento bancario"></div>
      <div><label>Monto de la transacción</label><input id="ca_txamount" value="${ca.transaction_amount!=null?ca.transaction_amount:(caSeed.transaction_amount||'')}" placeholder="0.00" oninput="recalcAmount()"></div>
      <div><label>Client</label><input id="ca_client" value="${esc(ca.client||'')}" maxlength="254"></div>
      <div><label>Project</label><input id="ca_project" value="${esc(ca.project||'')}" maxlength="254"></div>
      <div class="full"><label>Comments</label><textarea id="ca_comments" rows="2" maxlength="254">${esc(ca.comments||caSeed.comments||'')}</textarea></div>
    </div>
    <div class="fm-section">
      <h4>Billing recognition <button class="btn ghost sm" onclick="addInvoice()">+ factura</button></h4>
      <div id="ca_invoices"></div>
    </div>
    <div class="fm-section">
      <h4>Withholding <button class="btn ghost sm" onclick="addWH()">+ retención</button>
        <span style="font-size:11px;color:var(--ink-soft);text-transform:none;letter-spacing:0">(según Business Unit de la cuenta)</span></h4>
      <div id="ca_wh"></div>
    </div>
    <div class="fm-section">
      <div class="fm-grid">
        <div><label>Ajuste menor (redondeo)</label><input id="ca_adjustment" value="${ca.adjustment!=null?ca.adjustment:''}" placeholder="0.00" oninput="recalcAmount()"></div>
        <div></div>
      </div>
      <div id="ca_validation" class="snap-box" style="margin-top:10px"></div>
    </div>
    <div style="margin-top:18px;display:flex;gap:10px">
      <button class="btn" onclick="saveCashApp()">Guardar</button>
      <button class="btn ghost" onclick="closeForm()">Cancelar</button>
      <span id="ca_err" style="color:var(--accent);font-size:12px;align-self:center"></span>
    </div>`;
  renderInvoices(); renderWH();
  $('formModal').classList.add('show');
  if(ca.bank_account) onAccountPick();
  recalcAmount();
  // adjuntos solo disponibles al editar (cuando ya existe el cash app)
  if(CA_EDITING){
    $('ca_attach_section').style.display='block';
    setupDropzone(editable);
    renderAttachments(ca.attachments||[], editable);
    if(!editable){
      $('ca_attach_lock').textContent = '· solo lectura (estado '+(ca.state||'')+')';
    }
  }
}
function setupDropzone(editable){
  const dz = $('ca_dropzone'), inp = $('ca_attach_input');
  if(!dz) return;
  if(!editable){ dz.style.display='none'; return; }
  dz.onclick = ()=> inp.click();
  inp.onchange = ()=> { if(inp.files.length) uploadAttachments(inp.files); };
  dz.ondragover = e=>{ e.preventDefault(); dz.classList.add('over'); };
  dz.ondragleave = ()=> dz.classList.remove('over');
  dz.ondrop = e=>{ e.preventDefault(); dz.classList.remove('over'); if(e.dataTransfer.files.length) uploadAttachments(e.dataTransfer.files); };
}
function renderAttachments(atts, editable){
  const box = $('ca_attachments'); if(!box) return;
  if(!atts.length){ box.innerHTML='<div class="att-empty">Sin soportes adjuntos todavía.</div>'; return; }
  box.innerHTML = atts.map(a=>`<div class="att-item">
    <span class="att-ico-sm">${/\.pdf$/i.test(a.filename)?'📄':(/\.(png|jpe?g|gif|webp)$/i.test(a.filename)?'🖼️':'📎')}</span>
    <a href="/api/attachments/${a.id}/download" target="_blank" class="att-name">${esc(a.filename)}</a>
    <span class="att-size">${(a.size/1024).toFixed(0)} KB</span>
    ${editable?`<span class="att-del" onclick="deleteAttachment(${a.id})" title="Eliminar">✕</span>`:''}
  </div>`).join('');
}
async function uploadAttachments(files){
  if(!CA_EDITING) return;
  if(!files || !files.length){ return; }
  const fd = new FormData();
  for(const f of files) fd.append('files', f);
  uiToast('Subiendo '+files.length+' archivo(s)…', {timeout:1500});
  const r = await fetch(`/api/cash-apps/${CA_EDITING}/attachments`,{method:'POST',body:fd});
  if(!r.ok){ const d=await r.json(); uiToast(d.error||'Error al subir', {type:'err'}); return; }
  const ca = await (await fetch('/api/cash-apps/'+CA_EDITING)).json();
  renderAttachments(ca.attachments||[], caCanEditAttachments(ca));
  $('ca_attach_input').value='';
  uiToast('Soporte adjuntado', {type:'ok'});
  loadCashApps();
}
async function deleteAttachment(attId){
  if(!await uiConfirm('¿Eliminar este soporte adjunto?', {title:'Eliminar adjunto', icon:'🗑️', danger:true, okText:'Eliminar'})) return;
  await fetch(`/api/attachments/${attId}/delete`,{method:'POST'});
  const ca = await (await fetch('/api/cash-apps/'+CA_EDITING)).json();
  renderAttachments(ca.attachments||[], caCanEditAttachments(ca));
  uiToast('Adjunto eliminado', {type:'ok'});
  loadCashApps();
}
function onAccountPick(){
  const ba = $('ca_account').value;
  const acc = ACCOUNTS_CACHE.find(a=>a.bank_account===ba);
  const box = $('ca_account_info');
  if(!acc){ box.style.display='none'; renderWH(); return; }
  // punto 9: mostrar TODOS los campos de la cuenta (no solo 8)
  const parts = ACCOUNT_FIELDS.filter(f=>acc[f.field_key])
    .map(f=>`<b>${esc(f.label)}:</b> ${esc(acc[f.field_key])}`);
  box.innerHTML = parts.length ? parts.join(' &nbsp;·&nbsp; ') : 'cuenta sin datos adicionales en el catálogo';
  box.style.display='block';
  renderWH();
}
function currentBU(){
  const acc = ACCOUNTS_CACHE.find(a=>a.bank_account===($('ca_account')?$('ca_account').value:''));
  return acc ? (acc.business_unit||'') : '';
}
// punto 8: validación de monto en vivo (usa parseAmount/fmtMoney)
function recalcAmount(){
  const box = $('ca_validation'); if(!box) return;
  const tx = parseAmount($('ca_txamount') ? $('ca_txamount').value : 0) || 0;
  const sumInv = caInvoices.reduce((a,i)=>a+(parseAmount(i.total_with_vat)||0),0);
  // punto 7: retenciones siempre restan (valor absoluto)
  const sumWH = caWH.reduce((a,w)=>a+Math.abs(parseAmount(w.amount)||0),0);
  const adj = parseAmount($('ca_adjustment') ? $('ca_adjustment').value : 0) || 0;
  const calc = sumInv - sumWH + adj;
  const diff = Math.round((tx - calc)*100)/100;
  const ok = Math.abs(diff) < 0.01;
  box.innerHTML = `Facturas <b>${fmtMoney(sumInv)}</b> − Retenciones <b>${fmtMoney(sumWH)}</b> + Ajuste <b>${fmtMoney(adj)}</b> = <b>${fmtMoney(calc)}</b><br>`
    + `Monto transacción <b>${fmtMoney(tx)}</b> · `
    + (ok ? '<span style="color:var(--credit);font-weight:700">✓ Calza</span>'
          : `<span style="color:var(--accent);font-weight:700">✗ Diferencia ${fmtMoney(diff)}</span> (se puede guardar, pero no enviar a R2R hasta que calce)`);
  box.style.borderColor = ok ? 'var(--credit)' : 'var(--accent)';
}
function addInvoice(){ caInvoices.push({document_number:'',total_with_vat:'',comments:''}); renderInvoices(); }
function renderInvoices(){
  $('ca_invoices').innerHTML = caInvoices.map((inv,i)=>`
    <div class="line-row" style="grid-template-columns:1fr 130px 1fr auto">
      <input placeholder="Document Number" value="${esc(inv.document_number||'')}" maxlength="254"
        oninput="caInvoices[${i}].document_number=this.value">
      <input placeholder="Total with VAT" value="${esc(inv.total_with_vat||'')}" maxlength="254"
        oninput="caInvoices[${i}].total_with_vat=this.value; recalcAmount()">
      <input placeholder="Comentarios" value="${esc(inv.comments||'')}" maxlength="254"
        oninput="caInvoices[${i}].comments=this.value">
      <button class="btn ghost sm" onclick="caInvoices.splice(${i},1);renderInvoices();recalcAmount()">✕</button>
    </div>`).join('');
}
function addWH(){ caWH.push({withholding_id:'',wh_label:'',amount:'',comments:''}); renderWH(); }
function renderWH(){
  const bu = currentBU();
  const opts = WH_CACHE.filter(w=>!bu || w.business_unit===bu);
  $('ca_wh').innerHTML = caWH.map((w,i)=>{
    const sel = ['<option value="">— retención —</option>'].concat(opts.map(o=>
      `<option value="${o.id}" ${String(w.withholding_id)===String(o.id)?'selected':''}>${esc(o.wh_description||o.wh_gl_account||('WH '+o.id))} (${esc(o.business_unit||'')})</option>`)).join('');
    return `<div class="line-row" style="grid-template-columns:1fr 120px 1fr auto">
      <select onchange="caWH[${i}].withholding_id=this.value; caWH[${i}].wh_label=this.options[this.selectedIndex].text">${sel}</select>
      <input placeholder="Monto" value="${esc(w.amount||'')}" maxlength="254" oninput="caWH[${i}].amount=this.value; recalcAmount()">
      <input placeholder="Comentarios" value="${esc(w.comments||'')}" maxlength="254" oninput="caWH[${i}].comments=this.value">
      <button class="btn ghost sm" onclick="caWH.splice(${i},1);renderWH();recalcAmount()">✕</button>
    </div>`;
  }).join('') + (bu?'':'<div style="font-size:11px;color:var(--ink-soft)">Elige una cuenta para filtrar las retenciones por su Business Unit.</div>');
}
async function saveCashApp(){
  const ba = $('ca_account').value;
  if(!ba){ $('ca_err').textContent='Elige una cuenta'; return; }
  const acc = ACCOUNTS_CACHE.find(a=>a.bank_account===ba)||{};
  // punto 8: normalizar montos a número antes de enviar
  const txAmt = parseAmount($('ca_txamount').value);
  const payload = {
    transaction_id: $('ca_txid').value || null,
    transaction_amount: txAmt,
    bank_account: ba, client:$('ca_client').value, project:$('ca_project').value,
    comments:$('ca_comments').value, amount: txAmt,
    adjustment: parseAmount($('ca_adjustment').value),
    invoices: caInvoices.filter(i=>i.document_number||i.total_with_vat||i.comments)
       .map(i=>({document_number:i.document_number, total_with_vat:parseAmount(i.total_with_vat), comments:i.comments})),
    withholdings: caWH.filter(w=>w.withholding_id||w.amount||w.comments)
       .map(w=>({withholding_id:w.withholding_id, wh_label:w.wh_label, amount:parseAmount(w.amount), comments:w.comments})),
    snapshot: {bank:acc.bank_name||'', business_unit:acc.business_unit||'', currency:acc.currency||''}
  };
  const url = CA_EDITING ? '/api/cash-apps/'+CA_EDITING : '/api/cash-apps';
  const r = await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const d = await r.json();
  if(!r.ok){ $('ca_err').textContent=d.error||'Error'; return; }
  if(d.amount_ok===false){ uiToast((d.amount_msg||'El monto no calza')+'. No podrás enviarlo a R2R hasta que calce.', {type:'warn', title:'Guardado con aviso', timeout:6000}); }
  else { uiToast('Cash application guardado', {type:'ok'}); }
  closeForm(); loadCashApps();
}
async function submitCashApp(id){
  if(!await uiConfirm('¿Enviar este cash application a revisión de R2R?', {title:'Enviar a revisión', icon:'📤', okText:'Enviar'})) return;
  const r = await fetch(`/api/cash-apps/${id}/submit`,{method:'POST'});
  if(!r.ok){ const d=await r.json(); uiToast(d.error||'No se pudo enviar', {type:'err'}); }
  else uiToast('Enviado a revisión', {type:'ok'});
  loadCashApps();
}
async function approveCashApp(id){
  const c = await uiPrompt('Comentarios de aprobación', {title:'Aprobar cash application', icon:'✅', multiline:true, okText:'Aprobar', placeholder:'Opcional…'});
  if(c===null) return;
  await fetch(`/api/cash-apps/${id}/approve`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({comments:c})});
  uiToast('Aprobado', {type:'ok'});
  loadCashApps();
}
async function rejectCashApp(id){
  const c = await uiPrompt('Motivo del rechazo', {title:'Rechazar cash application', icon:'⛔', multiline:true, required:true, okText:'Rechazar', placeholder:'Indica por qué se rechaza (obligatorio)…'});
  if(c===null) return;
  if(!c){ uiToast('Debes indicar el motivo', {type:'err'}); return; }
  const r = await fetch(`/api/cash-apps/${id}/reject`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({comments:c})});
  if(!r.ok){ const d=await r.json(); uiToast(d.error||'Error', {type:'err'}); }
  else uiToast('Rechazado, devuelto a Client Finance', {type:'ok'});
  loadCashApps();
}
async function processCashApp(id){
  if(!await uiConfirm('¿Marcar este cash application como procesado?', {title:'Procesar', icon:'⚙️', okText:'Procesar'})) return;
  await fetch(`/api/cash-apps/${id}/process`,{method:'POST'});
  uiToast('Procesado', {type:'ok'});
  loadCashApps();
}
function closeForm(){ $('formModal').classList.remove('show'); }

// =====================================================================
//  CATÁLOGO DE CUENTAS BANCARIAS
// =====================================================================
let ALL_ACCOUNTS = [];
async function initAccounts(){
  const d = await loadAccountsCache();
  ALL_ACCOUNTS = d.accounts||[];
  ACCOUNT_FIELDS = d.fields||[];
  if($('acct_bulk') && ME && ME.is_admin) $('acct_bulk').innerHTML = bulkBar('bank_accounts','cuentas bancarias');
  renderAccounts();
}
function renderAccounts(){
  const q = ($('acct_search').value||'').toLowerCase();
  const fields = ACCOUNT_FIELDS;
  // contador de incompletas (sin business_unit)
  const incompletas = ALL_ACCOUNTS.filter(a=>!a.business_unit).length;
  $('accounts_head').innerHTML = '<tr><th>Bank Account</th><th>Estado</th>' +
    fields.map(f=>`<th>${esc(f.label)}</th>`).join('') + '<th></th></tr>';
  const rows = ALL_ACCOUNTS.filter(a=>!q || JSON.stringify(a).toLowerCase().includes(q));
  if(!rows.length){ $('accounts_body').innerHTML=`<tr><td colspan="${fields.length+3}" class="empty">Sin cuentas. Crea una, impórtalas, o usa "Generar cuentas faltantes".</td></tr>`; return; }
  $('accounts_body').innerHTML = rows.map(a=>{
    const incompleta = !a.business_unit;
    return `<tr ${incompleta?'style="background:#fdf6ec"':''}>
    <td class="mono"><b>${esc(a.bank_account)}</b></td>
    <td>${incompleta?'<span class="state-tag state-rejected">Falta completar</span>':'<span class="state-tag state-approved">Completa</span>'}</td>
    ${fields.map(f=>`<td>${esc(a[f.field_key]||'')}</td>`).join('')}
    <td style="white-space:nowrap">
      <span class="ev" onclick="openAccountForm(${a.id})">editar</span>
      <span class="ev" onclick="delAccount(${a.id})">borrar</span>
    </td></tr>`;
  }).join('');
}
async function generateMissing(){
  if(!await uiConfirm('Esto creará una cuenta <b>en blanco</b> en el catálogo por cada cuenta detectada en los movimientos que aún no exista, para que veas cuáles faltan completar. ¿Continuar?', {title:'Generar cuentas faltantes', icon:'🏦', okText:'Generar'})) return;
  const r = await fetch('/api/bank-accounts/generate-missing',{method:'POST'});
  const d = await r.json();
  if(!r.ok){ uiToast(d.error||'Error', {type:'err'}); return; }
  uiToast(`Se crearon ${d.created} cuentas en blanco (marcadas como "Falta completar").`, {type:'ok', timeout:5000});
  initAccounts();
}
function openAccountForm(id){
  const acc = id ? ALL_ACCOUNTS.find(a=>a.id===id) : {};
  $('formTitle').textContent = id? 'Editar cuenta bancaria' : 'Nueva cuenta bancaria';
  $('formBody').innerHTML = `
    <div class="fm-grid">
      <div class="full"><label>Bank Account (único) *</label>
        <input id="af_bank_account" value="${esc(acc.bank_account||'')}" maxlength="254"></div>
      ${ACCOUNT_FIELDS.map(f=>`<div><label>${esc(f.label)}</label>
        <input id="af_${f.field_key}" value="${esc(acc[f.field_key]||'')}" maxlength="254"></div>`).join('')}
    </div>
    <div style="margin-top:16px;display:flex;gap:10px">
      <button class="btn" onclick="saveAccount(${id||'null'})">Guardar</button>
      <button class="btn ghost" onclick="closeForm()">Cancelar</button>
      <span id="af_err" style="color:var(--accent);font-size:12px;align-self:center"></span>
    </div>`;
  $('formModal').classList.add('show');
}
async function saveAccount(id){
  const data={};
  ACCOUNT_FIELDS.forEach(f=>{ data[f.field_key]=$('af_'+f.field_key).value; });
  const payload={bank_account:$('af_bank_account').value, data, id:id||undefined};
  const r=await fetch('/api/bank-accounts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const d=await r.json();
  if(!r.ok){ $('af_err').textContent=d.error||'Error'; return; }
  closeForm(); initAccounts();
}
async function delAccount(id){ if(!await uiConfirm('¿Borrar esta cuenta del catálogo?',{title:'Borrar cuenta',icon:'🗑️',danger:true,okText:'Borrar'}))return;
  await fetch(`/api/bank-accounts/${id}/delete`,{method:'POST'}); initAccounts();
}
function manageFields(){
  $('formTitle').textContent='Gestionar campos de cuentas';
  $('formBody').innerHTML = `
    <div style="font-size:13px;margin-bottom:12px">Campos actuales. Puedes agregar nuevos (se aplican a todas las cuentas).</div>
    <div id="fields_list">${ACCOUNT_FIELDS.map(f=>`<span class="chip">${esc(f.label)} <span class="x" onclick="delField('${f.field_key}')">✕</span></span>`).join('')}</div>
    <div class="fm-section"><h4>Agregar campo</h4>
      <div class="line-row" style="grid-template-columns:1fr 1fr auto">
        <input id="nf_label" placeholder="Etiqueta (ej. Cost Center)">
        <input id="nf_key" placeholder="clave_interna (sin espacios)">
        <button class="btn sm" onclick="addField()">Agregar</button>
      </div></div>
    <div style="margin-top:14px"><button class="btn ghost" onclick="closeForm()">Cerrar</button></div>`;
  $('formModal').classList.add('show');
}
async function addField(){
  const label=$('nf_label').value.trim(); let key=$('nf_key').value.trim();
  if(!label){ uiToast('Pon una etiqueta',{type:'err'}); return; }
  if(!key) key=label.toLowerCase().replace(/[^a-z0-9]+/g,'_');
  await fetch('/api/bank-accounts/fields',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({field_key:key,label})});
  await loadAccountsCache(); ACCOUNT_FIELDS=(await (await fetch('/api/bank-accounts/fields')).json()).fields; manageFields();
}
async function delField(key){ if(!await uiConfirm('¿Quitar este campo? (no borra cuentas)',{title:'Quitar campo',icon:'🗑️',danger:true,okText:'Quitar'}))return;
  await fetch(`/api/bank-accounts/fields/${key}/delete`,{method:'POST'});
  ACCOUNT_FIELDS=(await (await fetch('/api/bank-accounts/fields')).json()).fields; manageFields();
}
function openImport(){
  $('formTitle').textContent='Importar cuentas (Excel/CSV)';
  $('formBody').innerHTML = `
    <div style="font-size:13px;line-height:1.6;margin-bottom:10px">
      Pega aquí tus datos copiados desde Excel (con encabezados en la primera fila),
      o pega un CSV. La primera columna o una llamada <b>bank_account</b> debe ser el Bank Account.
    </div>
    <textarea id="imp_data" rows="10" style="width:100%;font-family:monospace;font-size:12px;border:1px solid var(--line);padding:8px"
      placeholder="bank_account	bank_name	country	business_unit&#10;MX-9011	BBVA	Mexico	MX001"></textarea>
    <div style="margin-top:12px;display:flex;gap:10px">
      <button class="btn" onclick="runImport()">Importar</button>
      <button class="btn ghost" onclick="closeForm()">Cancelar</button>
    </div>
    <div id="imp_result" style="margin-top:12px;font-size:13px"></div>`;
  $('formModal').classList.add('show');
}
async function runImport(){
  const raw=$('imp_data').value.trim();
  if(!raw){ return; }
  // detectar separador: tab o coma
  const lines = raw.split(/\r?\n/).filter(x=>x.trim());
  const sep = lines[0].includes('\t') ? '\t' : ',';
  const headers = lines[0].split(sep).map(h=>h.trim().toLowerCase().replace(/ /g,'_'));
  const rows = lines.slice(1).map(line=>{
    const cells = line.split(sep);
    const obj={}; headers.forEach((h,i)=>{ obj[h]=(cells[i]||'').trim(); });
    if(!obj.bank_account && cells[0]) obj.bank_account=cells[0].trim();
    return obj;
  });
  const r = await fetch('/api/bank-accounts/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rows})});
  const d = await r.json();
  $('imp_result').innerHTML = `<b>${d.created||0}</b> creadas, <b>${d.updated||0}</b> actualizadas.` +
    (d.errors&&d.errors.length?`<div style="color:var(--accent);margin-top:6px">${d.errors.slice(0,10).map(esc).join('<br>')}</div>`:'');
  initAccounts();
}

// =====================================================================
//  CATÁLOGO DE RETENCIONES
// =====================================================================
let WH_CACHE = [];
let WH_EDITING = null;
async function loadWithholdingsCache(){
  const d = await (await fetch('/api/withholdings')).json();
  WH_CACHE = d.withholdings||[];
}
async function initWithholdings(){
  await loadWithholdingsCache();
  if($('wh_bulk') && ME && ME.is_admin) $('wh_bulk').innerHTML = bulkBar('withholdings','retenciones');
  renderWHTable();
}
function renderWHTable(){
  $('wh_body').innerHTML = WH_CACHE.map(w=>`<tr>
    <td>${esc(w.wh_gl_account||'')}</td><td>${esc(w.wh_alt_account||'')}</td>
    <td>${esc(w.wh_description||'')}</td><td>${esc(w.wh_short_description||'')}</td>
    <td class="mono">${esc(w.business_unit||'')}</td>
    <td style="white-space:nowrap"><span class="ev" onclick="editWH(${w.id})">editar</span>
      <span class="ev" onclick="delWH(${w.id})">borrar</span></td></tr>`).join('')
    || '<tr><td colspan="6" class="empty">Sin retenciones aún.</td></tr>';
}
function editWH(id){
  const w=WH_CACHE.find(x=>x.id===id); if(!w)return;
  WH_EDITING=id;
  $('wh_gl').value=w.wh_gl_account||''; $('wh_alt').value=w.wh_alt_account||'';
  $('wh_desc').value=w.wh_description||''; $('wh_short').value=w.wh_short_description||'';
  $('wh_bu').value=w.business_unit||'';
  $('wh_editing').textContent='Editando #'+id;
}
async function saveWithholding(){
  const payload={wh_gl_account:$('wh_gl').value,wh_alt_account:$('wh_alt').value,
    wh_description:$('wh_desc').value,wh_short_description:$('wh_short').value,
    business_unit:$('wh_bu').value, id:WH_EDITING||undefined};
  await fetch('/api/withholdings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  ['wh_gl','wh_alt','wh_desc','wh_short','wh_bu'].forEach(id=>$(id).value='');
  WH_EDITING=null; $('wh_editing').textContent='';
  initWithholdings();
}
async function delWH(id){ if(!await uiConfirm('¿Borrar esta retención del catálogo?',{title:'Borrar retención',icon:'🗑️',danger:true,okText:'Borrar'}))return;
  await fetch(`/api/withholdings/${id}/delete`,{method:'POST'}); initWithholdings();
}

// ===================== INTEGRACIÓN BÚSQUEDA → CASH APP =====================
// Crea un cash app partiendo de un movimiento bancario de la búsqueda.
async function newCashAppFromTx(txId){
  // traer el movimiento (de la búsqueda actual) para el snapshot
  let tx = null;
  try {
    const res = await (await fetch('/api/search?'+buildQuery())).json();
    tx = (res.results||[]).find(r=>r.id===txId);
  } catch(e){}
  await loadAccountsCache();
  await loadWithholdingsCache();
  CA_EDITING = null;
  caInvoices = [{document_number:'',total_with_vat:'',comments:''}];
  caWH = [];
  // ir a la pestaña cash app para contexto
  showTab('cashapp');
  // pre-cargar formulario con datos del movimiento
  const seed = {
    transaction_id: txId,
    transaction_amount: tx ? (tx.credit || tx.debit || '') : '',
    bank_account: '',
    comments: tx ? `Mov. ${tx.bank||''} ${tx.date||''} · ${(tx.description||'').slice(0,80)}` : ''
  };
  // intentar emparejar la cuenta del movimiento con una del catálogo
  if(tx && tx.account){
    const match = ACCOUNTS_CACHE.find(a=>a.bank_account===tx.account ||
      (a.bank_account_2 && a.bank_account_2===tx.account));
    if(match) seed.bank_account = match.bank_account;
  }
  caSeed = seed;
  renderCashAppForm(seed);
}

// ===================== SEGUIMIENTO =====================
async function initTracking(){
  const t = await (await fetch('/api/tracking')).json();
  const pct = t.total_transactions ? Math.round(t.identified*100/t.total_transactions) : 0;
  $('trk_cards').innerHTML = `
    <div class="dcard"><div class="n">${fmt0(t.total_transactions)}</div><div class="l">Movimientos totales</div></div>
    <div class="dcard"><div class="n" style="color:var(--warn)">${fmt0(t.not_identified)}</div><div class="l">Sin identificar</div></div>
    <div class="dcard cr"><div class="n">${fmt0(t.identified)}</div><div class="l">Identificados (${pct}%)</div></div>
    <div class="dcard"><div class="n">${fmt0(t.identified_without_cashapp)}</div><div class="l">Identif. sin cash app</div></div>`;
  // barra de avance
  const w = Math.max(2, pct);
  $('trk_bar').innerHTML = `
    <div style="background:#e8e3d8;border:1px solid var(--line);height:26px;position:relative;border-radius:3px;overflow:hidden">
      <div style="background:var(--credit);height:100%;width:${w}%"></div>
      <div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:12px">
        ${fmt0(t.identified)} de ${fmt0(t.total_transactions)} identificados (${pct}%)</div>
    </div>`;
  // tabla de estados
  const lbl = t.state_labels||{};
  const order = ['draft','review','approved','rejected','processed'];
  $('trk_states').innerHTML = order.map(s=>`
    <tr><td>${stateTag(s)} ${lbl[s]||s}</td><td class="amt">${t.cashapps_by_state[s]||0}</td></tr>`).join('');
}

// ===================== BIBLIOTECA DE ARCHIVOS (punto 12) =====================
async function loadFilesLibrary(){
  const d = await (await fetch('/api/files')).json();
  const rows = d.files||[];
  const canDel = hasRole('tesoreria') || hasRole('admin');
  if(!rows.length){ $('files_body').innerHTML='<tr><td colspan="7" class="empty">No hay archivos cargados.</td></tr>'; return; }
  $('files_body').innerHTML = rows.map(f=>`
    <tr>
      <td>${esc(f.filename||'')}</td>
      <td>${f.bank?`<span class="bank-tag">${esc(f.bank)}</span>`:'<span style="color:var(--ink-soft)">—</span>'}</td>
      <td class="amt">${fmt0(f.extracted||0)}</td>
      <td class="amt">${fmt0(f.duplicates||0)}</td>
      <td>${f.error?`<span style="color:var(--accent)">${esc(f.error)}</span>`:'<span style="color:var(--credit)">OK</span>'}</td>
      <td class="mono" style="font-size:11px">${esc((f.uploaded_at||'').replace('T',' ').slice(0,16))}</td>
      <td>${canDel?`<span class="ev" onclick="deleteFile('${f.batch_id}','${esc((f.filename||'').replace(/'/g,""))}')">eliminar</span>`:''}</td>
    </tr>`).join('');
}
async function deleteFile(batchId, name){
  if(!await uiConfirm(`¿Eliminar <b>${esc(name)}</b> y <b>todos</b> sus movimientos? Esta acción no se puede deshacer.`,{title:'Eliminar archivo',icon:'⚠️',danger:true,okText:'Eliminar todo'})) return;
  const r = await fetch(`/api/files/${batchId}/delete`,{method:'POST'});
  const d = await r.json();
  if(!r.ok){ uiToast(d.error||'Error',{type:'err'}); return; }
  uiToast(`Eliminado. Se borraron ${d.removed} movimientos.`,{type:'ok'});
  loadFilesLibrary();
  if(typeof loadStats==='function') loadStats();
}

// ===================== AUDITORÍA (punto 1) =====================
async function loadAudit(){
  const ent = $('audit_entity') ? $('audit_entity').value : '';
  const url = '/api/logs' + (ent ? '?entity='+ent : '');
  const d = await (await fetch(url)).json();
  const rows = d.logs||[];
  const entLabel = {cash_app:'Cash App', user:'Usuario', bank_account:'Cuenta', withholding:'Retención', file:'Archivo'};
  const actLabel = {create:'creó', update:'editó', delete:'eliminó', submit:'envió', approve:'aprobó',
    reject:'rechazó', process:'procesó', identify:'identificó', upload:'cargó', revert:'cambió estado',
    set_roles:'cambió roles', set_groups:'cambió grupos', set_assignments:'cambió asignaciones',
    reset_password:'reseteó contraseña', generate_missing:'generó cuentas faltantes'};
  if(!rows.length){ $('audit_body').innerHTML='<tr><td colspan="6" class="empty">Sin registros.</td></tr>'; return; }
  $('audit_body').innerHTML = rows.map(l=>{
    let det = l.detail||'';
    try { const o=JSON.parse(det); det = Object.entries(o).map(([k,v])=>`${k}: ${v}`).join(', '); } catch(e){}
    return `<tr>
      <td class="mono" style="font-size:11px">${esc((l.ts||'').replace('T',' ').slice(0,19))}</td>
      <td>${esc(l.user_name||'')}</td>
      <td>${entLabel[l.entity]||esc(l.entity||'')}</td>
      <td class="mono">${esc(l.entity_id||'')}</td>
      <td><b>${actLabel[l.action]||esc(l.action||'')}</b></td>
      <td style="font-size:12px;color:var(--ink-soft)">${esc(det).slice(0,120)}</td>
    </tr>`;
  }).join('');
}

// =====================================================================
//  CARGA / DESCARGA MASIVA DE CATÁLOGOS (Fase 3)
// =====================================================================
function bulkBar(catalog, label){
  return `<div class="bulk-bar">
    <span class="bulk-label">Carga masiva:</span>
    <a class="btn ghost sm" href="/api/bulk/${catalog}/export" download>⬇ Descargar datos</a>
    <a class="btn ghost sm" href="/api/bulk/${catalog}/template" download>📄 Plantilla</a>
    <button class="btn ghost sm" onclick="bulkImport('${catalog}','${label}')">⬆ Cargar archivo</button>
  </div>`;
}
async function bulkImport(catalog, label){
  const inp = document.createElement('input');
  inp.type='file'; inp.accept='.csv';
  inp.onchange = async ()=>{
    if(!inp.files.length) return;
    const fd = new FormData(); fd.append('file', inp.files[0]);
    uiToast('Procesando archivo…', {timeout:1500});
    const r = await fetch(`/api/bulk/${catalog}/import`,{method:'POST',body:fd});
    const d = await r.json();
    if(!r.ok){ uiToast(d.error||'Error al importar', {type:'err'}); return; }
    let msg = `Creados: <b>${d.created}</b> · Actualizados: <b>${d.updated}</b>`;
    if(d.errors && d.errors.length){
      msg += `<br><br><b style="color:var(--accent)">${d.errors.length} error(es):</b><br>` +
             d.errors.slice(0,10).map(e=>esc(e)).join('<br>');
    }
    await uiAlert(msg, {title:`Importación de ${label}`, icon: d.errors&&d.errors.length?'⚠️':'✅'});
    // recargar el catálogo correspondiente
    if(catalog==='bank_accounts' && typeof initAccounts==='function') initAccounts();
    if(catalog==='withholdings' && typeof initWithholdings==='function') initWithholdings();
    if(catalog==='tracking_statuses' && typeof loadStatusesAdmin==='function') loadStatusesAdmin();
    if(catalog==='groups' && typeof loadGroupsAdmin==='function') loadGroupsAdmin();
    if(catalog==='users' && typeof loadUsers==='function') loadUsers();
  };
  inp.click();
}

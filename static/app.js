const $ = id => document.getElementById(id);
const fmt = n => n==null ? '' : Number(n).toLocaleString('es-AR',{minimumFractionDigits:2,maximumFractionDigits:2});
const fmt0 = n => n==null ? '0' : Number(n).toLocaleString('es-AR',{maximumFractionDigits:0});
let ME = null;
let charts = {};

// ---------- sesión ----------
const ROLE_LABELS = {admin:'Administrador',tesoreria:'Tesorería',client_finance:'Client Finance',r2r:'R2R',o2c_india:'O2C India'};
async function init(){
  const r = await fetch('/api/me');
  if(!r.ok){ window.location='/login'; return; }
  ME = await r.json();
  const roles = ME.roles || [];
  const roleNames = roles.map(x=>ROLE_LABELS[x]||x).join(', ') || 'sin rol';
  $('who').textContent = ME.display_name + ' · ' + roleNames;
  if(ME.is_admin) document.body.classList.add('is-admin');
  roles.forEach(x=>document.body.classList.add('role-'+x));
  loadStats(); loadFilters(); doSearch();
  refreshNotifBadge();
  setInterval(refreshNotifBadge, 60000);  // refresco periódico
}
async function logout(){ await fetch('/api/logout',{method:'POST'}); window.location='/login'; }
async function changePw(){
  const p = await uiPrompt('Nueva contraseña', {title:'Cambiar contraseña', icon:'🔑', placeholder:'Escribe la nueva contraseña', okText:'Cambiar'});
  if(!p) return;
  const fd=new FormData(); fd.append('new_password',p);
  const r=await fetch('/api/change-password',{method:'POST',body:fd});
  uiToast(r.ok ? 'Contraseña actualizada' : 'Error al cambiar contraseña', {type: r.ok?'ok':'err'});
}

// ---------- pestañas ----------
function showTab(name){
  document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('active',t.dataset.tab===name));
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));
  $('page-'+name).classList.add('active');
  if(name==='dashboard') initDashboard();
  if(name==='inbox') loadInbox();
  if(name==='reports') initReports();
  if(name==='admin') initAdmin();
  if(name==='cashapp') initCashApp();
  if(name==='tracking') initTracking();
  if(name==='accounts') initAccounts();
  if(name==='withholdings') initWithholdings();
  if(name==='files') loadFilesLibrary();
  if(name==='audit') loadAudit();
  if(name==='tickets') loadTickets();
}

// ---------- estadísticas ----------
async function loadStats(){
  const s = await (await fetch('/api/stats')).json();
  const byBank = s.by_bank.map(b=>`${b.bank} ${b.count}`).join(' · ') || '—';
  $('stats').innerHTML = `
    <div class="stat"><div class="n">${s.total}</div><div class="l">Movimientos</div></div>
    <div class="stat"><div class="n">${s.accounts}</div><div class="l">Cuentas</div></div>
    <div class="stat warn"><div class="n">${s.duplicates}</div><div class="l">Posibles duplicados</div></div>
    <div class="stat"><div class="n mono" style="font-size:13px;padding-top:8px">${byBank}</div><div class="l">Por banco</div></div>`;
}
async function loadFilters(){
  const f = await (await fetch('/api/filters')).json();
  $('f_bank').innerHTML = '<option value="">'+t('all')+'</option>' + f.banks.map(b=>`<option>${b}</option>`).join('');
  $('f_currency').innerHTML = '<option value="">'+t('all_f')+'</option>' + f.currencies.map(c=>`<option>${c}</option>`).join('');
  if($('f_country')) $('f_country').innerHTML = '<option value="">'+t('all')+'</option>' + (f.countries||[]).map(c=>`<option>${esc(c)}</option>`).join('');
  if($('f_custom_bank')) $('f_custom_bank').innerHTML = '<option value="">'+t('all')+'</option>' + (f.custom_bank_names||[]).map(c=>`<option>${esc(c)}</option>`).join('');
  window.__accounts = f.accounts || [];
  // poblar estados de seguimiento (punto 6)
  if($('f_tracking')){
    try{
      const d = await (await fetch('/api/tracking-statuses')).json();
      window.__statuses = d.statuses || [];
      $('f_tracking').innerHTML = '<option value="">'+t('all')+'</option>' +
        window.__statuses.map(s=>`<option value="${s.key}">${esc(s.label)}</option>`).join('');
    }catch(e){}
  }
  // poblar selector de grupo de la búsqueda (grupos personalizados)
  if($('f_group')){
    try{
      const g = await (await fetch('/api/groups')).json();
      const opts = ['<option value="">Todas mis cuentas</option>'];
      (g.custom||[]).forEach(gr=>opts.push(`<option value="${gr.id}">${esc(gr.name)} (${gr.accounts.length})</option>`));
      $('f_group').innerHTML = opts.join('');
    }catch(e){}
  }
}

// ---------- búsqueda ----------
function buildQuery(){
  const p = new URLSearchParams();
  const main={bank:'f_bank',account:'f_account',currency:'f_currency',type:'f_type',
    date_from:'f_from',date_to:'f_to',text:'f_text',amount_min:'f_min',amount_max:'f_max'};
  for(const [k,id] of Object.entries(main)){ const v=$(id).value; if(v) p.set(k,v); }
  if($('f_dup').value==='1') p.set('duplicates_only','true');
  if($('f_tracking') && $('f_tracking').value) p.set('tracking_status', $('f_tracking').value);
  if($('f_country') && $('f_country').value) p.set('country', $('f_country').value);
  if($('f_custom_bank') && $('f_custom_bank').value) p.set('custom_bank_name', $('f_custom_bank').value);
  if($('f_cashstate') && $('f_cashstate').value) p.set('cashapp_state', $('f_cashstate').value);
  if($('f_group') && $('f_group').value) p.set('group_id', $('f_group').value);
  // filtros por columna
  const col={f_bank:'c_bank',f_description:'c_desc',f_account:'c_acct',
    date_from:'c_from',date_to:'c_to',debit_min:'c_dmin',debit_max:'c_dmax',
    credit_min:'c_cmin',credit_max:'c_cmax'};
  for(const [k,id] of Object.entries(col)){ const v=$(id).value; if(v){
    // no pisar date_from/to si ya venían del panel principal
    if((k==='date_from'||k==='date_to') && p.get(k)) continue;
    p.set(k,v);
  }}
  return p.toString();
}
let searchTimer=null;
function debouncedSearch(){ clearTimeout(searchTimer); searchTimer=setTimeout(doSearch,350); }
async function doSearch(){
  const res = await (await fetch('/api/search?'+buildQuery())).json();
  const rows = res.results || [];
  if(res.tracking_statuses) window.__statuses = res.tracking_statuses;
  if(!rows.length){ $('rows').innerHTML='<tr><td colspan="11" class="empty">Sin resultados para estos filtros.</td></tr>'; return; }
  $('rows').innerHTML = rows.map(r=>`
    <tr>
      <td><span class="bank-tag">${r.bank}</span></td>
      <td class="mono">${r.date||''}</td>
      <td>${esc(r.description||'')}${r.is_duplicate?'<span class="dupflag">DUP</span>':''}
          ${r.counterparty?`<div style="color:var(--ink-soft);font-size:11px">${esc(r.counterparty)}</div>`:''}</td>
      <td class="mono">${r.account||''}</td>
      <td>${esc(r.country||'')}</td>
      <td class="mono">${esc(r.currency||'')}</td>
      <td>${esc(r.custom_bank_name||'')}</td>
      <td class="amt debit">${fmt(r.debit)}</td>
      <td class="amt credit">${fmt(r.credit)}</td>
      <td>${evidenceCell(r)}</td>
      <td>${cashAppCell(r)}</td>
    </tr>`).join('');
}
// celda de comprobante: imagen (PDF) o referencia de archivo+fila (Excel)
function evidenceCell(r){
  let parts = [];
  if(r.evidence_row) parts.push(`<span class="ev" onclick="showEv(${r.id},'row')">${t('act_row')}</span>`);
  if(r.evidence_page) parts.push(`<span class="ev" onclick="showEv(${r.id},'page')">${t('act_page')}</span>`);
  // movimientos de Excel: mostrar archivo + fila como soporte (Fase 2)
  if(!r.evidence_row && !r.evidence_page && (r.source_file || r.source_row)){
    parts.push(`<span class="ev" onclick='showSource(${JSON.stringify(r).replace(/'/g,"&#39;")})'>ver origen</span>`);
  }
  if(!parts.length) return '<span style="color:var(--ink-soft);font-size:11px">—</span>';
  return parts.join(' · ');
}
// muestra de dónde salió un movimiento de Excel (archivo, hoja, fila)
function showSource(r){
  const rows = [
    ['Archivo origen', r.source_file||'—'],
    ['Hoja', r.source_sheet||'—'],
    ['Fila en el archivo', r.source_row?('#'+r.source_row):'—'],
    ['Banco', r.bank||'—'],
    ['Cuenta', r.account||'—'],
    ['Fecha', r.date||'—'],
    ['Descripción', r.description||'—'],
    ['Contraparte', r.counterparty||'—'],
    ['Débito', r.debit!=null?fmt(r.debit):'—'],
    ['Crédito', r.credit!=null?fmt(r.credit):'—'],
  ];
  const body = `<div style="font-size:13px">
    <p style="margin-bottom:10px;color:var(--ink-soft)">Este movimiento proviene de un archivo Excel. Para rastrearlo, abre el archivo en la <b>hoja</b> indicada y ubica la <b>fila</b>:</p>
    <table style="width:100%;border-collapse:collapse">
      ${rows.map(([k,v])=>`<tr><td style="padding:5px 8px;color:var(--ink-soft);white-space:nowrap;vertical-align:top">${k}</td><td style="padding:5px 8px;font-weight:500">${esc(String(v))}</td></tr>`).join('')}
    </table></div>`;
  uiAlert(body, {title:'Origen del movimiento', icon:'📄', okText:'Cerrar'});
}
function statusLabel(key){
  const s = (window.__statuses||[]).find(x=>x.key===key);
  return s ? s.label : key;
}
function statusColor(key){
  const s = (window.__statuses||[]).find(x=>x.key===key);
  return s ? s.color : 'draft';
}
// celda de estado/acciones de cash app por movimiento
function cashAppCell(r){
  const canCF = ME && (ME.is_admin || (ME.roles||[]).includes('client_finance'));
  const isCredit = !!r.credit;
  let html = '';
  // estado de seguimiento del movimiento
  const st = r.tracking_status || (r.identified ? 'identified' : 'none');
  if(st && st!=='none') html += `<span class="state-tag state-${statusColor(st)}">${esc(statusLabel(st))}</span> `;
  // cash apps existentes: clicables para abrir el detalle (Fase 1)
  if(r.cash_apps && r.cash_apps.length){
    const labels={draft:'Borrador',review:'Por revisar',approved:'Aprobado',rejected:'Rechazado',processed:'Procesado'};
    html += r.cash_apps.map(c=>
      `<span class="state-tag state-${c.state} ca-link" title="Abrir cash app #${c.id}" onclick="openCashAppFromSearch(${c.id})">#${c.id} ${labels[c.state]||c.state}</span>`
    ).join(' ');
  }
  html += '<div style="margin-top:4px">';
  // crear cash app solo en créditos (punto 5)
  if(canCF && isCredit){
    html += `<span class="ev" onclick="newCashAppFromTx(${r.id})">${t('cash_app_add')}</span> · `;
  }
  // cambiar estado manual — cualquier usuario (punto 6)
  html += `<span class="ev" onclick="openStatusMenu(${r.id}, this)">${t('change_status')}</span>`;
  html += '</div>';
  return html;
}
// abrir el cash app relacionado desde la búsqueda
async function openCashAppFromSearch(caId){
  showTab('cashapp');
  // pequeña espera para que cargue el módulo, luego abrir el detalle
  setTimeout(()=>{ if(typeof viewCashApp==='function') viewCashApp(caId); }, 300);
}
// menú para cambiar el estado de seguimiento del movimiento
async function openStatusMenu(txId, el){
  const sts = window.__statuses || [];
  if(!sts.length){ uiToast('No hay estados configurados', {type:'err'}); return; }
  const opts = sts.map(s=>({value:s.key, label:s.label, color:s.color}));
  const key = await uiSelect('Selecciona el nuevo estado del movimiento:', opts, {title:'Cambiar estado', icon:'🏷️'});
  if(!key) return;
  setTxStatus(txId, key);
}
async function setTxStatus(txId, key){
  const r = await fetch(`/api/transactions/${txId}/status`,{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({status:key})});
  if(!r.ok){ const d=await r.json(); uiToast(d.error||'Error', {type:'err'}); return; }
  uiToast('Estado actualizado', {type:'ok'});
  doSearch();
}
async function toggleIdentify(txId, value){
  await setTxStatus(txId, value ? 'identified' : 'none');
}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function clearFilters(){
  ['f_bank','f_account','f_currency','f_type','f_from','f_to','f_text','f_min','f_max','f_dup','f_group','f_tracking','f_country','f_custom_bank','f_cashstate',
   'c_bank','c_desc','c_acct','c_from','c_to','c_dmin','c_dmax','c_cmin','c_cmax']
    .forEach(id=>{ if($(id)) $(id).value=''; });
  doSearch();
}
function exportCsv(){ window.location='/api/export?'+buildQuery(); }

// ---------- evidencia ----------
function showEv(id,kind){
  $('modalTitle').textContent = kind==='row'?'Evidencia · fila del movimiento':'Evidencia · página completa';
  $('modalImg').src = `/api/evidence/${id}/${kind}`;
  $('modal').classList.add('show');
}
function closeModal(){ $('modal').classList.remove('show'); }
document.addEventListener('click',e=>{ if(e.target.id==='modal') closeModal(); });

// ---------- carga de archivos (admin) ----------
function setupUpload(){
  const drop=$('drop'), input=$('fileInput');
  if(!drop) return;
  drop.addEventListener('click',()=>input.click());
  ['dragover','dragenter'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add('over');}));
  ['dragleave','drop'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove('over');}));
  drop.addEventListener('drop',e=>uploadFiles(e.dataTransfer.files));
  input.addEventListener('change',()=>uploadFiles(input.files));
}
async function uploadFiles(files){
  if(!files.length) return;
  const arr = Array.from(files);
  // estado inicial: todos en cola
  const state = arr.map(f=>({name:f.name, status:'queued', info:null}));
  function render(){
    const done = state.filter(s=>s.status==='done'||s.status==='error').length;
    const pct = Math.round(done*100/state.length);
    const bar = `<div style="background:#e8e3d8;border:1px solid var(--line);height:20px;border-radius:3px;overflow:hidden;margin-bottom:8px">
      <div style="background:var(--credit);height:100%;width:${pct}%;transition:width .3s"></div></div>
      <div style="font-size:12px;color:var(--ink-soft);margin-bottom:8px">${done} de ${state.length} archivos (${pct}%)</div>`;
    const rows = state.map(s=>{
      if(s.status==='queued') return `<div class="row"><b>${esc(s.name)}</b> — <span style="color:var(--ink-soft)">en cola…</span></div>`;
      if(s.status==='processing') return `<div class="row" style="border-color:var(--warn)"><b>${esc(s.name)}</b> — <span style="color:var(--warn)">procesando… ⏳</span></div>`;
      if(s.status==='error') return `<div class="row err"><b>${esc(s.name)}</b> — ${esc(s.info||'error')}</div>`;
      const i=s.info; const dup=i.duplicates?` <span class="dup">(${i.duplicates} posibles duplicados)</span>`:'';
      return `<div class="row ok"><b>${esc(s.name)}</b> — ${esc(i.bank||'?')}: ${i.extracted} movimientos${dup}</div>`;
    }).join('');
    $('uplog').innerHTML = bar + rows;
  }
  render();
  for(let idx=0; idx<arr.length; idx++){
    state[idx].status='processing'; render();
    try{
      const fd=new FormData(); fd.append('files', arr[idx]);
      const r = await fetch('/api/upload',{method:'POST',body:fd});
      const res = await r.json();
      if(res.error){ state[idx].status='error'; state[idx].info=res.error; }
      else {
        const info = res.results[0];
        if(info.error){ state[idx].status='error'; state[idx].info=info.error; }
        else { state[idx].status='done'; state[idx].info=info; }
      }
    }catch(e){ state[idx].status='error'; state[idx].info=String(e); }
    render();
  }
  await loadStats(); await loadFilters(); doSearch();
}

// ---------- dashboard ----------
let dashReady=false;
async function initDashboard(){
  if(!dashReady){
    await loadFilters();
    $('d_account').innerHTML = '<option value="">— todas —</option>' +
      (window.__accounts||[]).map(a=>`<option>${a}</option>`).join('');
    const g = await (await fetch('/api/groups')).json();
    const opts = ['<option value="">Todas mis cuentas</option>'];
    g.custom.forEach(gr=>opts.push(`<option value="grp:${gr.id}">${esc(gr.name)} (${gr.accounts.length})</option>`));
    g.auto.forEach(a=>opts.push(`<option value="${a.kind}:${esc(a.value)}">${esc(a.name)}</option>`));
    $('d_group').innerHTML = opts.join('');
    dashReady=true;
  }
  loadDashboard();
}
async function loadDashboard(){
  const p = new URLSearchParams();
  const gv = $('d_group').value;
  if(gv.startsWith('grp:')) p.set('group_id', gv.slice(4));
  const acct = $('d_account').value;
  if(acct) p.set('accounts', acct);
  if($('d_from').value) p.set('date_from',$('d_from').value);
  if($('d_to').value) p.set('date_to',$('d_to').value);
  const d = await (await fetch('/api/dashboard?'+p.toString())).json();
  $('d_count').textContent = fmt0(d.totals.count);
  $('d_debit').textContent = fmt0(d.totals.total_debit);
  $('d_credit').textContent = fmt0(d.totals.total_credit);
  $('d_byaccount').innerHTML = d.by_account.map(a=>`
    <tr><td class="mono">${a.account}</td><td>${a.currency}</td>
    <td class="amt">${a.n}</td>
    <td class="amt debit">${fmt(a.total_debit)}</td>
    <td class="amt credit">${fmt(a.total_credit)}</td></tr>`).join('')
    || '<tr><td colspan="5" class="empty">Sin datos.</td></tr>';
  drawDateChart(d.by_date);
  drawBarChart('chartBank','bank',d.by_bank);
  drawBarChart('chartCurrency','currency',d.by_currency);
}
function drawDateChart(data){
  if(typeof Chart==='undefined'){ noChart('chartDate'); return; }
  const ctx=$('chartDate'); if(charts.date) charts.date.destroy();
  charts.date=new Chart(ctx,{type:'line',data:{labels:data.map(d=>d.date),
    datasets:[
      {label:'Débitos',data:data.map(d=>d.total_debit),borderColor:'#9a3030',backgroundColor:'rgba(154,48,48,.08)',tension:.2,fill:true},
      {label:'Créditos',data:data.map(d=>d.total_credit),borderColor:'#1f6f3d',backgroundColor:'rgba(31,111,61,.08)',tension:.2,fill:true}
    ]},options:{responsive:true,plugins:{legend:{labels:{font:{size:11}}}},scales:{x:{ticks:{font:{size:10}}},y:{ticks:{font:{size:10}}}}}});
}
function drawBarChart(canvasId,key,data){
  if(typeof Chart==='undefined'){ noChart(canvasId); return; }
  const ctx=$(canvasId); if(charts[canvasId]) charts[canvasId].destroy();
  charts[canvasId]=new Chart(ctx,{type:'bar',data:{labels:data.map(d=>d[key]),
    datasets:[
      {label:'Débitos',data:data.map(d=>d.total_debit),backgroundColor:'#9a3030'},
      {label:'Créditos',data:data.map(d=>d.total_credit),backgroundColor:'#1f6f3d'}
    ]},options:{responsive:true,plugins:{legend:{labels:{font:{size:11}}}},scales:{x:{ticks:{font:{size:10}}},y:{ticks:{font:{size:10}}}}}});
}

// ---------- admin ----------
function noChart(canvasId){
  const el=$(canvasId);
  if(el && el.parentElement) el.parentElement.querySelector('h3').insertAdjacentHTML(
    'afterend','<div style="color:var(--ink-soft);font-size:12px">Gráfico no disponible (sin conexión a la librería). Los datos están en la tabla de abajo.</div>');
}
async function initAdmin(){ if(ME && ME.is_admin){
  loadUsers(); loadGroupsAdmin(); loadStatusesAdmin(); loadApiKeys();
  if($('users_bulk')) $('users_bulk').innerHTML = bulkBar('users','usuarios');
  if($('groups_bulk')) $('groups_bulk').innerHTML = bulkBar('groups','grupos');
  if($('status_bulk')) $('status_bulk').innerHTML = bulkBar('tracking_statuses','estados');
} }
async function loadApiKeys(){
  if(!$('apiKeyList')) return;
  const d=await (await fetch('/api/admin/api-keys')).json();
  const keys=d.keys||[];
  $('apiKeyList').innerHTML = keys.length ? keys.map(k=>`
    <div class="uitem" style="display:flex;align-items:center;gap:8px">
      <code style="font-size:11px;word-break:break-all;flex:1">${esc(k)}</code>
      <span class="ev" onclick="copyApiKey('${esc(k)}')">copiar</span>
      <span class="ev" onclick="deleteApiKey('${esc(k)}')">borrar</span>
    </div>`).join('') : '<div style="font-size:12px;color:var(--ink-soft)">Sin claves. Genera una para habilitar la integración.</div>';
}
async function createApiKey(){
  const r=await fetch('/api/admin/api-keys',{method:'POST'});
  const d=await r.json();
  if(d.key){ await uiAlert('Nueva API key generada. Cópiala ahora:<br><br><code style="word-break:break-all">'+esc(d.key)+'</code>', {title:'API key', icon:'🔑'}); }
  loadApiKeys();
}
function copyApiKey(k){ navigator.clipboard.writeText(k).then(()=>uiToast('Copiada', {type:'ok'})); }
async function deleteApiKey(k){
  if(!await uiConfirm('¿Borrar esta API key? Los sistemas que la usen dejarán de tener acceso.', {title:'Borrar API key', icon:'🗑️', danger:true, okText:'Borrar'})) return;
  await fetch('/api/admin/api-keys/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:k})});
  loadApiKeys(); uiToast('Eliminada', {type:'ok'});
}
async function loadStatusesAdmin(){
  const d = await (await fetch('/api/tracking-statuses')).json();
  const colors={draft:'Gris',approved:'Verde',review:'Ámbar',rejected:'Rojo',processed:'Azul'};
  $('statusList').innerHTML = (d.statuses||[]).map(s=>`
    <div class="uitem" style="display:flex;align-items:center;gap:8px">
      <span class="state-tag state-${s.color}">${esc(s.label)}</span>
      <span style="color:var(--ink-soft);font-size:11px">${s.is_system?'sistema':'personalizado'}</span>
      <div style="margin-left:auto">${s.is_system?'':`<span class="ev" onclick="deleteStatus('${s.key}')">borrar</span>`}</div>
    </div>`).join('');
}
async function createStatus(){
  const label=$('ns_label').value.trim();
  if(!label){ uiToast('Pon un nombre', {type:'err'}); return; }
  const color=$('ns_color').value;
  const r=await fetch('/api/tracking-statuses',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({label,color})});
  const d=await r.json();
  if(!r.ok){ uiToast(d.error||'Error', {type:'err'}); return; }
  $('ns_label').value=''; uiToast('Estado agregado', {type:'ok'}); loadStatusesAdmin();
}
async function deleteStatus(key){
  if(!await uiConfirm('¿Borrar este estado? Los movimientos con ese estado quedarán sin identificar.', {title:'Borrar estado', icon:'🗑️', danger:true, okText:'Borrar'})) return;
  const r=await fetch(`/api/tracking-statuses/${key}/delete`,{method:'POST'});
  const d=await r.json();
  if(!r.ok){ uiToast(d.error||'Error', {type:'err'}); return; }
  uiToast('Estado borrado', {type:'ok'}); loadStatusesAdmin();
}
async function loadUsers(){
  const d = await (await fetch('/api/admin/users')).json();
  if(d.error){ $('userList').innerHTML=`<div style="color:var(--accent)">${d.error}</div>`; return; }
  window.__availRoles = d.available_roles || [];
  $('userList').innerHTML = d.users.map(u=>{
    const chips = u.assignments.map(a=>`<span class="chip">${a.kind}: ${esc(a.value)}</span>`).join('') || '<span style="color:var(--ink-soft);font-size:12px">sin asignaciones (no ve nada)</span>';
    const roleTags = (u.roles||[]).map(r=>`<span class="role-badge">${ROLE_LABELS[r]||r}</span>`).join('') || '<span style="color:var(--ink-soft);font-size:11px">sin roles</span>';
    return `<div class="uitem" data-uid="${u.id}">
      <div class="top">
        <span class="name">${esc(u.display_name)}</span>
        <span style="color:var(--ink-soft);font-size:12px">@${esc(u.username)}</span>
        ${roleTags}
        <span class="meta">${u.n_assign} reglas de acceso</span>
      </div>
      <div style="margin-top:6px">${u.is_admin?'<span style="color:var(--ink-soft);font-size:12px">Los administradores ven todo.</span>':chips}</div>
      <div class="acts">
        <button class="btn sm ghost" onclick="editRoles(${u.id})">Editar roles</button>
        ${u.is_admin?'':`<button class="btn sm ghost" onclick="editAssign(${u.id})">Editar asignaciones</button>`}
        ${u.is_admin?'':`<button class="btn sm ghost" onclick="editUserGroups(${u.id})">Editar grupos</button>`}
        <button class="btn sm ghost" onclick="resetPw(${u.id})">Resetear contraseña</button>
        <button class="btn sm ghost" onclick="delUser(${u.id})">Eliminar</button>
      </div>
      <div class="assign-editor" id="re-${u.id}" style="display:none"></div>
      <div class="assign-editor" id="ae-${u.id}" style="display:none"></div>
      <div class="assign-editor" id="ge-${u.id}" style="display:none"></div>
    </div>`;
  }).join('');
}
let roleState={};
function editRoles(uid){
  const box=$('re-'+uid);
  if(box.style.display!=='none'){ box.style.display='none'; return; }
  box.style.display='block';
  const u = null; // tomamos roles actuales del DOM badge no es fiable; pedimos de nuevo
  fetch('/api/admin/users').then(r=>r.json()).then(d=>{
    const usr = d.users.find(x=>x.id===uid);
    roleState[uid] = new Set(usr.roles||[]);
    box.innerHTML = (window.__availRoles||[]).map(r=>`
      <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;margin:3px 10px 3px 0">
        <input type="checkbox" style="width:auto" ${roleState[uid].has(r.key)?'checked':''}
          onchange="roleState[${uid}].has('${r.key}')?roleState[${uid}].delete('${r.key}'):roleState[${uid}].add('${r.key}')"> ${r.label}
      </label>`).join('') +
      `<div style="margin-top:8px"><button class="btn sm" onclick="saveRoles(${uid})">Guardar roles</button></div>`;
  });
}
async function saveRoles(uid){
  await fetch(`/api/admin/users/${uid}/roles`,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({roles:[...roleState[uid]]})});
  $('re-'+uid).style.display='none'; loadUsers();
}
async function createUser(){
  $('userErr').textContent='';
  const roles=[...document.querySelectorAll('#nu_roles input:checked')].map(c=>c.value);
  const r=await fetch('/api/admin/users',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({username:$('nu_user').value.trim(),display_name:$('nu_name').value.trim(),
      password:$('nu_pass').value, roles})});
  const d=await r.json();
  if(!r.ok){ $('userErr').textContent=d.error||'Error'; return; }
  $('nu_user').value=$('nu_name').value=$('nu_pass').value='';
  document.querySelectorAll('#nu_roles input:checked').forEach(c=>c.checked=false);
  loadUsers();
}
async function delUser(id){ if(!await uiConfirm('¿Eliminar este usuario?', {title:'Eliminar usuario', icon:'🗑️', danger:true, okText:'Eliminar'}))return;
  const r=await fetch(`/api/admin/users/${id}/delete`,{method:'POST'});
  const d=await r.json(); if(!r.ok) uiToast(d.error||'Error',{type:'err'}); else uiToast('Usuario eliminado',{type:'ok'}); loadUsers();
}
async function resetPw(id){ const p=await uiPrompt('Nueva contraseña para el usuario', {title:'Resetear contraseña', icon:'🔑', okText:'Resetear'}); if(!p)return;
  const fd=new FormData(); fd.append('password',p);
  await fetch(`/api/admin/users/${id}/password`,{method:'POST',body:fd}); uiToast('Contraseña actualizada', {type:'ok'});
}
let assignState={};
async function editAssign(uid){
  const box=$('ae-'+uid);
  if(box.style.display!=='none'){ box.style.display='none'; return; }
  box.style.display='block';
  const d = await (await fetch(`/api/admin/users/${uid}/assignments`)).json();
  assignState[uid] = d.assignments.map(a=>({kind:a.kind,value:a.value}));
  renderAssign(uid);
}
function renderAssign(uid){
  const box=$('ae-'+uid);
  const rows = assignState[uid].map((a,i)=>`
    <div class="assign-row">
      <select onchange="assignState[${uid}][${i}].kind=this.value">
        <option value="account" ${a.kind==='account'?'selected':''}>Cuenta</option>
        <option value="bank" ${a.kind==='bank'?'selected':''}>Banco</option>
        <option value="country" ${a.kind==='country'?'selected':''}>País (moneda)</option>
      </select>
      <input value="${esc(a.value)}" placeholder="valor" oninput="assignState[${uid}][${i}].value=this.value">
      <button class="btn sm ghost" onclick="assignState[${uid}].splice(${i},1);renderAssign(${uid})">✕</button>
    </div>`).join('');
  box.innerHTML = rows + `
    <div style="margin-top:8px;display:flex;gap:8px">
      <button class="btn sm ghost" onclick="assignState[${uid}].push({kind:'account',value:''});renderAssign(${uid})">+ Regla</button>
      <button class="btn sm" onclick="saveAssign(${uid})">Guardar asignaciones</button>
    </div>
    <div style="font-size:11px;color:var(--ink-soft);margin-top:6px">
      Cuenta = número exacto · Banco = GALICIA/HSBC/SCOTIA/CITIBANK/BOFA · País = moneda (ARS, MXN, PEN, JMD, USD…)
    </div>`;
}
async function saveAssign(uid){
  await fetch(`/api/admin/users/${uid}/assignments`,{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({assignments:assignState[uid]})});
  $('ae-'+uid).style.display='none';
  loadUsers();
}

// editor de grupos asignados al usuario (punto 5) — con opción "seleccionar todos"
let groupState={};
async function editUserGroups(uid){
  const box=$('ge-'+uid);
  if(box.style.display!=='none'){ box.style.display='none'; return; }
  box.style.display='block';
  const d = await (await fetch(`/api/admin/users/${uid}/groups`)).json();
  groupState[uid] = new Set(d.group_ids||[]);
  const all = d.all_groups||[];
  if(!all.length){ box.innerHTML='<div style="font-size:12px;color:var(--ink-soft)">No hay grupos creados. Créalos en el panel "Grupos de cuentas".</div>'; return; }
  box.innerHTML = `
    <div style="margin-bottom:6px"><label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600">
      <input type="checkbox" style="width:auto" onchange="toggleAllGroups(${uid}, this.checked, ${JSON.stringify(all.map(g=>g.id))})"> Seleccionar todos</label></div>
    ${all.map(g=>`<label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;margin:3px 12px 3px 0">
      <input type="checkbox" class="gchk-${uid}" value="${g.id}" style="width:auto" ${groupState[uid].has(g.id)?'checked':''}
        onchange="groupState[${uid}].has(${g.id})?groupState[${uid}].delete(${g.id}):groupState[${uid}].add(${g.id})">
      ${esc(g.name)} (${g.accounts.length})</label>`).join('')}
    <div style="margin-top:8px"><button class="btn sm" onclick="saveUserGroups(${uid})">Guardar grupos</button>
      <span style="font-size:11px;color:var(--ink-soft);margin-left:8px">El usuario verá lo de sus grupos MÁS sus reglas individuales.</span></div>`;
}
function toggleAllGroups(uid, checked, ids){
  groupState[uid] = checked ? new Set(ids) : new Set();
  document.querySelectorAll('.gchk-'+uid).forEach(c=>c.checked=checked);
}
async function saveUserGroups(uid){
  await fetch(`/api/admin/users/${uid}/groups`,{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({group_ids:[...groupState[uid]]})});
  $('ge-'+uid).style.display='none';
  loadUsers();
}

// ---------- grupos (admin) ----------
async function loadGroupsAdmin(){
  await loadFilters();
  $('ng_accounts').innerHTML = (window.__accounts||[]).map(a=>`<option>${a}</option>`).join('');
  const g = await (await fetch('/api/groups')).json();
  $('groupList').innerHTML = g.custom.map(gr=>`
    <div class="uitem">
      <div class="top"><span class="name">${esc(gr.name)}</span>
        <span class="meta">${gr.accounts.length} cuentas</span></div>
      <div style="margin-top:6px">${gr.accounts.map(a=>`<span class="chip">${esc(a)}</span>`).join('')||'<span style="color:var(--ink-soft);font-size:12px">vacío</span>'}</div>
      <div class="acts"><button class="btn sm ghost" onclick="delGroup(${gr.id})">Eliminar</button></div>
    </div>`).join('') || '<div style="color:var(--ink-soft);font-size:12px">Aún no hay grupos personalizados.</div>';
}
async function createGroup(){
  const name=$('ng_name').value.trim();
  if(!name){ uiToast('Ponle un nombre al grupo', {type:'err'}); return; }
  const accounts=[...$('ng_accounts').selectedOptions].map(o=>o.value);
  if(!accounts.length){ uiToast('Selecciona al menos una cuenta', {type:'err'}); return; }
  await fetch('/api/groups',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name,accounts})});
  $('ng_name').value=''; loadGroupsAdmin(); dashReady=false;
}
async function delGroup(id){ if(!await uiConfirm('¿Eliminar este grupo?', {title:'Eliminar grupo', icon:'🗑️', danger:true, okText:'Eliminar'}))return;
  await fetch(`/api/groups/${id}/delete`,{method:'POST'}); loadGroupsAdmin(); dashReady=false;
}

// arranque
setupUpload();
init();

// =====================================================================
//  REPORTES (Fase 4)
// =====================================================================
let REPORT_CHARTS = {};
let LAST_REPORT = null;
async function initReports(){
  // poblar filtros país/banco desde /api/filters
  try{
    const f = await (await fetch('/api/filters')).json();
    if($('r_country')) $('r_country').innerHTML='<option value="">Todos</option>'+(f.countries||[]).map(c=>`<option>${esc(c)}</option>`).join('');
    if($('r_bank')) $('r_bank').innerHTML='<option value="">Todos</option>'+(f.banks||[]).map(c=>`<option>${esc(c)}</option>`).join('');
  }catch(e){}
  loadReports();
}
function reportQuery(){
  const p=new URLSearchParams();
  if($('r_from') && $('r_from').value) p.set('date_from',$('r_from').value);
  if($('r_to') && $('r_to').value) p.set('date_to',$('r_to').value);
  if($('r_country') && $('r_country').value) p.set('country',$('r_country').value);
  if($('r_bank') && $('r_bank').value) p.set('bank',$('r_bank').value);
  return p.toString();
}
async function loadReports(){
  const rep = await (await fetch('/api/reports?'+reportQuery())).json();
  LAST_REPORT = rep;
  // tarjetas resumen
  const totalMov = (rep.by_country||[]).reduce((a,x)=>a+x.n,0);
  const totalCA = (rep.cashapp_state||[]).reduce((a,x)=>a+x.n,0);
  const bl = rep.backlog||{};
  $('r_cards').innerHTML = [
    ['Movimientos', totalMov],
    ['Sin identificar', bl.sin_identificar||0],
    ['Con cash app', bl.con_cash_app||0],
    ['Cash apps', totalCA],
  ].map(([l,v])=>`<div class="rep-card"><div class="v">${fmt0(v)}</div><div class="l">${l}</div></div>`).join('');
  // colores JLL
  const palette = ['#E30613','#1f6f3d','#c97a16','#2f6fb0','#7b4fa3','#5c544b','#1a8a8a','#b06a00'];
  const ink = getComputedStyle(document.documentElement).getPropertyValue('--ink')||'#1a1714';
  const hasChart = (typeof Chart !== 'undefined');
  function draw(id, type, labels, data, label){
    const host = document.getElementById(id); if(!host) return;
    host.innerHTML = '';
    if(hasChart){
      const cv = document.createElement('canvas'); host.appendChild(cv);
      if(REPORT_CHARTS[id]) { try{REPORT_CHARTS[id].destroy();}catch(e){} }
      REPORT_CHARTS[id] = new Chart(cv, {
        type,
        data:{labels, datasets:[{label:label||'', data, backgroundColor: type==='bar'?'#E30613':palette, borderWidth:0}]},
        options:{responsive:true, maintainAspectRatio:false, plugins:{legend:{display:type!=='bar', labels:{color:ink, font:{size:11}}}},
          scales: type==='bar'?{x:{ticks:{color:ink,font:{size:10}}},y:{ticks:{color:ink,font:{size:10}},beginAtZero:true}}:{}}
      });
    } else {
      const max = Math.max(1, ...data);
      const total = data.reduce((a,b)=>a+b,0)||1;
      host.innerHTML = '<div class="mini-bars">' + (labels.map((lb,i)=>{
        const pct = Math.round(data[i]*100/max);
        const share = Math.round(data[i]*100/total);
        return `<div class="mb-row"><div class="mb-lbl">${esc(String(lb))}</div>
          <div class="mb-track"><div class="mb-fill" style="width:${pct}%;background:${palette[i%palette.length]}"></div></div>
          <div class="mb-val">${fmt0(data[i])} <span style="color:var(--ink-soft)">(${share}%)</span></div></div>`;
      }).join('') || '<div class="empty">Sin datos.</div>') + '</div>';
    }
  }
  draw('rc_country','doughnut',(rep.by_country||[]).map(x=>x.k),(rep.by_country||[]).map(x=>x.n));
  draw('rc_bank','bar',(rep.by_bank||[]).map(x=>x.k),(rep.by_bank||[]).map(x=>x.n),'Movimientos');
  draw('rc_tracking','doughnut',(rep.tracking||[]).map(x=>x.label),(rep.tracking||[]).map(x=>x.n));
  draw('rc_castate','doughnut',(rep.cashapp_state||[]).map(x=>x.label),(rep.cashapp_state||[]).map(x=>x.n));
  draw('rc_timeline','bar',(rep.timeline||[]).map(x=>x.d),(rep.timeline||[]).map(x=>x.n),'Cash apps/día');
  // productividad
  const prod = rep.productivity||{created:[],processed:[]};
  const byUser={};
  (prod.created||[]).forEach(x=>{byUser[x.u]=byUser[x.u]||{c:0,p:0}; byUser[x.u].c=x.n;});
  (prod.processed||[]).forEach(x=>{byUser[x.u]=byUser[x.u]||{c:0,p:0}; byUser[x.u].p=x.n;});
  const rows=Object.entries(byUser);
  $('r_productivity').innerHTML = rows.length
    ? rows.map(([u,v])=>`<tr><td>${esc(u)}</td><td class="amt">${v.c}</td><td class="amt">${v.p}</td></tr>`).join('')
    : '<tr><td colspan="3" class="empty">Aún no hay actividad registrada.</td></tr>';
}
function exportReportCsv(){
  if(!LAST_REPORT){ uiToast('No hay datos', {type:'err'}); return; }
  const r=LAST_REPORT; let lines=[];
  const sec=(title,rows)=>{ lines.push(title); rows.forEach(x=>lines.push(x.join(','))); lines.push(''); };
  sec('Movimientos por pais', [['Pais','Cantidad'],...(r.by_country||[]).map(x=>[x.k,x.n])]);
  sec('Movimientos por banco', [['Banco','Cantidad'],...(r.by_bank||[]).map(x=>[x.k,x.n])]);
  sec('Estado de seguimiento', [['Estado','Cantidad'],...(r.tracking||[]).map(x=>[x.label,x.n])]);
  sec('Cash apps por estado', [['Estado','Cantidad','Monto'],...(r.cashapp_state||[]).map(x=>[x.label,x.n,x.amount])]);
  const blob=new Blob(['\ufeff'+lines.join('\n')],{type:'text/csv'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download='reporte_resumen.csv'; a.click();
}

// =====================================================================
//  BANDEJA POR ROL + NOTIFICACIONES (Fase 5)
// =====================================================================
async function loadInbox(){
  const d = await (await fetch('/api/inbox')).json();
  const secs = d.sections||[];
  if(!secs.length){ $('inbox_body').innerHTML='<div class="notif-empty">No tienes tareas asignadas según tu rol.</div>'; return; }
  $('inbox_body').innerHTML = secs.map(s=>`
    <div class="inbox-sec">
      <div class="inbox-sec-head">
        <span class="role-chip">${esc(s.role)}</span>
        <span class="ttl">${esc(s.title)}</span>
        <span class="cnt">${s.count}</span>
      </div>
      <div class="inbox-sec-body">
        <div style="font-size:12px;color:var(--ink-soft);margin:4px 0 8px">${esc(s.desc)}</div>
        ${(s.items&&s.items.length)
          ? s.items.map(it=>`<div class="inbox-row" onclick="inboxOpen('${s.tab}',${it.id})">
              <span class="state-tag state-${it.state}">${esc(it.state_label)}</span>
              <span>#${it.id} · ${esc(it.client||'(sin cliente)')} · ${esc(it.bank_account||'')}</span>
              <span style="margin-left:auto" class="mono">${fmtMoney(it.amount)}</span>
            </div>`).join('')
          : (s.action==='filter_unidentified'
              ? `<div class="inbox-row" onclick="inboxUnidentified()"><span>Ver movimientos sin identificar →</span></div>`
              : '<div style="font-size:12px;color:var(--ink-soft)">Nada pendiente aquí.</div>')}
      </div>
    </div>`).join('');
}
function inboxOpen(tab, id){
  showTab(tab);
  if(tab==='cashapp'){ setTimeout(()=>{ if(typeof viewCashApp==='function') viewCashApp(id); }, 300); }
}
function inboxUnidentified(){
  showTab('search');
  setTimeout(()=>{ if($('f_tracking')) $('f_tracking').value='none'; doSearch(); }, 150);
}

// ---- notificaciones (campana) ----
let NOTIF_OPEN=false;
async function refreshNotifBadge(){
  try{
    const d = await (await fetch('/api/notifications')).json();
    const b = $('notifBadge');
    if(b){ if(d.unread>0){ b.style.display='inline-block'; b.textContent=d.unread>9?'9+':d.unread; } else b.style.display='none'; }
    return d;
  }catch(e){ return {notifications:[],unread:0}; }
}
async function toggleNotifs(){
  const panel = $('notifPanel');
  NOTIF_OPEN = !NOTIF_OPEN;
  if(!NOTIF_OPEN){ panel.style.display='none'; return; }
  const d = await refreshNotifBadge();
  const items = d.notifications||[];
  panel.innerHTML = `<div class="notif-head"><b>Notificaciones</b>
    ${items.some(n=>!n.is_read)?'<span class="ev" onclick="markAllNotifs()">marcar todas leídas</span>':''}</div>`
    + (items.length ? items.map(n=>`
      <div class="notif-item ${n.is_read?'':'unread'}" onclick="openNotif(${n.id},'${n.link_tab||''}',${n.link_id||'null'})">
        <div class="nt">${esc(n.title)}</div>
        ${n.body?`<div class="nb">${esc(n.body)}</div>`:''}
        <div class="nts">${esc((n.ts||'').replace('T',' ').slice(0,16))}</div>
      </div>`).join('') : '<div class="notif-empty">Sin notificaciones.</div>');
  panel.style.display='block';
}
async function openNotif(id, tab, linkId){
  await fetch('/api/notifications/'+id+'/read',{method:'POST'});
  $('notifPanel').style.display='none'; NOTIF_OPEN=false;
  refreshNotifBadge();
  if(tab){ showTab(tab); if(tab==='cashapp' && linkId){ setTimeout(()=>{ if(typeof viewCashApp==='function') viewCashApp(linkId); },300); } }
}
async function markAllNotifs(){
  await fetch('/api/notifications/read-all',{method:'POST'});
  refreshNotifBadge(); toggleNotifs(); NOTIF_OPEN=false; $('notifPanel').style.display='none';
}
// cerrar panel al hacer clic fuera
document.addEventListener('click', e=>{
  if(NOTIF_OPEN && !e.target.closest('.notif-wrap')){ $('notifPanel').style.display='none'; NOTIF_OPEN=false; }
});

// =====================================================================
//  SOPORTE / TICKETS con kanban (Fase 7)
// =====================================================================
let TK_VIEW = 'kanban';
let TK_STATES = {open:'Abierto', in_progress:'En progreso', resolved:'Resuelto', closed:'Cerrado'};
const TK_PRIO = {low:'Baja', medium:'Media', high:'Alta', urgent:'Urgente'};
async function loadTickets(){
  const mine = $('tk_mine') && $('tk_mine').checked;
  const d = await (await fetch('/api/tickets?mine='+(mine?'true':'false'))).json();
  const ts = d.tickets||[];
  if(d.state_labels) TK_STATES = d.state_labels;
  if(TK_VIEW==='kanban') renderKanban(ts); else renderTicketList(ts);
}
function ticketCard(t){
  return `<div class="kan-card" draggable="true" ondragstart="tkDrag(event,${t.id})" onclick="openTicket(${t.id})">
    <div class="kc-title">#${t.id} ${esc(t.title)}</div>
    <div class="kc-meta">
      <span class="prio ${t.priority}">${TK_PRIO[t.priority]||t.priority}</span>
      ${t.category?`<span>${esc(t.category)}</span>`:''}
      <span>💬 ${t.n_messages||0}</span>
    </div>
    <div class="kc-meta" style="margin-top:4px">por ${esc(t.created_by_name||'—')}${t.assigned_to_name?` · asignado a ${esc(t.assigned_to_name)}`:''}</div>
  </div>`;
}
function renderKanban(ts){
  $('tk_kanban').style.display='grid'; $('tk_list').style.display='none';
  const cols = Object.keys(TK_STATES);
  $('tk_kanban').innerHTML = cols.map(st=>{
    const items = ts.filter(t=>t.state===st);
    return `<div class="kan-col" data-state="${st}" ondragover="tkOver(event)" ondragleave="tkLeave(event)" ondrop="tkDrop(event,'${st}')">
      <h5>${esc(TK_STATES[st])} <span>${items.length}</span></h5>
      ${items.map(ticketCard).join('')}
    </div>`;
  }).join('');
}
function renderTicketList(ts){
  $('tk_kanban').style.display='none'; $('tk_list').style.display='block';
  if(!ts.length){ $('tk_list').innerHTML='<div class="empty">Sin solicitudes.</div>'; return; }
  $('tk_list').innerHTML = `<table><thead><tr><th>#</th><th>Título</th><th>Categoría</th><th>Prioridad</th><th>Estado</th><th>Mensajes</th><th>Creado por</th></tr></thead><tbody>`
    + ts.map(t=>`<tr style="cursor:pointer" onclick="openTicket(${t.id})">
        <td class="mono">#${t.id}</td><td>${esc(t.title)}</td><td>${esc(t.category||'')}</td>
        <td><span class="prio ${t.priority}">${TK_PRIO[t.priority]||t.priority}</span></td>
        <td>${esc(TK_STATES[t.state]||t.state)}</td><td>${t.n_messages||0}</td><td>${esc(t.created_by_name||'')}</td>
      </tr>`).join('') + '</tbody></table>';
}
function toggleTicketView(){
  TK_VIEW = TK_VIEW==='kanban' ? 'list' : 'kanban';
  $('tk_viewbtn').textContent = TK_VIEW==='kanban' ? 'Ver como lista' : 'Ver como kanban';
  loadTickets();
}
// drag & drop kanban
let TK_DRAG=null;
function tkDrag(e,id){ TK_DRAG=id; e.dataTransfer.effectAllowed='move'; }
function tkOver(e){ e.preventDefault(); e.currentTarget.classList.add('over'); }
function tkLeave(e){ e.currentTarget.classList.remove('over'); }
async function tkDrop(e,state){
  e.preventDefault(); e.currentTarget.classList.remove('over');
  if(TK_DRAG==null) return;
  await fetch('/api/tickets/'+TK_DRAG+'/state',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({state})});
  TK_DRAG=null; loadTickets();
}
async function newTicket(){
  const out = await uiForm('Nueva solicitud de soporte', [
    {key:'title', label:'Título', required:true, placeholder:'Resumen breve del problema o solicitud'},
    {key:'category', label:'Categoría', type:'select', value:'Carga de archivos',
      options:[{value:'Carga de archivos',label:'Carga de archivos'},{value:'Cash application',label:'Cash application'},
               {value:'Catálogos',label:'Catálogos'},{value:'Accesos/usuarios',label:'Accesos/usuarios'},
               {value:'Otro',label:'Otro'}]},
    {key:'priority', label:'Prioridad', type:'select', value:'medium',
      options:[{value:'low',label:'Baja'},{value:'medium',label:'Media'},{value:'high',label:'Alta'},{value:'urgent',label:'Urgente'}]},
    {key:'description', label:'Descripción', type:'textarea', placeholder:'Detalle de la solicitud…'},
  ], {icon:'🎫', okText:'Crear solicitud'});
  if(!out) return;
  const r = await fetch('/api/tickets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(out)});
  const d = await r.json();
  if(!r.ok){ uiToast(d.error||'Error', {type:'err'}); return; }
  uiToast('Solicitud creada', {type:'ok'}); loadTickets();
}
async function openTicket(id){
  const t = await (await fetch('/api/tickets/'+id)).json();
  $('formTitle').textContent = `Ticket #${t.id} · ${t.title}`;
  const stateOpts = Object.keys(TK_STATES).map(s=>`<option value="${s}" ${t.state===s?'selected':''}>${esc(TK_STATES[s])}</option>`).join('');
  $('formBody').innerHTML = `
    <div class="snap-box">
      <b>${esc(t.title)}</b> <span class="prio ${t.priority}">${TK_PRIO[t.priority]||t.priority}</span><br>
      <div style="margin-top:5px;color:var(--ink-soft);font-size:12px">${esc(t.category||'')} · creado por ${esc(t.created_by_name||'—')} · ${esc((t.created_at||'').replace('T',' ').slice(0,16))}</div>
      ${t.description?`<div style="margin-top:8px">${esc(t.description)}</div>`:''}
    </div>
    <div class="fm-grid" style="margin-top:12px">
      <div><label>Estado</label><select id="tk_state" onchange="setTicketState(${t.id},this.value)">${stateOpts}</select></div>
      <div><label>Asignación</label><div style="padding-top:6px">${t.assigned_to_name?esc(t.assigned_to_name):'<span class="ev" onclick="assignTicket('+t.id+')">asignármelo</span>'}</div></div>
    </div>
    <div class="fm-section"><h4>Conversación</h4>
      <div class="chat-thread" id="tk_thread">${renderThread(t.messages||[])}</div>
      <div style="display:flex;gap:8px;margin-top:10px">
        <input id="tk_msg" placeholder="Escribe un mensaje…" style="flex:1;padding:9px 11px;border:1px solid var(--line);border-radius:6px;background:var(--field);font-family:inherit" onkeydown="if(event.key==='Enter')sendTicketMessage(${t.id})">
        <button class="btn sm" onclick="sendTicketMessage(${t.id})">Enviar</button>
      </div>
    </div>`;
  $('formModal').classList.add('show');
}
function renderThread(msgs){
  if(!msgs.length) return '<div class="att-empty">Aún no hay mensajes.</div>';
  return msgs.map(m=>`<div class="chat-msg ${ME&&m.user_id===ME.id?'mine':''}">
    <div class="cm-head">${esc(m.user_name||'—')} · ${esc((m.ts||'').replace('T',' ').slice(0,16))}</div>
    <div>${esc(m.body||'')}</div></div>`).join('');
}
async function sendTicketMessage(id){
  const inp=$('tk_msg'); const body=inp.value.trim();
  if(!body) return;
  const r=await fetch('/api/tickets/'+id+'/message',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({body})});
  if(!r.ok){ uiToast('Error al enviar',{type:'err'}); return; }
  const t=await (await fetch('/api/tickets/'+id)).json();
  $('tk_thread').innerHTML=renderThread(t.messages||[]);
  inp.value='';
  $('tk_thread').scrollTop=$('tk_thread').scrollHeight;
}
async function setTicketState(id,state){
  await fetch('/api/tickets/'+id+'/state',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({state})});
  uiToast('Estado actualizado',{type:'ok'});
}
async function assignTicket(id){
  await fetch('/api/tickets/'+id+'/assign',{method:'POST'});
  uiToast('Asignado a ti',{type:'ok'}); openTicket(id);
}

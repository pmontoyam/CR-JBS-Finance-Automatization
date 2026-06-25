// ============ TEMA (modo oscuro) + IDIOMA ============
function toggleTheme(){
  const root = document.documentElement;
  const dark = root.getAttribute('data-theme') === 'dark';
  if(dark){ root.removeAttribute('data-theme'); localStorage.setItem('bc_theme','light'); }
  else { root.setAttribute('data-theme','dark'); localStorage.setItem('bc_theme','dark'); }
  const btn = document.getElementById('themeBtn');
  if(btn) btn.textContent = dark ? '🌙' : '☀️';
}

// Diccionario de traducciones. Clave -> {es, en}
const I18N = {
  app_title: {es:"Centro de Búsqueda Bancaria", en:"Bank Search Center"},
  change_pw: {es:"Cambiar contraseña", en:"Change password"},
  logout: {es:"Salir", en:"Log out"},
  // tabs
  tab_search: {es:"Búsqueda", en:"Search"},
  tab_inbox: {es:"Mi bandeja", en:"My inbox"},
  tab_dashboard: {es:"Dashboard", en:"Dashboard"},
  tab_reports: {es:"Reportes", en:"Reports"},
  tab_cashapp: {es:"Cash Application", en:"Cash Application"},
  tab_tracking: {es:"Seguimiento", en:"Tracking"},
  tab_accounts: {es:"Cuentas Bancarias", en:"Bank Accounts"},
  tab_withholdings: {es:"Retenciones", en:"Withholdings"},
  tab_files: {es:"Archivos", en:"Files"},
  tab_audit: {es:"Auditoría", en:"Audit"},
  tab_tickets: {es:"Soporte", en:"Support"},
  tab_admin: {es:"Administración", en:"Administration"},
  // filtros de busqueda
  f_bank: {es:"Banco", en:"Bank"},
  f_account: {es:"Cuenta", en:"Account"},
  f_currency: {es:"Moneda", en:"Currency"},
  f_country: {es:"País", en:"Country"},
  f_custom_bank: {es:"Custom Bank Name", en:"Custom Bank Name"},
  f_cashstate: {es:"Estado Cash App", en:"Cash App status"},
  f_tracking: {es:"Estado seguimiento", en:"Tracking status"},
  f_type: {es:"Tipo", en:"Type"},
  f_from: {es:"Desde", en:"From"},
  f_to: {es:"Hasta", en:"To"},
  f_text: {es:"Texto / Contraparte", en:"Text / Counterparty"},
  f_amin: {es:"Monto mín.", en:"Amount min."},
  f_amax: {es:"Monto máx.", en:"Amount max."},
  f_group: {es:"Grupo de cuentas", en:"Account group"},
  f_identified: {es:"Identificación", en:"Identification"},
  f_dup: {es:"Duplicados", en:"Duplicates"},
  btn_search: {es:"Buscar", en:"Search"},
  btn_clear: {es:"Limpiar", en:"Clear"},
  btn_export: {es:"Exportar CSV", en:"Export CSV"},
  all: {es:"Todos", en:"All"},
  all_f: {es:"Todas", en:"All"},
  // tabla
  col_bank: {es:"Banco", en:"Bank"},
  col_date: {es:"Fecha", en:"Date"},
  col_desc: {es:"Descripción", en:"Description"},
  col_account: {es:"Cuenta", en:"Account"},
  col_country: {es:"País", en:"Country"},
  col_currency: {es:"Moneda", en:"Currency"},
  col_custom: {es:"Custom Bank", en:"Custom Bank"},
  col_debit: {es:"Débito", en:"Debit"},
  col_credit: {es:"Crédito", en:"Credit"},
  col_evidence: {es:"Comprobante", en:"Voucher"},
  col_cashapp: {es:"Cash App / Estado", en:"Cash App / Status"},
  // acciones comunes
  act_view: {es:"ver", en:"view"},
  act_edit: {es:"editar", en:"edit"},
  act_delete: {es:"borrar", en:"delete"},
  act_page: {es:"página", en:"page"},
  act_row: {es:"fila", en:"line"},
  cash_app_add: {es:"+ cash app", en:"+ cash app"},
  change_status: {es:"cambiar estado", en:"change status"},
};

function t(key){
  const lang = window.__lang || 'es';
  const e = I18N[key];
  return e ? (e[lang] || e.es) : key;
}

function setLang(lang){
  window.__lang = lang;
  localStorage.setItem('bc_lang', lang);
  const sel = document.getElementById('langSel');
  if(sel) sel.value = lang;
  applyI18n();
  // recargar filtros y resultados para traducir opciones dinámicas
  if(typeof loadFilters === 'function'){ try{ loadFilters(); }catch(e){} }
  if(typeof doSearch === 'function' && document.getElementById('page-search') && document.getElementById('page-search').classList.contains('active')){ try{ doSearch(); }catch(e){} }
}

function applyI18n(){
  document.querySelectorAll('[data-i18n]').forEach(el=>{
    const key = el.getAttribute('data-i18n');
    if(I18N[key]) el.textContent = t(key);
  });
  document.querySelectorAll('[data-i18n-ph]').forEach(el=>{
    const key = el.getAttribute('data-i18n-ph');
    if(I18N[key]) el.setAttribute('placeholder', t(key));
  });
}

// init de tema/idioma al cargar
(function(){
  window.__lang = localStorage.getItem('bc_lang') || 'es';
  document.addEventListener('DOMContentLoaded', ()=>{
    const sel = document.getElementById('langSel'); if(sel) sel.value = window.__lang;
    const dark = document.documentElement.getAttribute('data-theme')==='dark';
    const btn = document.getElementById('themeBtn'); if(btn) btn.textContent = dark ? '☀️' : '🌙';
    applyI18n();
  });
})();

// ============ FORMATO Y PARSEO DE NÚMEROS (punto 8) ============
// Parsea un string con separadores de miles/decimales a número.
// Acepta formato es-AR (1.234,56) y en (1,234.56) de forma tolerante.
function parseAmount(str){
  if(str==null) return null;
  if(typeof str === 'number') return str;
  let s = String(str).trim().replace(/\s/g,'');
  if(!s) return null;
  s = s.replace(/[^0-9.,\-]/g,'');
  if(s===''||s==='-') return null;
  const lastComma = s.lastIndexOf(','), lastDot = s.lastIndexOf('.');
  if(lastComma>-1 && lastDot>-1){
    // el último separador es el decimal
    if(lastComma>lastDot){ s = s.replace(/\./g,'').replace(',','.'); }
    else { s = s.replace(/,/g,''); }
  } else if(lastComma>-1){
    // solo comas: si hay 1 coma con 1-2 decimales => decimal, si no, miles
    const parts = s.split(',');
    if(parts.length===2 && parts[1].length<=2) s = s.replace(',','.');
    else s = s.replace(/,/g,'');
  }
  // solo puntos: se asume punto decimal estándar
  const n = parseFloat(s);
  return isNaN(n) ? null : n;
}
// Formatea número con separador de miles y 2 decimales, según idioma.
function fmtMoney(n){
  if(n==null||n==='') return '';
  const num = typeof n==='number' ? n : parseAmount(n);
  if(num==null) return '';
  const loc = (window.__lang==='en') ? 'en-US' : 'es-AR';
  return num.toLocaleString(loc, {minimumFractionDigits:2, maximumFractionDigits:2});
}

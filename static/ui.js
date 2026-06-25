// ============ UI: modales y toasts (Fase 1) ============
// Reemplazan a alert/confirm/prompt nativos con popups estéticos.
// Todas devuelven Promesa.

(function(){
  // contenedor raíz
  function root(){
    let r = document.getElementById('ui-modal-root');
    if(!r){
      r = document.createElement('div');
      r.id = 'ui-modal-root';
      document.body.appendChild(r);
    }
    return r;
  }

  // estilos inyectados una sola vez
  if(!document.getElementById('ui-modal-styles')){
    const st = document.createElement('style');
    st.id = 'ui-modal-styles';
    st.textContent = `
      .uim-overlay{position:fixed;inset:0;background:rgba(15,18,22,.55);display:flex;
        align-items:center;justify-content:center;z-index:1000;padding:20px;
        animation:uimFade .14s ease}
      @keyframes uimFade{from{opacity:0}to{opacity:1}}
      @keyframes uimPop{from{transform:translateY(8px) scale(.98);opacity:0}to{transform:none;opacity:1}}
      .uim-box{background:var(--panel,#fff);color:var(--ink,#1a1714);border:1px solid var(--line,#d9d3c7);
        border-radius:10px;max-width:460px;width:100%;box-shadow:0 18px 50px rgba(0,0,0,.28);
        animation:uimPop .16s ease;overflow:hidden}
      .uim-box.wide{max-width:560px}
      .uim-head{padding:16px 20px 0;font-size:15px;font-weight:600;color:var(--ink,#1a1714)}
      .uim-body{padding:10px 20px 4px;font-size:13.5px;color:var(--ink-soft,#5c544b);line-height:1.5}
      .uim-body b{color:var(--ink,#1a1714)}
      .uim-field{margin-top:12px}
      .uim-field label{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.6px;
        color:var(--ink-soft,#5c544b);margin-bottom:5px}
      .uim-field input,.uim-field textarea,.uim-field select{width:100%;padding:9px 11px;
        border:1px solid var(--line,#d9d3c7);border-radius:6px;background:var(--field,#fff);
        color:var(--ink,#1a1714);font-family:inherit;font-size:13.5px}
      .uim-field textarea{resize:vertical;min-height:74px}
      .uim-opts{margin-top:10px;display:flex;flex-direction:column;gap:6px;max-height:280px;overflow:auto}
      .uim-opt{display:flex;align-items:center;gap:9px;padding:10px 12px;border:1px solid var(--line,#d9d3c7);
        border-radius:7px;cursor:pointer;font-size:13.5px;transition:.1s}
      .uim-opt:hover{border-color:var(--accent,#b8232f);background:var(--soft-bg,#faf8f3)}
      .uim-opt .dot{width:10px;height:10px;border-radius:50%;flex:0 0 auto}
      .uim-foot{padding:14px 20px 18px;display:flex;gap:10px;justify-content:flex-end}
      .uim-btn{font-family:inherit;font-size:13px;padding:9px 18px;border-radius:6px;cursor:pointer;
        border:1px solid var(--line,#d9d3c7);background:var(--field,#fff);color:var(--ink,#1a1714)}
      .uim-btn:hover{border-color:var(--ink-soft,#5c544b)}
      .uim-btn.primary{background:var(--ink,#1a1714);color:#fff;border-color:var(--ink,#1a1714)}
      .uim-btn.danger{background:var(--accent,#b8232f);color:#fff;border-color:var(--accent,#b8232f)}
      .uim-btn.primary:hover,.uim-btn.danger:hover{opacity:.9}
      .uim-icon{font-size:18px;margin-right:6px}
      /* toasts */
      #ui-toast-root{position:fixed;top:18px;right:18px;z-index:1100;display:flex;
        flex-direction:column;gap:10px;max-width:360px}
      .uim-toast{background:var(--panel,#fff);border:1px solid var(--line,#d9d3c7);border-left:4px solid var(--ink-soft);
        border-radius:8px;padding:12px 16px;font-size:13px;color:var(--ink,#1a1714);
        box-shadow:0 8px 24px rgba(0,0,0,.18);animation:uimToastIn .2s ease;cursor:pointer}
      .uim-toast.ok{border-left-color:var(--credit,#1f6f3d)}
      .uim-toast.err{border-left-color:var(--accent,#b8232f)}
      .uim-toast.warn{border-left-color:var(--warn,#c97a16)}
      .uim-toast .tt{font-weight:600;margin-bottom:2px}
      @keyframes uimToastIn{from{transform:translateX(20px);opacity:0}to{transform:none;opacity:1}}
    `;
    document.head.appendChild(st);
  }

  function build(opts){
    return new Promise(resolve=>{
      const ov = document.createElement('div');
      ov.className = 'uim-overlay';
      const box = document.createElement('div');
      box.className = 'uim-box' + (opts.wide ? ' wide' : '');
      box.innerHTML = `
        ${opts.title?`<div class="uim-head">${opts.icon?`<span class="uim-icon">${opts.icon}</span>`:''}${opts.title}</div>`:''}
        <div class="uim-body">${opts.bodyHtml||''}</div>
        <div class="uim-foot">${opts.footHtml||''}</div>`;
      ov.appendChild(box);
      root().appendChild(ov);

      function close(val){ ov.remove(); resolve(val); }
      ov.addEventListener('mousedown', e=>{ if(e.target===ov && opts.dismissable!==false) close(opts.cancelValue); });
      document.addEventListener('keydown', function esc(e){
        if(e.key==='Escape' && opts.dismissable!==false){ document.removeEventListener('keydown',esc); close(opts.cancelValue); }
      });
      opts.wire && opts.wire(box, close);
      // focus al primer input o botón primario
      setTimeout(()=>{
        const f = box.querySelector('input,textarea,select,.uim-btn.primary');
        if(f) f.focus();
      },30);
    });
  }

  // ---- ALERTA ----
  window.uiAlert = function(message, {title='Aviso', icon='', okText='Entendido'}={}){
    return build({
      title, icon,
      bodyHtml: `<div>${message}</div>`,
      footHtml: `<button class="uim-btn primary" data-ok>${okText}</button>`,
      cancelValue: true,
      wire: (box, close)=>{ box.querySelector('[data-ok]').onclick=()=>close(true); }
    });
  };

  // ---- CONFIRMAR ----
  window.uiConfirm = function(message, {title='Confirmar', icon='', okText='Aceptar', cancelText='Cancelar', danger=false}={}){
    return build({
      title, icon,
      bodyHtml: `<div>${message}</div>`,
      footHtml: `<button class="uim-btn" data-cancel>${cancelText}</button>
                 <button class="uim-btn ${danger?'danger':'primary'}" data-ok>${okText}</button>`,
      cancelValue: false,
      wire: (box, close)=>{
        box.querySelector('[data-ok]').onclick=()=>close(true);
        box.querySelector('[data-cancel]').onclick=()=>close(false);
      }
    });
  };

  // ---- PROMPT (texto / textarea) ----
  window.uiPrompt = function(message, {title='', icon='', value='', placeholder='', okText='Guardar', cancelText='Cancelar', multiline=false, required=false, label=''}={}){
    return build({
      title: title||message, icon,
      bodyHtml: `${title?`<div>${message}</div>`:''}
        <div class="uim-field">${label?`<label>${label}</label>`:''}
        ${multiline
          ? `<textarea data-inp placeholder="${placeholder}">${value||''}</textarea>`
          : `<input data-inp type="text" value="${(value||'').replace(/"/g,'&quot;')}" placeholder="${placeholder}">`}
        </div>`,
      footHtml: `<button class="uim-btn" data-cancel>${cancelText}</button>
                 <button class="uim-btn primary" data-ok>${okText}</button>`,
      cancelValue: null,
      wire: (box, close)=>{
        const inp = box.querySelector('[data-inp]');
        const ok = ()=>{ const v=inp.value.trim(); if(required && !v){ inp.style.borderColor='var(--accent)'; return; } close(v); };
        box.querySelector('[data-ok]').onclick = ok;
        box.querySelector('[data-cancel]').onclick = ()=>close(null);
        if(!multiline) inp.addEventListener('keydown', e=>{ if(e.key==='Enter') ok(); });
      }
    });
  };

  // ---- SELECCIÓN de una lista de opciones ----
  // options: [{value, label, color}]
  window.uiSelect = function(message, options, {title='Seleccionar', icon='', cancelText='Cancelar'}={}){
    const colorMap = {draft:'#9aa3ad',approved:'#1f6f3d',review:'#c97a16',rejected:'#b8232f',processed:'#2f6fb0'};
    return build({
      title, icon,
      bodyHtml: `${message?`<div>${message}</div>`:''}
        <div class="uim-opts">${options.map((o,i)=>`
          <div class="uim-opt" data-i="${i}">
            ${o.color?`<span class="dot" style="background:${colorMap[o.color]||o.color}"></span>`:''}
            <span>${o.label}</span>
          </div>`).join('')}</div>`,
      footHtml: `<button class="uim-btn" data-cancel>${cancelText}</button>`,
      cancelValue: null,
      wire: (box, close)=>{
        box.querySelectorAll('.uim-opt').forEach(el=>{
          el.onclick = ()=> close(options[+el.dataset.i].value);
        });
        box.querySelector('[data-cancel]').onclick = ()=>close(null);
      }
    });
  };

  // ---- formulario genérico: fields=[{key,label,type,value,options,placeholder,required}] ----
  window.uiForm = function(title, fields, {icon='', okText='Guardar', cancelText='Cancelar'}={}){
    return build({
      title, icon, wide:true,
      bodyHtml: fields.map(f=>{
        if(f.type==='select'){
          return `<div class="uim-field"><label>${f.label}</label>
            <select data-k="${f.key}">${(f.options||[]).map(o=>`<option value="${o.value}" ${o.value===f.value?'selected':''}>${o.label}</option>`).join('')}</select></div>`;
        }
        if(f.type==='textarea'){
          return `<div class="uim-field"><label>${f.label}</label><textarea data-k="${f.key}" placeholder="${f.placeholder||''}">${f.value||''}</textarea></div>`;
        }
        return `<div class="uim-field"><label>${f.label}</label>
          <input data-k="${f.key}" type="${f.type||'text'}" value="${(f.value!=null?String(f.value):'').replace(/"/g,'&quot;')}" placeholder="${f.placeholder||''}"></div>`;
      }).join(''),
      footHtml: `<button class="uim-btn" data-cancel>${cancelText}</button>
                 <button class="uim-btn primary" data-ok>${okText}</button>`,
      cancelValue: null,
      wire: (box, close)=>{
        box.querySelector('[data-ok]').onclick = ()=>{
          const out={}; let bad=false;
          fields.forEach(f=>{
            const el = box.querySelector(`[data-k="${f.key}"]`);
            const v = el.value.trim();
            if(f.required && !v){ el.style.borderColor='var(--accent)'; bad=true; }
            out[f.key]=v;
          });
          if(!bad) close(out);
        };
        box.querySelector('[data-cancel]').onclick = ()=>close(null);
      }
    });
  };

  // ---- TOAST ----
  window.uiToast = function(message, {type='', title='', timeout=3500}={}){
    let r = document.getElementById('ui-toast-root');
    if(!r){ r=document.createElement('div'); r.id='ui-toast-root'; document.body.appendChild(r); }
    const el = document.createElement('div');
    el.className = 'uim-toast ' + (type||'');
    el.innerHTML = (title?`<div class="tt">${title}</div>`:'') + `<div>${message}</div>`;
    el.onclick = ()=> el.remove();
    r.appendChild(el);
    if(timeout) setTimeout(()=>{ el.style.opacity='0'; el.style.transition='opacity .3s'; setTimeout(()=>el.remove(),300); }, timeout);
  };
})();

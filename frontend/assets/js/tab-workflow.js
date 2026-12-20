// ═══════════════════════════════════════════════════════════════════
//  tab-workflow.js — Página Workflow (06): flujo procesal BPMN + chat
//  COGEP flotante. Requiere core.js. Extraído/adaptado de dashboard.html.
// ═══════════════════════════════════════════════════════════════════

const WF_PALETTE = ['#00e5ff','#a855f7','#10e98c','#ffc947','#ff4d6d','#6366f1','#2dd4bf','#f472b6'];
let wfState = { scale:1, tx:0, ty:0, data:null, drag:null, salud:null,
                show:{ lanes:true, labels:true, notes:true },
                highlight:null,     // Set of node ids traversed by the selected causa
                causa:null };       // { juicio, label, seqByNode, actsByNode, totalPasos }



// wfWrap (word-wrap a label into <=maxLines lines of ~maxChars) se movió a
// core.js: lo usan también otras pestañas (Foundation Layer en tab-maltg.js)
// que no cargan este archivo.

// point on box boundary toward an external point (cx2,cy2)
function wfBorder(n, x2, y2){
  const cx=n.x+n.w/2, cy=n.y+n.h/2;
  const dx=x2-cx, dy=y2-cy;
  if(dx===0 && dy===0) return {x:cx,y:cy};
  const hw=n.w/2, hh=n.h/2;
  const sx = dx!==0 ? hw/Math.abs(dx) : Infinity;
  const sy = dy!==0 ? hh/Math.abs(dy) : Infinity;
  const t = Math.min(sx,sy);
  return { x:cx+dx*t, y:cy+dy*t };
}

function renderWorkflow(wf){
  if(!wf || wf.error) return;
  wfState.data = wf;
  const svg = document.getElementById('wf-svg');
  const empty = document.getElementById('wf-empty');
  if(empty) empty.style.display='none';

  // resolved colours / fonts (CSS vars are not valid inside SVG attributes)
  const FUI="'Plus Jakarta Sans',sans-serif", FMONO="'IBM Plex Mono',monospace";
  const C = isDark
    ? { node:'#0d1525', box:'#0a1124', t1:'#e8f0ff', t2:'#7a8db0', edge:'#5a6b8c', pill:'#0a1020' }
    : { node:'#ffffff', box:'#ffffff', t1:'#1a2438', t2:'#5a6b88', edge:'#9aa8c0', pill:'#ffffff' };
  const GOLD='#ffc947', GREEN='#10e98c', ROSE='#ff4d6d', CYAN='#00e5ff';

  const nodeById = {};
  wf.nodes.forEach(n=>nodeById[n.id]=n);
  const stageColor = {};
  (wf.stages||[]).forEach((g,i)=> stageColor[g.id]=WF_PALETTE[i%WF_PALETTE.length]);

  let lanes='', edges='', nodes='', notes='';

  // ── Stage lanes (Etapas) ──
  // Each lane is the BPMN group's own defined box (position + size), so it
  // covers exactly its area and the group of activities inside it — matching
  // the dashed "Etapa" boxes of the source diagram.
  if(wfState.show.lanes){
    (wf.stages||[]).forEach((g,i)=>{
      const col=stageColor[g.id];
      lanes += `<g>
        <rect x="${g.x}" y="${g.y}" width="${g.w}" height="${g.h}"
              fill="${col}" fill-opacity="0.05" stroke="${col}" stroke-opacity="0.55" stroke-width="3" stroke-dasharray="10 8" rx="18"/>
        <rect x="${g.x+g.w/2-Math.min(g.w*0.42,210)}" y="${g.y-34}" width="${Math.min(g.w*0.84,420)}" height="28" rx="5"
              fill="${C.pill}" stroke="${col}" stroke-opacity="0.5"/>
        <text x="${g.x+g.w/2}" y="${g.y-14}" text-anchor="middle"
              font-family="${FUI}" font-size="18" font-weight="700"
              fill="${col}">${wfEsc(g.label)}</text>
      </g>`;
    });
  }

  // ── Causa overlay: which nodes were traversed ──
  const HL = wfState.highlight;   // Set of node ids, or null
  const hlActive = HL && HL.size>0;

  // ── Flows (edges) ──
  wf.flows.forEach(f=>{
    const s=nodeById[f.source], t=nodeById[f.target];
    if(!s||!t) return;
    const verts = f.vertices||[];
    const firstTarget = verts.length? verts[0] : {x:t.x+t.w/2, y:t.y+t.h/2};
    const lastSource  = verts.length? verts[verts.length-1] : {x:s.x+s.w/2, y:s.y+s.h/2};
    const p0 = wfBorder(s, firstTarget.x, firstTarget.y);
    const pN = wfBorder(t, lastSource.x, lastSource.y);
    const pts=[p0, ...verts, pN];
    const d = 'M '+pts.map(p=>`${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' L ');
    const onPath = hlActive && HL.has(f.source) && HL.has(f.target);
    const eStroke = onPath ? '#000' : C.edge;
    const eW = onPath ? 3.4 : 2.2;
    const eOp = (hlActive && !onPath) ? 0.25 : 1;
    edges += `<path d="${d}" fill="none" stroke="${eStroke}" stroke-width="${eW}" opacity="${eOp}" marker-end="url(#wf-arrow${onPath?'-hl':''})"/>`;
    if(onPath){
      // flujo direccional animado, coloreado por el estado COGEP del nodo destino
      const al = (wfState.salud && wfState.salud.node_alerts) ? wfState.salud.node_alerts[f.target] : null;
      const aCol = al ? (SALUD_COL[al.estado]||CYAN) : CYAN;
      edges += `<path class="wf-anim-edge" d="${d}" fill="none" stroke="${aCol}" stroke-width="2.6" stroke-linecap="round" opacity="0.95"/>`;
    }
    if(wfState.show.labels && f.label){
      const mid = pts[Math.floor(pts.length/2)];
      const lbl = f.label.trim();
      const w = 18 + lbl.length*8;
      edges += `<g>
        <rect x="${(mid.x-w/2).toFixed(1)}" y="${(mid.y-13).toFixed(1)}" width="${w}" height="22" rx="11"
              fill="${C.pill}" stroke="${GOLD}" stroke-opacity="0.55"/>
        <text x="${mid.x.toFixed(1)}" y="${(mid.y+3).toFixed(1)}" text-anchor="middle"
              font-family="${FMONO}" font-size="13" fill="${GOLD}">${wfEsc(lbl)} d</text>
      </g>`;
    }
  });

  // ── Nodes ──
  const seqByNode = (wfState.causa&&wfState.causa.seqByNode) || {};
  const seqBadge = (n)=>{
    if(!hlActive || !HL.has(n.id)) return '';
    const arr=seqByNode[n.id]||[];
    if(!arr.length) return '';
    const txt = arr.length<=3 ? arr.join('·') : (arr[0]+'…'+arr[arr.length-1]);
    const w = 18 + txt.length*8.5;
    return `<g>
      <rect x="${(n.x-8).toFixed(1)}" y="${(n.y-12).toFixed(1)}" width="${w.toFixed(1)}" height="24" rx="12" fill="#000"/>
      <text x="${(n.x-8+w/2).toFixed(1)}" y="${(n.y+4).toFixed(1)}" text-anchor="middle" font-family="${FMONO}" font-size="13" font-weight="700" fill="#fff">${wfEsc(txt)}</text>
    </g>`;
  };
  // ── Alertas COGEP por nodo (razonador): anillo pulsante + etiqueta ──
  const nodeAlerts = (wfState.salud && wfState.salud.node_alerts) || {};
  const alertBadge = (n)=>{
    const al = nodeAlerts[n.id];
    if(!al) return '';
    const c = SALUD_COL[al.estado]||'#64748b';
    const cx = n.x + n.w, cy = n.y;
    const txt = al.estado==='CUMPLE' ? '✓' : (al.estado==='ALERTA'?'!':'+'+al.exceso+'d');
    const w = Math.max(26, 12 + txt.length*9);
    const pulse = al.estado!=='CUMPLE' ? `<circle class="wf-pulse-ring" cx="${cx}" cy="${cy}" r="15" fill="none" stroke="${c}" stroke-width="4"/>` : '';
    return `<g>
      ${pulse}
      <circle cx="${cx}" cy="${cy}" r="14" fill="${c}" stroke="${isDark?'#0d1525':'#fff'}" stroke-width="2.5"/>
      <text x="${cx}" y="${cy+4.5}" text-anchor="middle" font-family="${FMONO}" font-size="${txt.length>2?10:13}" font-weight="700" fill="#0a0f1d">${txt}</text>
      <title>${al.estado} — ${al.articulo} (regla ${al.regla})${al.exceso?` · exceso ${al.exceso} días hábiles`:''}</title>
    </g>`;
  };

  wf.nodes.forEach(n=>{
    const hit = hlActive && HL.has(n.id);
    const dim = hlActive && !hit ? 0.30 : 1;   // fade non-traversed nodes
    const clickable = hit ? ' wf-hit' : '';
    if(n.kind==='event'){
      const isStart = (n.eventType||'').toLowerCase()==='start';
      const col = isStart? GREEN:ROSE;
      const cx=n.x+n.w/2, cy=n.y+n.h/2, r=Math.min(n.w,n.h)/2;
      nodes += `<g class="wf-node${clickable}" data-id="${n.id}" opacity="${dim}">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="${hit?'#000':col}" fill-opacity="${hit?0.10:0.16}"
                stroke="${hit?'#000':col}" stroke-width="${hit?6:(isStart?3:4)}"/>
        <text x="${cx}" y="${cy+5}" text-anchor="middle" font-family="${FUI}"
              font-size="15" font-weight="700" fill="${hit?'#000':col}">${isStart?'INICIO':'FIN'}</text>
        ${seqBadge(n)}
        ${alertBadge(n)}
      </g>`;
    } else {
      const col = stageColor[n.stage] || CYAN;
      const lines = wfWrap(n.label, 20, 4);
      const lh=17;
      const startY = n.y + n.h/2 - ((lines.length-1)*lh)/2;
      const txtFill = hit ? '#000' : C.t1;
      const tspans = lines.map((ln,i)=>
        `<text x="${n.x+n.w/2}" y="${(startY+i*lh+5).toFixed(1)}" text-anchor="middle"
               font-family="${FUI}" font-size="15" font-weight="${hit?700:400}" fill="${txtFill}">${wfEsc(ln)}</text>`).join('');
      nodes += `<g class="wf-node${clickable}" data-id="${n.id}" opacity="${dim}" style="cursor:pointer">
        <rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="12"
              fill="${hit?'#111':C.node}" fill-opacity="${hit?0.08:1}" stroke="${hit?'#000':col}" stroke-width="${hit?5:2.5}"/>
        <rect x="${n.x}" y="${n.y}" width="6" height="${n.h}" rx="3" fill="${hit?'#000':col}"/>
        ${tspans}
        ${seqBadge(n)}
        ${alertBadge(n)}
      </g>`;
    }
  });

  // ── Annotations (notes) ──
  if(wfState.show.notes){
    (wf.annotations||[]).forEach(a=>{
      const lines=wfWrap(a.content, 26, 4);
      const tspans=lines.map((ln,i)=>
        `<text x="${a.x+10}" y="${a.y+18+i*15}" font-family="${FUI}" font-size="12.5"
               fill="${C.t2}">${wfEsc(ln)}</text>`).join('');
      notes += `<g>
        <rect x="${a.x}" y="${a.y}" width="${Math.max(a.w,150)}" height="${Math.max(a.h, lines.length*15+16)}"
              rx="6" fill="${GOLD}" fill-opacity="0.06" stroke="${GOLD}" stroke-opacity="0.4" stroke-dasharray="4 4"/>
        ${tspans}
      </g>`;
    });
  }

  svg.innerHTML = `
    <defs>
      <marker id="wf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 1 L 9 5 L 0 9 z" fill="${C.edge}"/>
      </marker>
      <marker id="wf-arrow-hl" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M 0 1 L 9 5 L 0 9 z" fill="#000"/>
      </marker>
    </defs>
    <g id="wf-root">
      <g id="wf-lanes">${lanes}</g>
      <g id="wf-notes">${notes}</g>
      <g id="wf-edges">${edges}</g>
      <g id="wf-nodes">${nodes}</g>
    </g>`;

  // legend
  const leg=document.getElementById('wf-legend');
  if(leg){
    let h = '<span><svg width="16" height="16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="#10e98c" stroke-width="2"/></svg>Evento inicio</span>'
          + '<span><svg width="16" height="16" aria-hidden="true"><circle cx="8" cy="8" r="6" fill="none" stroke="#ff4d6d" stroke-width="3"/></svg>Evento fin</span>'
          + '<span><span style="color:var(--gold)">⏱</span>Días estimados</span>';
    (wf.stages||[]).forEach(g=>{
      const c=stageColor[g.id];
      h+=`<span><span class="wf-legend__swatch" style="background:${c}"></span>${wfEsc(g.numero||'')} ${wfEsc((g.label||'').replace(/^[\d.]+\s*/,''))}</span>`;
    });
    leg.innerHTML=h;
  }

  wfBindNodeTips();
  wfApplyTransform();
}

function wfApplyTransform(){
  const root=document.getElementById('wf-root');
  if(root) root.setAttribute('transform', `translate(${wfState.tx},${wfState.ty}) scale(${wfState.scale})`);
}

// apply a parsed workflow payload to the UI (header, stats strip, diagram)
function wfApplyData(wf){
  if(!wf || wf.error){
    const empty=document.getElementById('wf-empty');
    if(empty){ empty.style.display='flex'; empty.textContent = (wf&&wf.error)?('Error: '+wf.error):'Sin datos'; }
    return;
  }
  pendingWf = wf;
  // changing the diagram invalidates any causa overlay
  wfState.highlight=null;
  const csel=document.getElementById('wf-causa'); if(csel) csel.value='';
  setTxt('wf-causa-info','');
  setTxt('wf-proc-name', wf.codigo ? `${wf.codigo} · ${wf.nombre}` : (wf.nombre||''));
  setTxt('wf-badge',     wf.nombre || 'WORKFLOW');
  setTxt('wf-hash',      wf.hash ? wf.hash.slice(0,8)+'…' : '—');
  setTxt('wf-srcfile',   '/workflow/'+(wf.file||''));
  const sel=document.getElementById('wf-file'); if(sel && wf.file) sel.value=wf.file;
  // second selector — processes contained in the selected file
  const psel=document.getElementById('wf-proc'), plbl=document.getElementById('wf-proc-lbl');
  const procs=wf.processes||[];
  if(psel){
    if(procs.length>1){
      psel.innerHTML=procs.map(p=>`<option value="${p.idx}">${wfEsc((p.codigo?p.codigo+' · ':'')+(p.nombre||('Proceso '+(p.idx+1))))}</option>`).join('');
      psel.value=String(wf.row||0);
      psel.style.display=''; if(plbl) plbl.style.display='';
    } else {
      psel.style.display='none'; if(plbl) plbl.style.display='none';
    }
  }
  const st = wf.stats||{};
  setTxt('wf-k-act',   st.activities ?? '—');
  setTxt('wf-k-flow',  st.flows ?? '—');
  setTxt('wf-k-stage', st.stages ?? '—');
  setTxt('wf-k-ev',    st.events ?? '—');
  renderWorkflow(wf);
  setTimeout(()=>{ renderWorkflow(wf); wfFit(); }, 50);
}

// fill the <select> with the BPMN files available in /data
function wfPopulateFiles(list, current){
  const sel=document.getElementById('wf-file'); if(!sel) return;
  const files=(list&&list.files)||[];
  sel.innerHTML = files.length
    ? files.map(f=>`<option value="${f.file}">${f.file}</option>`).join('')
    : '<option value="">(sin archivos BPMN)</option>';
  const cur = current || (list&&list.default) || (files[0]&&files[0].file);
  if(cur) sel.value=cur;
}

// load + diagram a specific file (file combo onchange) — resets to first process
async function wfLoadFile(file){
  if(!file) return;
  await wfFetch(file, 0, file);
}

// load + diagram a specific process within the current file (process combo onchange)
async function wfLoadProcess(row){
  const file=(document.getElementById('wf-file')||{}).value || (pendingWf&&pendingWf.file);
  if(!file) return;
  await wfFetch(file, row, file);
}

async function wfFetch(file, row, label){
  const empty=document.getElementById('wf-empty');
  if(empty){ empty.style.display='flex'; empty.textContent='Cargando '+label+'…'; }
  try{
    const r=await fetch('/api/workflow?file='+encodeURIComponent(file)+'&row='+encodeURIComponent(row)+'&_='+Date.now());
    wfApplyData(await r.json());
  }catch(e){ console.error('wfFetch', e); if(empty) empty.textContent='Error cargando '+label; }
}

function wfFit(){
  const wf=wfState.data; const wrap=document.getElementById('wf-canvas-wrap');
  if(!wf||!wrap) return;
  const cw=wrap.clientWidth, ch=wrap.clientHeight;
  const pad=80;
  const wW=(wf.bbox.maxX-wf.bbox.minX)+pad*2;
  const wH=(wf.bbox.maxY-wf.bbox.minY)+pad*2;
  const sc=Math.min(cw/wW, ch/wH);
  wfState.scale=sc;
  wfState.tx = (cw - wW*sc)/2 - (wf.bbox.minX-pad)*sc;
  wfState.ty = (ch - wH*sc)/2 - (wf.bbox.minY-pad)*sc;
  wfApplyTransform();
}

function wfZoom(factor){
  const wrap=document.getElementById('wf-canvas-wrap'); if(!wrap) return;
  const cx=wrap.clientWidth/2, cy=wrap.clientHeight/2;
  wfZoomAt(factor, cx, cy);
}
function wfZoomAt(factor, px, py){
  const ns=Math.max(0.05, Math.min(4, wfState.scale*factor));
  const k=ns/wfState.scale;
  wfState.tx = px - (px - wfState.tx)*k;
  wfState.ty = py - (py - wfState.ty)*k;
  wfState.scale=ns;
  wfApplyTransform();
}

function wfToggle(key){
  wfState.show[key]=!wfState.show[key];
  const btn=document.getElementById('wf-'+(key==='labels'?'labels':key==='notes'?'notes':'lanes')+'-btn');
  if(btn) btn.classList.toggle('active', wfState.show[key]);
  if(wfState.data){ const s={...wfState}; renderWorkflow(wfState.data); wfState.scale=s.scale; wfState.tx=s.tx; wfState.ty=s.ty; wfApplyTransform(); }
}

function wfBindNodeTips(){
  const tip=document.getElementById('wf-tip');
  const wrap=document.getElementById('wf-canvas-wrap');
  if(!tip||!wrap) return;
  const acts=(wfState.causa&&wfState.causa.actsByNode)||{};
  wrap.querySelectorAll('.wf-node').forEach(g=>{
    const id=g.getAttribute('data-id');
    const n=(wfState.data.nodes||[]).find(x=>x.id===id);
    if(!n) return;
    const hasActs=Array.isArray(acts[id]) && acts[id].length>0;
    g.addEventListener('mousemove',ev=>{
      const r=wrap.getBoundingClientRect();
      tip.style.display='block';
      tip.style.left=Math.min(r.width-290, ev.clientX-r.left+14)+'px';
      tip.style.top=(ev.clientY-r.top+14)+'px';
      const st=(wfState.data.stages||[]).find(s=>s.id===n.stage);
      let html=`<div class="wf-tip__title">${wfEsc(n.label)}</div>`+
        `<div>${n.kind==='event'?'Evento':'Actividad'}${st?' · '+wfEsc(st.label):''}</div>`;
      if(hasActs){
        const ps=acts[id];
        html+=`<span class="wf-tip__step">Recorrido: paso ${ps.map(p=>p.seq).join(', ')}</span>`+
              `<div style="color:var(--cyan);margin-top:6px">▸ Clic para ver el detalle</div>`;
      }
      tip.innerHTML=html;
    });
    g.addEventListener('mouseleave',()=>{ tip.style.display='none'; });
    if(hasActs){
      g.style.cursor='pointer';
      g.addEventListener('click',(ev)=>{ ev.stopPropagation(); tip.style.display='none'; wfOpenActivity(id); });
    }
  });
}

// ── Activity detail window (modal) ──
// Texto legible: los nombres del SATJE llegan en mayúsculas y sin tildes.
const WF_TILDES = { RAZON:'razón', UNICA:'única', UNICO:'único', ENVIO:'envío', TRAMITE:'trámite', PRORROGA:'prórroga',
  TELEMATICA:'telemática', TELEMATICO:'telemático', DIAS:'días', DIA:'día', MAS:'más', PRACTICA:'práctica',
  ULTIMA:'última', ULTIMO:'último', NUMERO:'número', TECNICO:'técnico', TECNICA:'técnica', AUTOMATICO:'automático',
  AUTOMATICA:'automática', INTERES:'interés', CEDULA:'cédula', PAGINA:'página', GENERICO:'genérico', GENERICA:'genérica',
  JURIDICO:'jurídico', JURIDICA:'jurídica', PUBLICO:'público', PUBLICA:'pública', PERIODO:'período' };
const WF_SIGLAS = new Set(['COGEP','COFJ','CRE','SATJE','IESS','CNJ','RUC','PDF','IA','XAI']);
function wfWord(w){
  const up=w.toUpperCase();
  if(WF_SIGLAS.has(up)) return up;
  if(WF_TILDES[up]) return WF_TILDES[up];
  if(/CION$/.test(up)) return up.slice(0,-4).toLowerCase()+'ción';
  if(/SION$/.test(up)) return up.slice(0,-4).toLowerCase()+'sión';
  return w.toLowerCase();
}
// "CITACION REALIZADA" → "Citación realizada"; "enTramite" → "En trámite"; el texto ya mixto no se toca.
function wfNice(s){
  s=String(s??'').replace(/([a-záéíóúñ])([A-ZÁÉÍÓÚÑ])/g,'$1 $2').trim();
  const letters=s.replace(/[^A-Za-zÁÉÍÓÚÑáéíóúñ]/g,'');
  const upper=letters.replace(/[^A-ZÁÉÍÓÚÑ]/g,'').length;
  const mixed = letters.length && upper/letters.length<0.6 && !/^[a-záéíóúñ]+ [A-ZÁÉÍÓÚÑ]/.test(s);
  if(!letters.length || mixed) return s;
  const out=s.replace(/[A-Za-zÁÉÍÓÚÑáéíóúñ]+/g, wfWord);
  return out.replace(/[A-Za-zÁÉÍÓÚÑáéíóúñ]/, ch=>ch.toUpperCase());
}
// Suaviza mayúsculas sostenidas dentro de un texto largo (p. ej. el dictamen del razonador).
function wfSoften(t){
  return String(t||'').replace(/\b[A-ZÁÉÍÓÚÑ]{3,}\b/g, w=>WF_SIGLAS.has(w)?w:w.toLowerCase())
    .replace(/(^|[.!?]\s+)([a-záéíóúñ])/g,(m,a,b)=>a+b.toUpperCase());
}
const WF_MESES=['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
function wfFecha(iso){
  const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso||''));
  return m ? `${+m[3]} ${WF_MESES[+m[2]-1]} ${m[1]}` : '';
}
const WF_VEREDICTO={ CUMPLE:'A tiempo', ALERTA:'Retraso leve', INCUMPLE:'Fuera de plazo', NO_EVALUABLE:'No evaluable' };

function wfOpenActivity(nodeId){
  const causa=wfState.causa; if(!causa) return;
  const ps=(causa.actsByNode||{})[nodeId]||[];
  if(!ps.length) return;
  const node=(wfState.data.nodes||[]).find(x=>x.id===nodeId)||{};
  const modal=document.getElementById('wf-modal'), body=document.getElementById('wf-modal-body'),
        title=document.getElementById('wf-modal-title'), sub=document.getElementById('wf-modal-sub');
  if(!modal) return;
  // campos del expediente (Login no llega: la capa anticorrupción lo elimina)
  const FIELDS=[
    ['FechaProvidencia','Fecha y hora'],['TipoProvidencia','Tipo de providencia'],['NombreProvidencia','Nombre'],
    ['Estado','Estado'],['IdProvidencia','Id providencia'],['IdTipoActividad','Tipo actividad'],
    ['FechaSistema','Fecha sistema'],['UltimaModificacion','Última modificación'],['Visible','Visible']
  ];
  title.textContent = wfNice(node.label || ps[0].NombreProvidencia || 'Actividad');
  sub.textContent = wfNice(causa.label||('Causa '+(causa.juicio||''))) + (ps.length>1?` · ${ps.length} ocurrencias`:'');

  const resultados=(wfState.salud&&wfState.salud.resultados)||[];
  const porRegla={}; resultados.forEach(r=>{ porRegla[r.regla]=r; });
  const mostradas=new Set();
  const stage=(wfState.data.stages||[]).find(s=>s.id===node.stage);

  let html = ps.map((p,i)=>{
    const rows=FIELDS.filter(([k])=>p[k]!=null && p[k]!=='').map(([k,lbl])=>
      `<dt>${wfEsc(lbl)}</dt><dd title="${wfEsc(p[k])}">${wfEsc(p[k])}</dd>`).join('');
    const uid=`${p.seq}-${i}`;
    const analisis=`
      <details>
        <summary>Analizar el documento con IA</summary>
        <div class="wfx-more__body">
          <p class="wf-muted">Suba el documento del juzgador (PDF o TXT) para verificar su contenido.</p>
          <div class="wf-analysis__controls" style="grid-template-columns:minmax(0,1fr) auto">
            <input type="file" id="wf-mod-file-${uid}" accept=".pdf,.txt">
            <button class="vis-ctrl-btn" onclick="wfModalAnalizar('${uid}')">Analizar</button>
          </div>
          <div id="wf-mod-status-${uid}" class="wf-status" aria-live="polite"></div>
          <div id="wf-mod-result-${uid}" class="wf-result wf-callout"></div>
          <div id="wf-mod-hallazgos-${uid}" class="wf-findings"></div>
        </div>
      </details>`;
    const datos=`<details><summary>Datos del expediente</summary>
        <div class="wfx-more__body"><dl class="wf-kv wf-kv--wrap">${rows}</dl></div></details>`;
    return wfExplicacionHtml(p, stage, porRegla, mostradas, datos, analisis);
  }).join('');

  // dictámenes de este nodo que no quedaron dentro de un plazo (p. ej. sin explicación disponible)
  const resto=resultados.filter(r=>r.nodeId===nodeId && !mostradas.has(r.regla));
  html += resto.map(r=>{
    const c=SALUD_COL[r.estado]||'#64748b';
    return `<div class="wf-callout" style="--accent:${c}">
        <b style="color:${c}">${wfEsc(WF_VEREDICTO[r.estado]||r.estado)}</b> · ${wfEsc(r.nombre||'')} <span class="wf-muted">${wfEsc(r.articulo)} COGEP</span>
        <div class="wf-muted" style="margin-top:6px">${wfEsc(wfSoften(r.dictamen||''))}</div>
      </div>`;
  }).join('');
  body.innerHTML = html;
  body.scrollTop = 0;
  const box=modal.querySelector('.wf-modal__box'); if(box) box.scrollTop=0;
  modal.style.display='flex';
}
function wfCloseActivity(){ const m=document.getElementById('wf-modal'); if(m) m.style.display='none'; }

// Explicación de una actuación: ¿qué es?, ¿por qué se hizo?, ¿cuándo?, plazos.
function wfExplicacionHtml(p, stage, porRegla, mostradas, datos, analisis){
  const ex=p.explicacion;
  if(!ex){   // backend sin explicación: se muestran los datos tal cual
    return `<article class="wfx"><div class="wfx-meta"><span class="wfx-step">Paso ${wfEsc(p.seq)}</span></div>
      <div class="wfx-more">${datos.replace('<details>','<details open>')}${analisis}</div></article>`;
  }
  const a=ex.acto, reg=ex.registro||{}, c=ex.cronologia||{}, pq=ex.porque||{};

  // ── Qué es ──
  const titulo = a ? a.nombre : 'Actuación de trámite';
  const registrado=[`Registrado como «${wfNice(reg.nombre)}»`, wfNice(reg.tipo), wfNice(reg.estado)].filter(Boolean).join(' · ');
  const chips=[];
  if(a && a.articulo) chips.push(`<span class="wfx-chip wfx-chip--law">§ ${wfEsc(a.articulo)}${/COFJ|CRE/.test(a.articulo)?'':' COGEP'}</span>`);
  if(a && a.sujeto) chips.push(`<span class="wfx-chip" title="${wfEsc(a.rol)}">${wfEsc(a.sujeto)}</span>`);
  const etapa=(ex.etapas&&ex.etapas.length)?ex.etapas.join(' / '):(stage?stage.label:'');
  if(etapa) chips.push(`<span class="wfx-chip">${wfEsc(wfNice(etapa))}</span>`);

  // ── Por qué ──
  let porque;
  if(!a){
    porque=`<p class="wfx-lead">Es una actuación de trámite: no corresponde a un acto procesal del COGEP, por eso no tiene un artículo específico que la respalde ni plazos asociados.</p>`;
  } else {
    const o=pq.origen;
    const lead = o
      ? `<p class="wfx-lead">Sigue a <b>${wfEsc(o.acto)}</b>${o.paso?` (paso ${wfEsc(o.paso)}, ${wfEsc(wfFecha(o.fecha))})`:` (${wfEsc(wfFecha(o.fecha))})`}: desde ese acto corre un plazo de ${wfEsc(o.termino_dias)} días hábiles para realizarlo.</p>`
      : '';
    const f=pq.fundamento;
    let cita='';
    if(f && f.cita){
      const rel=(f.relacionados||[]).length;
      cita=`<blockquote class="wfx-quote">
          <div class="wfx-quote__ref">${wfEsc(f.articulo)} COGEP${f.titulo?` · ${wfEsc(f.titulo)}`:''}</div>
          <p>«${wfEsc(f.cita)}»</p>
          ${f.texto && f.texto.length>f.cita.length+5 ? `<details><summary>Leer artículo completo</summary><p class="wfx-quote__full">${wfEsc(f.texto)}</p></details>`:''}
          <small>Texto oficial del COGEP${f.pagina?`, pág. ${wfEsc(f.pagina)}`:''}${rel?` · relacionados: ${wfEsc(f.relacionados.slice(0,4).join(', '))}${rel>4?` y ${rel-4} más`:''}`:''}</small>
        </blockquote>`;
    } else if(f){
      cita=`<blockquote class="wfx-quote"><div class="wfx-quote__ref">${wfEsc(f.referencia)}</div><small>${wfEsc(f.nota||'')}</small></blockquote>`;
    }
    porque = lead + cita || `<p class="wfx-lead">Respaldo: ${wfEsc(a.articulo)} COGEP.</p>`;
  }

  // ── Cuándo ──
  const punto=(v, cls, etiqueta)=> v
    ? `<li class="wfx-time__item ${cls}"><span class="wfx-dot"></span><b title="${wfEsc(wfNice(v.nombre))}">${wfEsc(v.acto||wfNice(v.nombre))}</b><small>${etiqueta} · ${wfEsc(wfFecha(v.fecha))}</small></li>`
    : `<li class="wfx-time__item is-empty ${cls}"><span class="wfx-dot"></span><small>${etiqueta==='Antes'?'Inicio de la causa':'Último paso registrado'}</small></li>`;
  const salto=v=>`<li class="wfx-time__gap" aria-hidden="true"><span>${v&&v.dias_habiles!=null?`+${v.dias_habiles} días`:''}</span></li>`;
  const tiempo=`<ol class="wfx-time">
      ${punto(c.anterior,'','Antes')}${salto(c.anterior)}
      <li class="wfx-time__item is-current"><span class="wfx-dot"></span><b>Este paso</b><small>${wfEsc(wfFecha(reg.fecha))}</small></li>
      ${salto(c.siguiente)}${punto(c.siguiente,'','Después')}
    </ol>
    <p class="wfx-hint">En días hábiles${c.dias_habiles_desde_inicio?` · ${wfEsc(c.dias_habiles_desde_inicio)} desde el inicio de la causa`:''}</p>`;

  // ── Plazos ──
  const plazos=(ex.terminos||[]).map(t=>{
    const r=porRegla[t.regla];
    const pie=[t.rol==='abre'?`Para «${t.acto_relacionado}»`:`Desde «${t.acto_relacionado}»`, t.articulo, t.indicador && !/indicador/i.test(t.nombre)?'indicador de gestión':''].filter(Boolean).join(' · ');
    if(t.rol==='cierra' && t.evaluado_en_paso!=null)
      return `<div class="wfx-note">${wfEsc(t.nombre)}: se mide en la primera ocurrencia de este acto (paso ${wfEsc(t.evaluado_en_paso)}).</div>`;
    if(t.rol==='cierra' && !t.evaluable)
      return `<div class="wfx-note">${wfEsc(t.nombre)}: no evaluable, porque no consta «${wfEsc(t.acto_relacionado)}» en el expediente.</div>`;
    if(t.rol==='abre' && t.dias_habiles_hasta_acto==null)
      return `<div class="wfx-note">Abre ${wfEsc(t.termino_dias)} días hábiles para «${wfEsc(t.acto_relacionado)}», que no consta después en el expediente.</div>`;
    const dias = t.rol==='abre' ? t.dias_habiles_hasta_acto : (r&&r.dias!=null?r.dias:null);
    const ok = r && r.estado && r.estado!=='NO_EVALUABLE';
    const col = ok ? (SALUD_COL[r.estado]||'var(--cyan)') : 'var(--cyan)';
    if(ok) mostradas.add(t.regla);
    const pct = dias!=null ? Math.min(100, Math.round(dias/Math.max(1,t.termino_dias)*100)) : 0;
    return `<div class="wfx-term" style="--c:${col}">
        <div class="wfx-term__head"><span>${wfEsc(t.nombre)}</span>${ok?`<span class="wfx-badge">${wfEsc(WF_VEREDICTO[r.estado]||r.estado)}</span>`:''}</div>
        ${dias!=null?`<div class="wfx-bar" role="img" aria-label="${wfEsc(dias)} de ${wfEsc(t.termino_dias)} días hábiles"><i style="width:${pct}%"></i></div>`:''}
        <div class="wfx-term__foot"><b>${dias!=null?`${wfEsc(dias)} de ${wfEsc(t.termino_dias)}`:wfEsc(t.termino_dias)} días hábiles</b> · ${wfEsc(pie)}</div>
        ${ok&&r.dictamen?`<details><summary>Ver dictamen del razonador</summary><p class="wfx-term__dict">${wfEsc(wfSoften(r.dictamen))}</p></details>`:''}
      </div>`;
  }).join('');

  const req=ex.requisitos||[];
  const requisitos = req.length ? `<details><summary>Qué debe contener este acto <span class="wfx-count">${req.length}</span></summary>
      <ul class="wfx-list wfx-more__body">${req.map(q=>`<li>${wfEsc(q.descripcion)}</li>`).join('')}</ul></details>` : '';

  return `<article class="wfx">
      <div class="wfx-hero">
        <div class="wfx-meta"><span class="wfx-step">Paso ${wfEsc(c.posicion)} de ${wfEsc(c.total)}</span><span>${wfEsc(wfFecha(reg.fecha))}</span></div>
        <h3 class="wfx-title">${wfEsc(titulo)}</h3>
        ${registrado?`<p class="wfx-sub">${wfEsc(registrado)}</p>`:''}
        ${chips.length?`<div class="wfx-chips">${chips.join('')}</div>`:''}
      </div>
      <section class="wfx-block"><h4 class="wfx-label">¿Por qué se hizo?</h4>${porque}</section>
      <section class="wfx-block"><h4 class="wfx-label">En la línea de tiempo</h4>${tiempo}</section>
      ${plazos?`<section class="wfx-block"><h4 class="wfx-label">Plazos</h4>${plazos}</section>`:''}
      <div class="wfx-more">${requisitos}${datos}${analisis}</div>
      <p class="wfx-foot">${wfEsc(ex.alcance||'')}</p>
    </article>`;
}

// pan + wheel zoom (bound once)
(function wfInitPan(){
  function bind(){
    const wrap=document.getElementById('wf-canvas-wrap');
    if(!wrap){ return setTimeout(bind,300); }
    wrap.addEventListener('mousedown',e=>{
      // la ventana de actividad vive dentro del lienzo: no debe arrastrar el diagrama
      if(e.target.closest('.wf-node, #wf-modal')) return;
      wfState.drag={x:e.clientX,y:e.clientY,tx:wfState.tx,ty:wfState.ty};
      wrap.style.cursor='grabbing';
    });
    window.addEventListener('mousemove',e=>{
      if(!wfState.drag) return;
      wfState.tx=wfState.drag.tx+(e.clientX-wfState.drag.x);
      wfState.ty=wfState.drag.ty+(e.clientY-wfState.drag.y);
      wfApplyTransform();
    });
    window.addEventListener('mouseup',()=>{ if(wfState.drag){ wfState.drag=null; wrap.style.cursor='grab'; } });
    wrap.addEventListener('wheel',e=>{
      // dentro de la ventana de actividad la rueda desplaza su contenido, no hace zoom
      if(e.target.closest('#wf-modal')) return;
      e.preventDefault();
      const r=wrap.getBoundingClientRect();
      wfZoomAt(e.deltaY<0?1.12:0.89, e.clientX-r.left, e.clientY-r.top);
    },{passive:false});
  }
  bind();
})();

// ── Causa / Expediente overlay (highlight a case path over the flow) ──
function wfPopulateCausas(list){
  const sel=document.getElementById('wf-causa'); if(!sel) return;
  const files=(list&&list.files)||[];
  sel.innerHTML='<option value="">— Seleccione una causa asignada —</option>'+
    files.map(f=>`<option value="${f.file}">${wfEsc(f.label||f.file)}</option>`).join('');
}

function wfRerenderKeepView(){
  if(!wfState.data) return;
  const s={scale:wfState.scale,tx:wfState.tx,ty:wfState.ty};
  renderWorkflow(wfState.data);
  wfState.scale=s.scale; wfState.tx=s.tx; wfState.ty=s.ty; wfApplyTransform();
}

async function wfLoadCausa(file){
  const info=document.getElementById('wf-causa-info');
  if(!file){
    wfState.highlight=null; wfState.causa=null; wfState.salud=null;
    ['wf-salud-panel','wf-tech-strip','pilot-panel','hx-panel'].forEach(id=>{ const e=document.getElementById(id); if(e) e.style.display='none'; });
    if(info) info.textContent=''; wfRerenderKeepView(); return;
  }
  try{
    const r=await fetch('/api/expediente?file='+encodeURIComponent(file)+'&_='+Date.now());
    const d=await r.json();
    if(d.error){ if(info) info.textContent='No se pudo cargar la causa ('+d.error+').'; return; }
    const pasos=d.pasos||[];
    const ids=new Set((wfState.data&&wfState.data.nodes||[]).map(n=>n.id));
    const seqByNode={}, actsByNode={}, pasosSeq=[];
    pasos.forEach(p=>{
      if(p.nodeId && ids.has(p.nodeId)){
        (seqByNode[p.nodeId]=seqByNode[p.nodeId]||[]).push(p.seq);
        (actsByNode[p.nodeId]=actsByNode[p.nodeId]||[]).push(p);
        pasosSeq.push({seq:p.seq, nodeId:p.nodeId, nombre:p.NombreProvidencia||'', fecha:p.FechaProvidencia||''});
      }
    });
    wfState.highlight=new Set(Object.keys(seqByNode));
    wfState.causa={ juicio:d.juicio, file, label:d.label||'', seqByNode, actsByNode, pasosSeq, totalPasos:pasos.length };
    if(info) info.textContent = `● ${d.label||('Causa '+(d.juicio||''))} — ${wfState.highlight.size} actividades en el flujo · ${pasos.length} pasos · clic en un nodo resaltado para ver el detalle`;
    if(typeof wfChat!=='undefined' && wfChat.open) wfChatSync();

    // ── Razonador + Open Data + identidad (en paralelo) ──
    wfState.salud=null;
    try{
      const [rj, ro, rz] = await Promise.all([
        fetch('/api/cogep/juicio?file='+encodeURIComponent(file)+'&_='+Date.now()),
        fetch('/api/opendata?file='+encodeURIComponent(file)+'&_='+Date.now()),
        fetch('/api/security/context?_='+Date.now()),
      ]);
      const j=await rj.json(), o=await ro.json(), z=await rz.json();
      if(!j.error) wfState.salud=j;
      renderSaludPanel(j.error?null:j);
      renderTechStrip(j.error?null:j, o.error?null:o, file, z);
    }catch(e){ console.warn('razonador COGEP no disponible', e); }

    wfRerenderKeepView();
    if(typeof window.pilotOnCase==='function') window.pilotOnCase(file);
    if(typeof window.harnessOnCase==='function') window.harnessOnCase(file);
  }catch(e){ console.error('wfLoadCausa', e); if(info) info.textContent='Error cargando la causa.'; }
}

// ════════════════════════════════════════════════════════════════════
//  SALUD DEL JUICIO + TECNOLOGÍAS INTEGRADAS (módulo 06)
// ════════════════════════════════════════════════════════════════════

function renderSaludPanel(j){
  const panel=document.getElementById('wf-salud-panel');
  if(!panel) return;
  if(!j){ panel.style.display='none'; return; }
  panel.style.display='block';
  wfPopulateActos();
  const s=j.salud;
  const col = s==null ? '#64748b' : s>=90?'#10e98c': s>=60?'#ffc947':'#ff4d6d';
  const badge=document.getElementById('wf-salud-badge');
  if(badge){ badge.textContent = s==null?'Sin datos':('Salud '+s+'/100'); badge.style.color=col; }

  const ring=document.getElementById('wf-salud-ring');
  if(ring){
    const pct=(s==null?0:s)/100, R=52, C=2*Math.PI*R;
    ring.innerHTML=`
      <circle cx="65" cy="65" r="${R}" fill="none" stroke="${col}22" stroke-width="11"/>
      <circle cx="65" cy="65" r="${R}" fill="none" stroke="${col}" stroke-width="11" stroke-linecap="round"
              stroke-dasharray="${(C*pct).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 65 65)">
        <animate attributeName="stroke-dasharray" from="0 ${C.toFixed(1)}" to="${(C*pct).toFixed(1)} ${C.toFixed(1)}" dur="0.9s" fill="freeze"/>
      </circle>
      <text x="65" y="63" text-anchor="middle" font-family="'Plus Jakarta Sans',sans-serif" font-size="28" font-weight="700" fill="${col}">${s==null?'—':s}</text>
      <text x="65" y="84" text-anchor="middle" font-size="12" fill="currentColor" opacity=".7">de 100</text>`;
  }
  const proc=document.getElementById('wf-salud-proc');
  if(proc) proc.textContent = j.procedimiento ? `${j.procedimiento.nombre} · ${j.procedimiento.articulos}` : '';
  const res=document.getElementById('wf-salud-resumen');
  if(res){
    res.style.setProperty('--accent', col);
    res.innerHTML = `<b style="color:${col}">⚖ ${wfEsc(j.resumen||'')}</b>
      <small>${wfEsc(j.motor||'')} · Art. 73 COGEP: términos en días hábiles, descontando feriados y suspensiones registrados.</small>`;
  }
  const wrap=document.getElementById('wf-salud-reglas');
  if(wrap){
    wrap.innerHTML=(j.resultados||[]).map((r,i)=>{
      const c=SALUD_COL[r.estado]||'#64748b';
      const dias = r.dias==null?'':` · ${r.dias}/${r.termino_dias} días`;
      return `<button type="button" class="wf-rule" style="color:${c}" aria-expanded="false" aria-controls="salud-dict-${i}"
                onclick="const d=document.getElementById('salud-dict-${i}');const o=d.classList.toggle('is-open');this.setAttribute('aria-expanded',o)">
        <span class="wf-dot"></span>
        <span class="wf-rule__name">${wfEsc(r.nombre)} <small>(${wfEsc(r.articulo)})</small></span>
        <span class="wf-chip">${wfEsc(r.estado)}${r.exceso?` +${r.exceso}d`:''}${dias}</span>
      </button>
      <div id="salud-dict-${i}" class="wf-rule__detail" style="border-color:${c}">${wfEsc(r.dictamen||'')}</div>`;
    }).join('');
  }
}

function renderTechStrip(j, o, file, security){
  const strip=document.getElementById('wf-tech-strip');
  if(!strip) return;
  strip.style.display='grid';
  strip.dataset.file=file||'';

  // IA explicable
  const ai=document.getElementById('wf-tech-ai');
  if(ai){
    const n=(j&&j.resultados||[]).filter(r=>r.estado!=='NO_EVALUABLE').length;
    ai.innerHTML = j ? `
      <p>El razonador simbólico mapeó las actuaciones a la ontología COGEP y evaluó <b>${n}</b> término(s) legal(es).</p>
      <div class="wf-mini-stats">
        <div><b class="wf-ok">${wfEsc(j.cumple)}</b><span>Cumplen</span></div>
        <div><b class="wf-warn">${wfEsc(j.alertas)}</b><span>Alertas</span></div>
        <div><b class="wf-bad">${wfEsc(j.incumplimientos)}</b><span>Incumplen</span></div>
      </div>
      <p class="wf-muted">Cada dictamen cita su artículo: razonamiento explicable, sin caja negra.</p>`
      : '<p>Razonador no disponible para esta causa.</p>';
  }

  // Blockchain: se completa con la evidencia real del panel de evaluación integrada
  const bc=document.getElementById('wf-tech-bc');
  if(bc) bc.innerHTML = `<p>Las evaluaciones, documentos observados y revisiones se registran mediante lotes Merkle en <b>Hyperledger Fabric</b>. Los registros anteriores de Besu conservan su verificación.</p>
    <p class="wf-muted" id="wf-tech-bc-state">Evalúe la causa para generar y anclar su evidencia.</p>
    <div class="wf-buttons"><button class="vis-ctrl-btn" onclick="const p=document.getElementById('pilot-panel'); if(p) p.scrollIntoView({behavior:'smooth'})">↑ Ver evidencia y verificar</button></div>`;

  // Open Data
  const od=document.getElementById('wf-tech-od');
  if(od){
    od.innerHTML = o
      ? '<p>Vista <b>pseudonimizada y minimizada</b>: sin número real de causa, partes, funcionarios ni documentos. Su publicación requiere aprobación.</p>'
      : '<p>No disponible.</p>';
    const pre=document.getElementById('wf-od-preview');
    if(pre) pre.textContent = o ? JSON.stringify({'@id':o['@id'],'@type':o['@type'],'estadoProcesal':o['estadoProcesal'],'actuaciones':`${(o.actuaciones||[]).length} schema:Action`},null,2) : '';
  }

  // Zero Trust: identidad verificada por Keycloak
  const zs=(security&&security.zero_trust)||{};
  const zi=(security&&security.identity)||{};
  const mode=(zs.mode||'—').toUpperCase();
  const ztb=document.getElementById('wf-zt-badge');
  if(ztb){ ztb.textContent=mode; ztb.style.color=mode==='ENFORCE'?'var(--ok)':'var(--warn)'; }
  const zt=document.getElementById('wf-tech-zt');
  if(zt) zt.innerHTML = '<p>Cada solicitud se verifica (firma RS256, emisor, audiencia y expiración) y se autoriza por <b>rol</b> y por <b>causa asignada</b>.</p>';
  const ztc=document.getElementById('wf-zt-context');
  if(ztc){
    const rows=[['Usuario', zi.subject||'anónimo'], ['Roles', (zi.roles||[]).join(', ')||'—'],
                ['Identidad', zs.identity_provider||'Keycloak OIDC'], ['Correlación', (security&&security.correlation_id)||'—']];
    ztc.innerHTML = rows.map(([k,v])=>`<dt>${wfEsc(k)}</dt><dd title="${wfEsc(v)}">${wfEsc(v)}</dd>`).join('');
  }
}

function odOpen(fmt){
  const file=(wfState.causa&&wfState.causa.file)||document.getElementById('wf-tech-strip').dataset.file;
  if(!file) return;
  window.open('/api/opendata?file='+encodeURIComponent(file)+'&format='+fmt,'_blank');
}

// ── Análisis IA de actuación (tab 06): errores jurídicos del documento ──
async function wfPopulateActos(){
  const sel=document.getElementById('wf-acto-sel');
  if(!sel || sel.options.length>1) return;
  try{
    const kb=await (await fetch('/api/cogep/kb?_='+Date.now())).json();
    (kb.actos||[]).forEach(a=>{
      if(!(a.requisitos&&a.requisitos.length) && !a.keywords) return;
      const o=document.createElement('option');
      o.value=a.id; o.textContent=`${a.nombre} (${a.articulo})`;
      sel.appendChild(o);
    });
  }catch(e){ console.warn('wfPopulateActos', e); }
}

async function wfAnalizarActuacion(){
  const inp=document.getElementById('wf-pdf-input'), st=document.getElementById('wf-pdf-status');
  const res=document.getElementById('wf-pdf-result'), box=document.getElementById('wf-hallazgos');
  const acto=(document.getElementById('wf-acto-sel')||{}).value||'';
  if(!inp||!inp.files||!inp.files.length){ if(st) st.textContent='Seleccione primero el PDF/TXT de la actuación.'; return; }
  if(st) st.textContent='⏳ El agente está leyendo el documento y verificando los requisitos del COGEP…';
  if(res){ res.style.display='none'; }
  if(box){ box.style.display='none'; box.innerHTML=''; }
  try{
    const fd=new FormData();
    fd.append('file', inp.files[0]);
    fd.append('acto', acto);
    fd.append('expediente', (wfState.causa&&wfState.causa.file)||'');
    const r=await fetch('/api/cogep/analisis',{method:'POST',body:fd});
    const j=await r.json();
    if(st) st.textContent='';
    wfRenderAnalisis(j, res, box);
  }catch(e){
    if(st) st.textContent='';
    res.style.display='block'; res.style.borderColor='#ff4d6d';
    res.innerHTML='<span style="color:#ff4d6d">Error de red durante el análisis.</span>';
  }
}

// Render compartido del resultado de /api/cogep/analisis (banner + hallazgos)
function wfRenderAnalisis(j, res, box){
  if(!res) return;
  res.style.display='block';
  if(j.error){
    res.style.setProperty('--accent', 'var(--bad)');
    res.innerHTML=`<span class="wf-bad">${wfEsc(j.error)}</span>`;
    if(box){ box.style.display='none'; box.innerHTML=''; }
    return;
  }
  const col = j.errores>0 ? 'var(--bad)' : (j.advertencias>0 || j.estado === 'NO_EVALUABLE' ? 'var(--warn)' : 'var(--ok)');
  res.style.setProperty('--accent', col);
  res.innerHTML=`
    <div class="wf-result__head">
      <span class="wf-chip" style="color:${col}"><span class="wf-dot"></span>Cobertura de indicios ${j.conformidad == null ? 'no evaluable' : wfEsc(j.conformidad) + '%'}</span>
      <span class="wf-bad">${wfEsc(j.errores)} error(es)</span>
      <span class="wf-warn">${wfEsc(j.advertencias)} advertencia(s)</span>
      <span class="wf-ok">${wfEsc(j.cumplidos)} indicio(s) localizado(s)</span>
      <span class="wf-muted">${wfEsc(j.acto?j.acto.nombre:'')} ${j.acto&&j.acto.articulo?'('+wfEsc(j.acto.articulo)+')':''}</span>
    </div>
    <div>${wfEsc(j.dictamen||'')}</div>
    <small>${j.causa_documento?`Causa en el documento: ${wfEsc(j.causa_documento)} · `:''}Fechas: ${wfEsc((j.fechas||[]).join(' · ')||'—')} · ${wfEsc(j.motor||'')}</small>`;
  if(!box) return;
  const ICO={ERROR:'✖',ADVERTENCIA:'⚠',CUMPLE:'✔'};
  box.style.display='flex';
  box.innerHTML=(j.hallazgos||[]).map(h=>{
    const c=SALUD_COL[h.tipo==='ERROR'?'INCUMPLE':h.tipo==='ADVERTENCIA'?'ALERTA':'CUMPLE'];
    return `<div class="wf-finding" style="color:${c}">
      <span style="font-weight:700;font-size:18px;line-height:1">${ICO[h.tipo]||'•'}</span>
      <div style="min-width:0">
        <div class="wf-finding__title"><span style="color:${c}">${wfEsc(h.tipo)}</span> · ${wfEsc(h.requisito||'')}
          <span class="wf-muted"> — ${wfEsc(h.articulo||'')} COGEP</span></div>
        <p>${wfEsc(h.detalle||'')}</p>
        ${h.evidencia?`<p><em>Evidencia${h.fact ? ' · página ' + wfEsc(h.fact.page) + ' · ' + (h.fact.literal_verified ? 'verificada' : 'no verificada') : ''}: ${wfEsc(h.evidencia)}</em></p>`:''}
        ${h.recomendacion?`<p style="color:${c}">→ ${wfEsc(h.recomendacion)}</p>`:''}
      </div>
    </div>`;
  }).join('');
}

// Análisis IA dentro del modal de actividad (misma funcionalidad que la parte inferior)
async function wfModalAnalizar(uid){
  const inp=document.getElementById('wf-mod-file-'+uid), st=document.getElementById('wf-mod-status-'+uid);
  const res=document.getElementById('wf-mod-result-'+uid), box=document.getElementById('wf-mod-hallazgos-'+uid);
  if(!inp||!inp.files||!inp.files.length){ if(st) st.textContent='Seleccione el PDF/TXT de la actuación.'; return; }
  if(st) st.textContent='⏳ El agente está leyendo el documento y verificando los requisitos del COGEP…';
  if(res) res.style.display='none';
  if(box){ box.style.display='none'; box.innerHTML=''; }
  try{
    const fd=new FormData();
    fd.append('file', inp.files[0]);
    fd.append('acto', '');
    fd.append('expediente', (wfState.causa&&wfState.causa.file)||'');
    const r=await fetch('/api/cogep/analisis',{method:'POST',body:fd});
    const j=await r.json();
    if(st) st.textContent='';
    wfRenderAnalisis(j, res, box);
  }catch(e){
    if(st) st.textContent='';
    if(res){ res.style.display='block'; res.style.borderColor='#ff4d6d'; res.innerHTML='<span style="color:#ff4d6d">Error de red durante el análisis.</span>'; }
  }
}

// ── Dictamen IA simple sobre PDF (tab 09) ──

// Aspecto y ritmo del foco que recorre la causa (botón "▶ Recorrido").
// Un único sitio donde ajustarlo si hay que retocar tamaño o velocidad.
const WF_TOKEN = {
  color: '#796cbf',      // morado del botón de menú del header (.menu-btn)
  r: 38.4,               // 19.2 × 2
  stroke: 7.2,           // 3.6 × 2
  font: 31.2,            // 15.6 × 2
  opacidad: 0.55,        // relleno del disco (antes 0.25) — foco más sólido
  desplazamiento: 1100,  // ms de la transición entre actividades (antes 550)
  pausa: 1700,           // ms que el foco permanece en cada actividad (antes 850)
};

let wfPlayTimer=null;
function wfPlay(){
  const c=wfState.causa, data=wfState.data;
  if(!c || !c.pasosSeq || !c.pasosSeq.length || !data){ return; }
  if(wfPlayTimer){ clearTimeout(wfPlayTimer); wfPlayTimer=null; }
  const svg=document.getElementById('wf-svg'); const root=document.getElementById('wf-root');
  if(!root) return;
  const old=document.getElementById('wf-token'); if(old) old.remove();
  const byId={}; data.nodes.forEach(n=>byId[n.id]=n);
  const seq=c.pasosSeq.filter(p=>byId[p.nodeId]);
  if(!seq.length) return;
  const g=document.createElementNS('http://www.w3.org/2000/svg','g');
  g.id='wf-token'; g.setAttribute('class','wf-token');
  // El foco toma el morado del botón de menú del header (.menu-btn en
  // dashboard.css: linear-gradient(155deg,#5d5294,#796cbf)) para que el
  // recorrido se lea como parte del mismo sistema visual.
  // Con el disco ya opaco al 55%, el número va en blanco: en morado sobre
  // morado no se leería. El dy se deriva de la tipografía para que quede
  // centrado sea cual sea el tamaño que se configure arriba.
  g.innerHTML=`<circle r="${WF_TOKEN.r}" fill="${WF_TOKEN.color}" fill-opacity="${WF_TOKEN.opacidad}"
                       stroke="${WF_TOKEN.color}" stroke-width="${WF_TOKEN.stroke}"/>
               <text id="wf-token-n" text-anchor="middle" dy="${(WF_TOKEN.font*0.35).toFixed(1)}"
                     font-family="'IBM Plex Mono',monospace"
                     font-size="${WF_TOKEN.font}" font-weight="700" fill="#ffffff">1</text>`;
  root.appendChild(g);
  const info=document.getElementById('wf-causa-info');
  let i=0;
  const step=()=>{
    if(i>=seq.length){ wfPlayTimer=setTimeout(()=>{const t=document.getElementById('wf-token'); if(t)t.remove();},1500); return; }
    const p=seq[i], n=byId[p.nodeId];
    const cx=n.x+n.w/2, cy=n.y+n.h/2;
    g.style.transition= i===0?'none':`transform ${WF_TOKEN.desplazamiento}ms ease-in-out`;
    g.style.transform=`translate(${cx}px,${cy}px)`;
    const t=g.querySelector('#wf-token-n'); if(t) t.textContent=p.seq;
    if(info) info.textContent=`▶ Paso ${p.seq}/${c.totalPasos} — ${p.nombre||''} · ${(p.fecha||'').slice(0,10)}`;
    i++; wfPlayTimer=setTimeout(step, WF_TOKEN.pausa);
  };
  step();
}

// ════════════════════════════════════════════════════════════════════
//  CHAT FLOTANTE COGEP — Q&A sobre la causa seleccionada
// ════════════════════════════════════════════════════════════════════
const wfChat = { open:false, min:false, greeted:false, lastFile:'' };

function wfChatEl(id){ return document.getElementById(id); }

function wfChatToggle(){
  const w=wfChatEl('wf-chat'); if(!w) return;
  wfChat.open=!wfChat.open;
  w.style.display = wfChat.open ? 'flex' : 'none';
  if(wfChat.open){
    if(wfChat.min) wfChatMin();           // restaurar si estaba minimizado
    wfChatSync();
    if(!wfChat.greeted){ wfChat.greeted=true; wfChatAsk('', true); }
    const inp=wfChatEl('wf-chat-input'); if(inp) setTimeout(()=>inp.focus(),80);
  }
}
function wfChatHide(){ wfChat.open=false; const w=wfChatEl('wf-chat'); if(w) w.style.display='none'; }
function wfChatMin(){
  const w=wfChatEl('wf-chat'); if(!w) return;
  wfChat.min=!wfChat.min;
  w.classList.toggle('minimized', wfChat.min);
  const b=wfChatEl('wf-chat-minbtn'); if(b) b.textContent=wfChat.min?'▢':'—';
}

function wfChatSync(){
  const sel=document.getElementById('wf-causa');
  const lbl=wfChatEl('wf-chat-causa');
  const file=sel?sel.value:'';
  if(lbl) lbl.textContent = file ? (sel.options[sel.selectedIndex].text||file) : '— sin causa seleccionada: elígela en el diagrama —';
  if(file && wfChat.lastFile && file!==wfChat.lastFile){
    wfChatPush('bot', '📁 Causa cambiada. Ahora respondo sobre: '+(sel.options[sel.selectedIndex].text||file));
  }
  wfChat.lastFile=file;
  return file;
}

function wfChatPush(who, text){
  const box=wfChatEl('wf-chat-msgs'); if(!box) return;
  const d=document.createElement('div');
  d.className='wf-chat-bub '+who;
  d.textContent=text;
  box.appendChild(d);
  box.scrollTop=box.scrollHeight;
}

function wfChatChips(list){
  const c=wfChatEl('wf-chat-chips'); if(!c) return;
  c.innerHTML=(list||[]).map(s=>`<span class="wf-chat-chip" onclick="wfChatAskChip(this)">${wfEsc(s)}</span>`).join('');
}
function wfChatAskChip(el){ const inp=wfChatEl('wf-chat-input'); if(inp) inp.value=el.textContent; wfChatSend(); }

function wfChatSend(){
  const inp=wfChatEl('wf-chat-input'); if(!inp) return;
  const q=inp.value.trim(); if(!q) return;
  inp.value='';
  wfChatPush('user', q);
  wfChatAsk(q, false);
}

async function wfChatAsk(question, silentUser){
  const file=wfChatSync();
  const box=wfChatEl('wf-chat-msgs');
  const typing=document.createElement('div');
  typing.className='wf-chat-bub bot'; typing.textContent='⏳ razonando sobre la ontología COGEP…';
  if(box){ box.appendChild(typing); box.scrollTop=box.scrollHeight; }
  try{
    const r=await fetch('/api/cogep/chat',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({file, question})});
    const j=await r.json();
    typing.remove();
    wfChatPush('bot', j.answer||'Sin respuesta.');
    wfChatChips(j.sugerencias||[]);
  }catch(e){
    typing.remove();
    wfChatPush('bot','Error de conexión con el razonador. ¿Está corriendo el backend?');
  }
}

// ════════════════════════════════════════════════════════════════════
//  TAB 09 — ONTOLOGÍA COGEP (vis-network) + RAZONADOR
// ════════════════════════════════════════════════════════════════════

// ── Carga inicial de esta página (equivalente al bloque "Tab 06:
//    Workflow" de reloadAll() en dashboard.html) ────────────────────
window.pageBoot = function () {
  runBoot([
    { id: 's1', label: 'Leyendo flujo procesal BPMN…' },
    { id: 's2', label: 'Leyendo expedientes y procesos…' },
    { id: 's3', label: 'Actualizando interfaz…' },
  ], async () => {
    step('s1', 'active');
    const [wf, wfList, exp] = await Promise.all([
      fetch('/api/workflow?_=' + Date.now()).then(r => r.json()),
      fetch('/api/workflow-files?_=' + Date.now()).then(r => r.json()),
      fetch('/api/expedientes?_=' + Date.now()).then(r => r.json()),
    ]);
    step('s1', 'done'); step('s2', 'active');
    wfPopulateFiles(wfList, wf && wf.file);
    wfPopulateCausas(exp);
    step('s2', 'done'); step('s3', 'active');
    if (wf && !wf.error) wfApplyData(wf);
    step('s3', 'done');
  });
};

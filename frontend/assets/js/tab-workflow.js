// ═══════════════════════════════════════════════════════════════════
//  tab-workflow.js — Página Workflow (06): flujo procesal BPMN + chat
//  COGEP flotante. Requiere core.js. Extraído/adaptado de dashboard.html.
// ═══════════════════════════════════════════════════════════════════

const WF_PALETTE = ['#00e5ff','#a855f7','#10e98c','#ffc947','#ff4d6d','#6366f1','#2dd4bf','#f472b6'];
let wfState = { scale:1, tx:0, ty:0, data:null, drag:null, salud:null,
                show:{ lanes:true, labels:true, notes:true },
                highlight:null,     // Set of node ids traversed by the selected causa
                causa:null,         // { juicio, label, seqByNode, actsByNode, totalPasos, walk, walkI, avance }
                anim:null,          // animación de la vista en curso (requestAnimationFrame)
                walkId:null,        // actividad de la actuación elegida con ◀ ▶
                flash:null,         // actividades resaltadas un momento por «Ver» (Set)
                max:false };        // diagrama ampliado a toda la pantalla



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
  // Tinta de lo ya realizado: negro en el tema claro; en el oscuro, casi blanco (el negro no se vería).
  const INK = isDark ? '#f1f5f9' : '#000', INK_ON = isDark ? '#0a0f1d' : '#fff';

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
    // Cuadrícula inferior: actividades sin etapa. Pueden ocurrir en cualquier etapa y no la cambian.
    const gb = wfGridBox(wf);
    if(gb){
      const lbl='ACTIVIDADES DE APOYO · NO CAMBIAN DE ETAPA', pw=Math.min(gb.w*0.9, 700);
      lanes += `<g class="wf-grid-band">
        <rect x="${gb.x}" y="${gb.y}" width="${gb.w}" height="${gb.h}" rx="18"
              fill="${C.t2}" fill-opacity="0.04" stroke="${C.t2}" stroke-opacity="0.6" stroke-width="3" stroke-dasharray="4 9"/>
        <rect x="${gb.x+gb.w/2-pw/2}" y="${gb.y-20}" width="${pw}" height="40" rx="8" fill="${C.pill}" stroke="${C.t2}" stroke-opacity="0.6"/>
        <text x="${gb.x+gb.w/2}" y="${gb.y+9}" text-anchor="middle" font-family="${FUI}" font-size="26" font-weight="700" fill="${C.t2}">${lbl}</text>
      </g>`;
    }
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
    const eStroke = onPath ? INK : C.edge;
    const eW = onPath ? 3.4 : 2.2;
    edges += `<path d="${d}" fill="none" stroke="${eStroke}" stroke-width="${eW}" marker-end="url(#wf-arrow${onPath?'-hl':''})"/>`;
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
  const hxOn = typeof hxActive==='function' && hxActive();   // IA explicable: punto de decisión
  const seqByNode = hxOn ? hxSeqByNode() : ((wfState.causa&&wfState.causa.seqByNode) || {});
  // Número de paso: píldora de tinta; las actuaciones aceptadas en la ruta de Continuar, solo contorneadas.
  const seqBadge = (n, hyp)=>{
    if(!hlActive || !HL.has(n.id)) return '';
    const arr=seqByNode[n.id]||[];
    if(!arr.length) return '';
    const txt = arr.length<=3 ? arr.join('·') : (arr[0]+'…'+arr[arr.length-1]);
    const w = 18 + txt.length*8.5;
    return `<g>
      <rect x="${(n.x-8).toFixed(1)}" y="${(n.y-12).toFixed(1)}" width="${w.toFixed(1)}" height="24" rx="12" fill="${hyp?C.pill:INK}" stroke="${INK}" stroke-width="2"/>
      <text x="${(n.x-8+w/2).toFixed(1)}" y="${(n.y+4).toFixed(1)}" text-anchor="middle" font-family="${FMONO}" font-size="13" font-weight="700" fill="${hyp?INK:INK_ON}">${wfEsc(txt)}</text>
    </g>`;
  };
  // Actividad repetida: «×8» en la esquina inferior derecha.
  const repBadge = (n)=>{
    if(!hlActive || !HL.has(n.id)) return '';
    const k=(seqByNode[n.id]||[]).length;
    if(k<2) return '';
    const txt='×'+k, w=18+txt.length*9, x=n.x+n.w-w+10, y=n.y+n.h-12;
    return `<g><title>Se repitió ${k} veces</title>
      <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w}" height="26" rx="13" fill="${C.pill}" stroke="${INK}" stroke-width="2.5"/>
      <text x="${(x+w/2).toFixed(1)}" y="${(y+18).toFixed(1)}" text-anchor="middle" font-family="${FMONO}" font-size="15" font-weight="700" fill="${INK}">${txt}</text>
    </g>`;
  };
  // ── Alertas COGEP por nodo (razonador): anillo pulsante + etiqueta ──
  const nodeAlerts = (wfState.salud && wfState.salud.node_alerts) || {};
  const alertBadge = (n)=>{
    const al = nodeAlerts[n.id];
    if(!al || (hxOn && !(HL && HL.has(n.id)))) return '';   // no revelar actuaciones ocultas por el corte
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

  // Lo ya realizado: borde de tinta y número de paso. El resto se ve normal (sin atenuar ni
  // colores de recomendación); la actividad elegible solo cambia el cursor y se resalta al pasar.
  wf.nodes.forEach(n=>{
    const hit = hlActive && HL.has(n.id);
    const pick = hxOn && typeof hxPick==='function' ? hxPick(n.id) : null;
    const cls = `wf-node${hit?' wf-hit':''}${pick && pick.grupo!=='transversal'?' hx-pick':''}`;
    if(n.kind==='event'){
      const isStart = (n.eventType||'').toLowerCase()==='start';
      const col = isStart? GREEN:ROSE;
      const cx=n.x+n.w/2, cy=n.y+n.h/2, r=Math.min(n.w,n.h)/2;
      // Con la IA activa el FIN siempre se puede abrir: redacta el cierre o explica qué falta.
      const endHx = hxOn && !isStart;
      nodes += `<g class="${cls}" data-id="${n.id}"${endHx?' style="cursor:pointer"':''}>
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="${hit?INK:col}" fill-opacity="${hit?0.10:0.16}"
                stroke="${hit?INK:col}" stroke-width="${hit?6:(isStart?3:4)}"/>
        <text x="${cx}" y="${cy+5}" text-anchor="middle" font-family="${FUI}"
              font-size="15" font-weight="700" fill="${hit?INK:col}">${isStart?'INICIO':'FIN'}</text>
        ${seqBadge(n, false)}
        ${alertBadge(n)}
      </g>`;
    } else {
      const hyp = hit && hxOn && hxIsHyp(n.id);       // solo actuaciones aceptadas en la ruta de Continuar
      const col = stageColor[n.stage] || CYAN;
      const lines = wfWrap(n.label, 20, 4);
      const lh=17;
      const startY = n.y + n.h/2 - ((lines.length-1)*lh)/2;
      const tspans = lines.map((ln,i)=>
        `<text x="${n.x+n.w/2}" y="${(startY+i*lh+5).toFixed(1)}" text-anchor="middle"
               font-family="${FUI}" font-size="15" font-weight="${hit?700:400}" fill="${hit?INK:C.t1}">${wfEsc(ln)}</text>`).join('');
      nodes += `<g class="${cls}" data-id="${n.id}" style="cursor:pointer">
        <rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="12"
              fill="${hit?INK:C.node}" fill-opacity="${hit?0.06:1}" stroke="${hit?INK:col}" stroke-width="${hit?5:2.5}"${hyp?' stroke-dasharray="14 6"':''}/>
        <rect x="${n.x}" y="${n.y}" width="6" height="${n.h}" rx="3" fill="${hit?INK:col}"/>
        ${tspans}
        ${seqBadge(n, hyp)}
        ${repBadge(n)}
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
        <path d="M 0 1 L 9 5 L 0 9 z" fill="${INK}"/>
      </marker>
    </defs>
    <g id="wf-root">
      <g id="wf-lanes">${lanes}</g>
      <g id="wf-notes">${notes}</g>
      <g id="wf-edges">${edges}</g>
      <g id="wf-nodes">${nodes}</g>
      <g id="wf-marks"></g>
    </g>`;

  // legend
  const leg=document.getElementById('wf-legend');
  if(leg){
    let h = '';
    (wf.stages||[]).forEach(g=>{
      const c=stageColor[g.id];
      h+=`<span><span class="wf-legend__swatch" style="background:${c}"></span>${wfEsc(g.numero||'')} ${wfEsc((g.label||'').replace(/^[\d.]+\s*/,''))}</span>`;
    });
    leg.innerHTML=h;
  }

  wfBindNodeTips();
  wfMarks();
  wfApplyTransform();
}

// Recuadro de la cuadrícula de apoyo: actividades sin etapa (sin los eventos «NO APLICA»).
function wfGridBox(wf){
  const ns=(wf.nodes||[]).filter(n=>n.kind!=='event' && !n.stage && !/^\s*NO APLICA/i.test(n.label||''));
  if(!ns.length) return null;
  const x0=Math.min(...ns.map(n=>n.x)), y0=Math.min(...ns.map(n=>n.y));
  const x1=Math.max(...ns.map(n=>n.x+n.w)), y1=Math.max(...ns.map(n=>n.y+n.h));
  return { x:x0-24, y:y0-36, w:(x1-x0)+48, h:(y1-y0)+60 };
}

// Marcas sobre el diagrama, sin volver a dibujarlo: la actuación elegida con ◀ ▶ y las resaltadas por «Ver».
function wfMarks(){
  const g=document.getElementById('wf-marks'), wf=wfState.data;
  if(!g || !wf) return;
  const byId={}; (wf.nodes||[]).forEach(n=>{ byId[n.id]=n; });
  let h='';
  (wfState.flash ? [...wfState.flash] : []).forEach(id=>{
    const n=byId[id];
    if(n) h+=`<rect class="wf-mark wf-mark--flash" x="${n.x-12}" y="${n.y-12}" width="${n.w+24}" height="${n.h+24}" rx="18"/>`;
  });
  const w=byId[wfState.walkId];
  if(w) h+=`<rect class="wf-mark wf-mark--walk" x="${w.x-16}" y="${w.y-16}" width="${w.w+32}" height="${w.h+32}" rx="20"/>`;
  g.innerHTML=h;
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
  wfState.highlight=null; wfState.causa=null; wfState.walkId=null; wfState.flash=null;
  if(typeof hxReset==='function') hxReset();
  const csel=document.getElementById('wf-causa'); if(csel) csel.value='';
  setTxt('wf-causa-info','');
  wfAvance(null); wfPaintWalk();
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

// ── Vista del diagrama: encuadres animados y límites para no perder el flujo ──
// Escala mínima con letra legible: el texto de las actividades mide 15 unidades (15 × 0,72 ≈ 11 px).
const WF_READ = 0.72, WF_MAX_SCALE = 2.4, WF_FIT_PAD = 24;
const wfReduceMotion = ()=> !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
function wfCanvasSize(){
  const w=document.getElementById('wf-canvas-wrap');
  return w && w.clientWidth ? { cw:w.clientWidth, ch:w.clientHeight } : null;
}
function wfNodeById(id){ return ((wfState.data&&wfState.data.nodes)||[]).find(n=>n.id===id) || null; }
// Vista centrada en el punto (cx, cy) del diagrama, a la escala sc.
function wfViewAt(cx, cy, sc){
  const s=wfCanvasSize(); if(!s) return null;
  return { scale:sc, tx:s.cw/2-cx*sc, ty:s.ch/2-cy*sc };
}
// Vista que encuadra un rectángulo del diagrama {x0,y0,x1,y1} con un margen.
function wfViewBox(b, pad){
  const s=wfCanvasSize(); if(!s) return null;
  const sc=Math.min(s.cw/((b.x1-b.x0)+pad*2), s.ch/((b.y1-b.y0)+pad*2));
  return wfViewAt((b.x0+b.x1)/2, (b.y0+b.y1)/2, sc);
}
// Zona libre del lienzo: sin la barra «paso a paso» de abajo (medida del DOM). Los demás controles
// están fuera del lienzo, en la barra de arriba.
function wfSafe(){
  const w=document.getElementById('wf-canvas-wrap'), s=wfCanvasSize(); if(!w || !s) return null;
  const r0=w.getBoundingClientRect();
  const t=12; let b=12;
  const walk=document.getElementById('wf-walk');
  if(walk && !walk.hidden){ const r=walk.getBoundingClientRect(); if(r.height) b=Math.max(b, r0.bottom-r.top+8); }
  return { l:16, r:16, t, b, w:s.cw-32, h:Math.max(80, s.ch-t-b) };
}
// Como wfViewBox/wfViewAt, pero dentro de la zona libre.
function wfViewBoxSafe(b, pad){
  const z=wfSafe(); if(!z) return wfViewBox(b, pad);
  const sc=Math.min(z.w/((b.x1-b.x0)+pad*2), z.h/((b.y1-b.y0)+pad*2));
  return wfViewAtSafe((b.x0+b.x1)/2, (b.y0+b.y1)/2, sc);
}
function wfViewAtSafe(cx, cy, sc){
  const z=wfSafe(); if(!z) return wfViewAt(cx, cy, sc);
  return { scale:sc, tx:z.l+z.w/2-cx*sc, ty:z.t+z.h/2-cy*sc };
}
function wfAllBox(){ const b=wfState.data.bbox; return { x0:b.minX, y0:b.minY, x1:b.maxX, y1:b.maxY }; }
function wfNodesBox(ids){
  const ns=ids.map(wfNodeById).filter(Boolean);
  if(!ns.length) return null;
  return { x0:Math.min(...ns.map(n=>n.x)), y0:Math.min(...ns.map(n=>n.y)),
           x1:Math.max(...ns.map(n=>n.x+n.w)), y1:Math.max(...ns.map(n=>n.y+n.h)) };
}
// Límites: no se aleja más que «Ver todo» ni se acerca sin fin, y el flujo ocupa siempre al menos la mitad
// del lienzo a lo ancho y a lo alto (dentro del flujo se puede ir a cualquier parte).
function wfClampView(v){
  const s=wfCanvasSize(); if(!s || !wfState.data) return v;
  const fit=wfViewBox(wfAllBox(), WF_FIT_PAD);
  v.scale=Math.max(fit.scale*0.85, Math.min(WF_MAX_SCALE, v.scale));
  const b=wfAllBox();
  const keepX=Math.min(s.cw*0.5, (b.x1-b.x0)*v.scale), keepY=Math.min(s.ch*0.5, (b.y1-b.y0)*v.scale);
  const x0=b.x0*v.scale+v.tx, x1=b.x1*v.scale+v.tx, y0=b.y0*v.scale+v.ty, y1=b.y1*v.scale+v.ty;
  if(x1<keepX) v.tx+=keepX-x1; else if(x0>s.cw-keepX) v.tx-=x0-(s.cw-keepX);
  if(y1<keepY) v.ty+=keepY-y1; else if(y0>s.ch-keepY) v.ty-=y0-(s.ch-keepY);
  return v;
}
// Aplica una vista; con animación, la escala cambia de forma geométrica y el centro de forma lineal.
function wfSetView(v, ms){
  if(!v) return;
  v=wfClampView({ ...v });
  if(wfState.anim){ cancelAnimationFrame(wfState.anim); wfState.anim=null; }
  const s=wfCanvasSize();
  if(!ms || !s || wfReduceMotion()){ wfState.scale=v.scale; wfState.tx=v.tx; wfState.ty=v.ty; wfApplyTransform(); return; }
  const a={ scale:wfState.scale, cx:(s.cw/2-wfState.tx)/wfState.scale, cy:(s.ch/2-wfState.ty)/wfState.scale };
  const b={ scale:v.scale, cx:(s.cw/2-v.tx)/v.scale, cy:(s.ch/2-v.ty)/v.scale };
  const t0=performance.now(), ease=t=>(t<.5 ? 4*t*t*t : 1-Math.pow(-2*t+2,3)/2);
  const step=now=>{
    const t=Math.min(1,(now-t0)/ms), e=ease(t);
    const sc=a.scale*Math.pow(b.scale/a.scale, e), cx=a.cx+(b.cx-a.cx)*e, cy=a.cy+(b.cy-a.cy)*e;
    wfState.scale=sc; wfState.tx=s.cw/2-cx*sc; wfState.ty=s.ch/2-cy*sc; wfApplyTransform();
    wfState.anim = t<1 ? requestAnimationFrame(step) : null;
  };
  wfState.anim=requestAnimationFrame(step);
}

function wfFit(animate){
  if(!wfState.data || !wfCanvasSize()) return;
  wfSetView(wfViewBox(wfAllBox(), WF_FIT_PAD), animate ? 420 : 0);
}
function wfZoom(factor){
  const s=wfCanvasSize(); if(!s) return;
  const cx=(s.cw/2-wfState.tx)/wfState.scale, cy=(s.ch/2-wfState.ty)/wfState.scale;
  wfSetView(wfViewAt(cx, cy, wfState.scale*factor), 220);
}
function wfZoomAt(factor, px, py){
  const v={ scale:wfState.scale*factor };
  const fit=wfViewBox(wfAllBox(), WF_FIT_PAD);
  v.scale=Math.max(fit.scale*0.85, Math.min(WF_MAX_SCALE, v.scale));
  const k=v.scale/wfState.scale;
  v.tx=px-(px-wfState.tx)*k; v.ty=py-(py-wfState.ty)*k;
  wfSetView(v, 0);
}
// Encuadra actividades. Si para verlas todas la letra quedaría ilegible (minScale), se acerca a
// la indicada en «focus» (la actuación más reciente) y deja a su izquierda lo anterior del recorrido.
function wfFrameIds(ids, opts){
  opts=opts||{};
  const box=wfNodesBox(ids), z=wfSafe();
  if(!box || !z) return wfFit(true);
  let v=wfViewBoxSafe(box, 40);
  v.scale=Math.min(v.scale, opts.maxScale||1.05);
  if(opts.minScale && v.scale<opts.minScale){
    const sc=opts.minScale, f=wfNodeById(opts.focus);
    if(f){
      // Lo más centrado posible en el grupo, sin que la actividad enfocada salga de la zona libre (margen 30 px).
      const fx=f.x+f.w/2, fy=f.y+f.h/2;
      const hx=Math.max(0, z.w/2/sc-f.w/2-30/sc), hy=Math.max(0, z.h/2/sc-f.h/2-30/sc);
      const cx=Math.max(fx-hx, Math.min(fx+hx, fx-(z.w*0.18)/sc));
      const cy=Math.max(fy-hy, Math.min(fy+hy, (box.y0+box.y1)/2));
      v=wfViewAtSafe(cx, cy, sc);
    } else v=wfViewAtSafe((box.x0+box.x1)/2, (box.y0+box.y1)/2, sc);
  } else v=wfViewAtSafe((box.x0+box.x1)/2, (box.y0+box.y1)/2, v.scale);
  wfSetView(v, 520);
}
// «Recorrido»: las actividades de las etapas por las que pasó la causa, con letra legible.
function wfFocusRecorrido(){
  const c=wfState.causa;
  if(!c || !wfState.data) return wfFit(true);
  const ids=Object.keys(c.seqByNode||{}).filter(wfNodeById);
  if(!ids.length) return wfFit(true);
  const enEtapa=ids.filter(id=>wfNodeById(id).stage);
  const base=enEtapa.length ? enEtapa : ids;
  const ultimo=(c.walk||[]).slice().reverse().find(p=>base.includes(p.nodeId));
  wfFrameIds(base, { minScale:WF_READ, maxScale:1.05, focus:ultimo && ultimo.nodeId });
}
// Lleva la barra y el lienzo a la pantalla (bajo el encabezado fijo) antes de encuadrar desde la tarjeta.
function wfShowCanvas(){
  if(wfState.max) return;
  const w=document.getElementById('wf-stage')||document.getElementById('wf-canvas-wrap'); if(!w) return;
  const r=w.getBoundingClientRect(), head=(document.querySelector('header')||{}).offsetHeight||0;
  if(r.top<head || r.bottom>window.innerHeight+4)
    window.scrollTo({ top:window.scrollY+r.top-head-8, behavior:wfReduceMotion()?'auto':'smooth' });
}
// Resalta unas actividades unos segundos (contorno animado), sin atenuar el resto.
function wfFlash(ids){
  clearTimeout(wfState.flashTimer);
  wfState.flash=new Set(ids); wfMarks();
  wfState.flashTimer=setTimeout(()=>{ wfState.flash=null; wfMarks(); }, 4500);
}
// Diagrama a toda la pantalla, con su barra de controles (Esc para salir); conserva el punto que se estaba viendo.
function wfMax(force){
  const wrap=document.getElementById('wf-canvas-wrap'); if(!wrap) return;
  const stage=document.getElementById('wf-stage')||wrap;
  const on = typeof force==='boolean' ? force : !wfState.max;
  if(on===wfState.max) return;
  const s0=wfCanvasSize();
  const cx=s0 ? (s0.cw/2-wfState.tx)/wfState.scale : 0, cy=s0 ? (s0.ch/2-wfState.ty)/wfState.scale : 0;
  wfState.max=on;
  const panel=wrap.closest('.wf-flow');
  if(panel && on) panel.classList.add('wf-flat');   // ver workflow.css: sin la animación de entrada el panel no atrapa el position:fixed
  stage.classList.toggle('is-max', on);
  document.body.classList.toggle('wf-lock', on);
  const b=document.getElementById('wf-max-btn');
  if(b){ b.textContent = on ? '✕ Salir' : '⛶ Ampliar'; b.title = on ? 'Volver a la página (Esc)' : 'Ampliar el diagrama a toda la pantalla (Esc para salir)'; }
  if(s0) wfSetView(wfViewAt(cx, cy, wfState.scale), 0);
  wrap.focus({ preventScroll:true });
}

function wfToggle(key){
  wfState.show[key]=!wfState.show[key];
  const btn=document.getElementById('wf-'+(key==='labels'?'labels':key==='notes'?'notes':'lanes')+'-btn');
  if(btn){ btn.classList.toggle('active', wfState.show[key]); btn.setAttribute('aria-pressed', wfState.show[key]?'true':'false'); }
  wfRerenderKeepView();
}

function wfBindNodeTips(){
  const tip=document.getElementById('wf-tip');
  const wrap=document.getElementById('wf-canvas-wrap');
  if(!tip||!wrap) return;
  const acts=(wfState.causa&&wfState.causa.actsByNode)||{};
  const hxOn = typeof hxActive==='function' && hxActive();
  wrap.querySelectorAll('.wf-node').forEach(g=>{
    const id=g.getAttribute('data-id');
    const n=(wfState.data.nodes||[]).find(x=>x.id===id);
    if(!n) return;
    // Realizada (y visible: en Verificar, nada posterior al punto elegido): se ve su providencia, sin IA.
    const done=Array.isArray(acts[id]) && acts[id].some(p=>!hxOn || hxSeqVisible(p.seq));
    const harness = hxOn && (n.kind!=='event' || (n.eventType||'').toLowerCase()==='end');
    g.addEventListener('mousemove',ev=>{
      if(wfState.drag && wfState.drag.moved) return;          // arrastrando el diagrama: sin ficha
      const r=wrap.getBoundingClientRect();
      tip.style.display='block';
      tip.style.left=Math.min(r.width-290, ev.clientX-r.left+14)+'px';
      tip.style.top=(ev.clientY-r.top+14)+'px';
      const st=(wfState.data.stages||[]).find(s=>s.id===n.stage);
      const apoyo = n.kind!=='event' && !st;
      let html=`<div class="wf-tip__title">${wfEsc(wfNice(n.label))}</div>`+
        `<div>${n.kind==='event'?'Evento':apoyo?'Actividad de apoyo · no cambia de etapa':'Actividad'}${st?' · '+wfEsc(wfNice(st.label)):''}</div>`+
        (apoyo?`<div class="wf-tip__def">${wfEsc(wfDefinicion(n.label))}</div>`:'');
      const k=(acts[id]||[]).filter(p=>!hxOn || hxSeqVisible(p.seq)).length;
      if(k>1) html+=`<div class="wf-tip__def">Se repitió ${k} veces en esta causa.</div>`;
      if(harness){
        html+=hxTipHtml(id, done);
      } else if(done){
        const ps=acts[id];
        // Las que SATJE no ubicó: cuáles y cómo se ubicaron aquí (por su nombre, por equivalencia o tras revisarlas).
        const ub={};
        ps.filter(p=>p.ubicacion).forEach(p=>{ const k=String(p.ubicacion.corto||'').replace(/^ubicada /,''); (ub[k]=ub[k]||[]).push(p.seq); });
        const ubTxt=Object.entries(ub).map(([k,s])=>`${s.length===1?'La actuación':'Las actuaciones'} ${s.join(', ')} se ${s.length===1?'ubicó':'ubicaron'} aquí ${k}`).join('. ');
        html+=`<span class="wf-tip__step">Recorrido: paso ${ps.map(p=>wfEsc(p.seq)).join(', ')}</span>`+
              (ubTxt?`<div class="wf-tip__def">${wfEsc(ubTxt)}, sin el dato de SATJE.</div>`:'')+
              `<div class="hx-tip__go">▸ Clic para ver la providencia dictada (sin IA)</div>`;
      }
      tip.innerHTML=html;
    });
    g.addEventListener('mouseleave',()=>{ tip.style.display='none'; });
    if(harness){
      // IA explicable: siguiente → redacta (API); realizada → su providencia; resto → por qué no se elige
      g.style.cursor='pointer';
      g.addEventListener('click',(ev)=>{ ev.stopPropagation(); tip.style.display='none'; hxOpenNode(id, done); });
    } else if(done){
      g.style.cursor='pointer';
      g.addEventListener('click',(ev)=>{ ev.stopPropagation(); tip.style.display='none'; wfOpenActivity(id); });
    }
  });
}

// Qué es cada actividad de apoyo, en una línea y en palabras llanas (tooltip y glosario).
const WF_APOYO = [
  [/^NOTIFICACI/i, 'Aviso oficial a las partes de lo que dispuso el juez.'],
  [/^(SENTAR )?RAZ[OÓ]N/i, 'Constancia que deja el secretario (por ejemplo, de que se notificó o de que venció un plazo).'],
  [/^OFICIO/i, 'Comunicación del juzgado a otra institución.'],
  [/DESGLOSE/i, 'Devolución de documentos a quien los presentó.'],
  [/^ATENDER PETICI/i, 'Respuesta del juez a un pedido de las partes.'],
  [/^ACTA GENERAL/i, 'Registro escrito de una diligencia del juzgado.'],
  [/COPIAS CERTIFICADAS/i, 'Entrega de copias autenticadas del proceso.'],
  [/^RECEPCI[OÓ]N DEL PROCESO/i, 'El juzgado recibe el proceso (por ejemplo, al volver de otra instancia).'],
  [/SE[ÑN]ALAMIENTO DE D[IÍ]A Y HORA/i, 'Fija la fecha y hora de una diligencia.'],
  [/APELACI/i, 'Una parte pide que un tribunal superior revise la decisión.'],
  [/ARCHIVO/i, 'El proceso termina y se guarda.'],
  [/EXCUSA/i, 'El juez pide apartarse de la causa por un motivo legal.'],
  [/CONVOCATORIA|SE[ÑN]ALAMIENTO/i, 'Fija la fecha de una audiencia.'],
];
function wfDefinicion(label){
  const hit=WF_APOYO.find(([rx])=>rx.test(String(label||'').trim()));
  return hit ? hit[1] : 'Trámite que puede ocurrir en cualquier etapa; no la cambia.';
}

// ── Activity detail window (modal) ──
// Texto legible: los nombres del SATJE llegan en mayúsculas y sin tildes.
const WF_TILDES = { RAZON:'razón', UNICA:'única', UNICO:'único', ENVIO:'envío', TRAMITE:'trámite', PRORROGA:'prórroga',
  TELEMATICA:'telemática', TELEMATICO:'telemático', DIAS:'días', DIA:'día', MAS:'más', PRACTICA:'práctica',
  ULTIMA:'última', ULTIMO:'último', NUMERO:'número', TECNICO:'técnico', TECNICA:'técnica', AUTOMATICO:'automático',
  AUTOMATICA:'automática', INTERES:'interés', CEDULA:'cédula', PAGINA:'página', GENERICO:'genérico', GENERICA:'genérica',
  JURIDICO:'jurídico', JURIDICA:'jurídica', PUBLICO:'público', PUBLICA:'pública', PERIODO:'período', AVALUO:'avalúo', DEPOSITO:'depósito', CREDITO:'crédito' };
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

// Actividad ya realizada: la providencia dictada (sin IA) y, en otra pestaña, su explicación y plazos.
// seq elige la ocurrencia cuando la actividad se repitió; por omisión, la última visible.
function wfOpenActivity(nodeId, seq){
  const causa=wfState.causa; if(!causa) return;
  const hxOn = typeof hxActive==='function' && hxActive();
  const ps=((causa.actsByNode||{})[nodeId]||[]).filter(p=>!hxOn || hxSeqVisible(p.seq));   // nada posterior al corte
  if(!ps.length) return;
  const p=ps.find(x=>x.seq===seq) || ps[ps.length-1];
  const box0=document.querySelector('#wf-modal .wf-modal__box'); if(box0) box0.classList.add('is-wide');
  const node=(wfState.data.nodes||[]).find(x=>x.id===nodeId)||{};
  const modal=document.getElementById('wf-modal'), body=document.getElementById('wf-modal-body'),
        title=document.getElementById('wf-modal-title'), sub=document.getElementById('wf-modal-sub');
  if(!modal) return;
  title.textContent = wfNice(node.label || p.NombreProvidencia || 'Actividad');
  sub.textContent = wfNice(causa.label||('Causa '+(causa.juicio||''))) + (ps.length>1?` · ${ps.length} ocurrencias`:'') +
    (p.ubicacion ? ` · paso ${p.seq} ${p.ubicacion.corto||''}` : '');
  const occ = ps.length>1 ? `<div class="hx-occ" aria-label="Ocurrencias">${ps.map(x=>
      `<button type="button" class="${x.seq===p.seq?'active':''}" onclick="wfOpenActivity('${wfEsc(nodeId)}', ${Number(x.seq)})">Paso ${wfEsc(x.seq)} · ${wfEsc(wfFecha(x.FechaProvidencia))}</button>`).join('')}</div>` : '';
  const ubic = p.ubicacion ? `<p class="wf-ubic">${wfEsc(p.ubicacion.nota||'')}</p>` : '';
  body.innerHTML = occ + ubic + `
    <div class="hx-tabs" role="tablist">
      <button type="button" role="tab" data-tab="prov" class="active" aria-selected="true" onclick="hxTab('prov')">Providencia</button>
      <button type="button" role="tab" data-tab="exp" aria-selected="false" onclick="hxTab('exp')">Explicación y plazos</button>
    </div>
    <section class="hx-panel" data-panel="prov"><p class="wf-muted">Leyendo la providencia…</p></section>
    <section class="hx-panel" data-panel="exp" hidden>${wfActivityHtml(nodeId, [p])}</section>`;
  body.scrollTop = 0;
  const box=modal.querySelector('.wf-modal__box'); if(box) box.scrollTop=0;
  wfModalShow(modal);
  if(typeof hxLoadProv==='function') hxLoadProv(p.seq, body.querySelector('[data-panel="prov"]'));
}
// La ventana es fija sobre la página: se cuelga de <body>, porque <main> crea su propio contexto de
// apilamiento (z-index: 1) y dentro de él quedaría bajo el header.
function wfModalShow(modal){
  if(modal.parentNode!==document.body) document.body.appendChild(modal);
  modal.style.display='flex';
}

// Explicación, plazos, datos del expediente y análisis de cada ocurrencia de la actividad.
function wfActivityHtml(nodeId, ps){
  const node=(wfState.data.nodes||[]).find(x=>x.id===nodeId)||{};
  // campos del expediente (Login no llega: la capa anticorrupción lo elimina)
  const FIELDS=[
    ['FechaProvidencia','Fecha y hora'],['TipoProvidencia','Tipo de providencia'],['NombreProvidencia','Nombre'],
    ['Estado','Estado'],['IdProvidencia','Id providencia'],['IdTipoActividad','Tipo actividad'],
    ['FechaSistema','Fecha sistema'],['UltimaModificacion','Última modificación'],['Visible','Visible']
  ];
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
  return html;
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

// Arrastre, rueda y teclado (una sola vez).
// · La rueda sola desplaza la página (no se pierde el flujo por accidente); Ctrl + rueda, o el gesto de
//   pellizco del panel táctil, acerca y aleja. Con el diagrama ampliado a pantalla completa la rueda acerca.
// · El arrastre y el zoom tienen límites (wfClampView): una parte del flujo queda siempre a la vista.
// · Se puede arrastrar desde cualquier punto, también sobre una actividad: hasta moverse 4 px es un clic
//   (abre la actividad); a partir de ahí mueve el diagrama y ese clic ya no abre nada.
(function wfInitPan(){
  function bind(){
    const wrap=document.getElementById('wf-canvas-wrap');
    if(!wrap){ return setTimeout(bind,300); }
    const ovl='#wf-modal, .wf-ovl', UMBRAL=4;
    let swallow=false;
    wrap.addEventListener('mousedown',e=>{
      // la ventana de actividad y los controles flotantes viven dentro del lienzo: no arrastran el diagrama
      if(e.button!==0 || e.target.closest(ovl)) return;
      if(wfState.anim){ cancelAnimationFrame(wfState.anim); wfState.anim=null; }
      wfState.drag={x:e.clientX,y:e.clientY,tx:wfState.tx,ty:wfState.ty,moved:false};
      e.preventDefault();                           // sin selección de texto al arrastrar
      wrap.focus({ preventScroll:true });           // ← → y + − funcionan tras hacer clic en el lienzo
    });
    window.addEventListener('mousemove',e=>{
      const d=wfState.drag; if(!d) return;
      const dx=e.clientX-d.x, dy=e.clientY-d.y;
      if(!d.moved){
        if(Math.abs(dx)<UMBRAL && Math.abs(dy)<UMBRAL) return;
        d.moved=true; wrap.classList.add('is-dragging');
        const tip=document.getElementById('wf-tip'); if(tip) tip.style.display='none';
      }
      wfSetView({ scale:wfState.scale, tx:d.tx+dx, ty:d.ty+dy }, 0);
    });
    window.addEventListener('mouseup',()=>{
      const d=wfState.drag; if(!d) return;
      wfState.drag=null; wrap.classList.remove('is-dragging');
      if(d.moved){ swallow=true; setTimeout(()=>{ swallow=false; }, 0); }   // el clic que sigue al arrastre
    });
    wrap.addEventListener('click',e=>{ if(swallow){ swallow=false; e.stopPropagation(); e.preventDefault(); } }, true);
    let hintTimer=null;
    wrap.addEventListener('wheel',e=>{
      if(e.target.closest('#wf-modal')) return;     // dentro de la ventana la rueda desplaza su contenido
      if(!(e.ctrlKey || e.metaKey || wfState.max)){
        const h=document.getElementById('wf-wheel');
        if(h){ h.classList.add('show'); clearTimeout(hintTimer); hintTimer=setTimeout(()=>h.classList.remove('show'), 1400); }
        return;                                     // sin preventDefault: la página se desplaza
      }
      e.preventDefault();
      const r=wrap.getBoundingClientRect();
      const f=Math.max(0.7, Math.min(1.4, Math.exp(-e.deltaY*0.0015)));
      wfZoomAt(f, e.clientX-r.left, e.clientY-r.top);
    },{passive:false});
    wrap.addEventListener('keydown',e=>{
      if(e.target!==wrap) return;
      const k=e.key;
      if(k==='ArrowRight' || k==='ArrowLeft'){ if(wfState.causa){ e.preventDefault(); wfWalk(k==='ArrowRight'?1:-1); } }
      else if(k==='+' || k==='='){ e.preventDefault(); wfZoom(1.25); }
      else if(k==='-'){ e.preventDefault(); wfZoom(0.8); }
      else if(k==='0'){ e.preventDefault(); wfFit(true); }
    });
    document.addEventListener('keydown',e=>{
      if(e.key!=='Escape' || !wfState.max) return;
      const modal=document.getElementById('wf-modal'), sheet=document.getElementById('hx-sheet');
      if((modal && modal.style.display==='flex') || (sheet && !sheet.hidden)) return;   // primero se cierra la ventana
      wfMax(false);
    });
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
  wfPaintWalk();                 // en Verificar cambian las actuaciones visibles
  renderWorkflow(wfState.data);
  wfState.scale=s.scale; wfState.tx=s.tx; wfState.ty=s.ty; wfApplyTransform();
}

async function wfLoadCausa(file){
  const info=document.getElementById('wf-causa-info');
  if(typeof hxReset==='function') hxReset();   // el punto de decisión era de la causa anterior
  if(!file){
    wfState.highlight=null; wfState.causa=null; wfState.salud=null; wfState.walkId=null; wfState.flash=null;
    const cp=document.getElementById('wf-case-panel'); if(cp) cp.hidden=true;
    if(typeof window.harnessOnCase==='function') window.harnessOnCase(null);
    if(info) info.textContent='';
    wfAvance(null); wfPaintWalk(); wfRerenderKeepView(); return;
  }
  try{
    const r=await fetch('/api/expediente?file='+encodeURIComponent(file)+'&_='+Date.now());
    const d=await r.json();
    if(d.error){ if(info) info.textContent='No se pudo cargar la causa ('+d.error+').'; return; }
    const pasos=d.pasos||[];
    const ids=new Set((wfState.data&&wfState.data.nodes||[]).map(n=>n.id));
    const seqByNode={}, actsByNode={};
    pasos.forEach(p=>{
      if(p.nodeId && ids.has(p.nodeId)){
        (seqByNode[p.nodeId]=seqByNode[p.nodeId]||[]).push(p.seq);
        (actsByNode[p.nodeId]=actsByNode[p.nodeId]||[]).push(p);
      }
    });
    wfState.highlight=new Set(Object.keys(seqByNode));
    // Recorrido paso a paso (◀ ▶): las actuaciones que tienen actividad en el diagrama, en orden.
    const walk=pasos.filter(p=>p.nodeId && ids.has(p.nodeId))
      .map(p=>({ seq:p.seq, nodeId:p.nodeId, nombre:p.NombreProvidencia||'', fecha:p.FechaProvidencia||'',
                 ubic:(p.ubicacion&&p.ubicacion.corto)||'' }));
    const infoText=`${d.label||('Causa '+(d.juicio||''))} · ${pasos.length} actuaciones en ${wfState.highlight.size} actividades del flujo`;
    wfState.causa={ juicio:d.juicio, file, label:d.label||'', seqByNode, actsByNode, totalPasos:pasos.length,
                    walk, walkI:-1, sinUbicar:pasos.length-walk.length, infoText, avance:null };
    wfState.walkId=null; wfState.flash=null;
    if(info) info.textContent = infoText;
    wfAvance(null);
    if(typeof wfChat!=='undefined' && wfChat.open) wfChatSync();

    wfState.salud=null;
    wfRerenderKeepView();
    wfPaintWalk();
    wfFocusRecorrido();          // acercamiento automático al recorrido, con letra legible
    wfCasePanel(file);
    if(typeof window.harnessOnCase==='function') window.harnessOnCase(file);
    if(typeof window.pilotOnCase==='function') window.pilotOnCase(file);
    // El razonador de plazos tarda: se pinta cuando responde, sin bloquear el diagrama ni el harness.
    fetch('/api/cogep/juicio?file='+encodeURIComponent(file)+'&_='+Date.now()).then(r=>r.json()).then(j=>{
      if(!wfState.causa || wfState.causa.file!==file) return;
      wfState.salud = j.error ? null : j;
      renderSaludPanel(wfState.salud);
      wfRerenderKeepView();
    }).catch(e=>{ console.warn('razonador COGEP no disponible', e); renderSaludPanel(null, true); });
  }catch(e){ console.error('wfLoadCausa', e); if(info) info.textContent='Error cargando la causa.'; }
}

// ── Recorrido paso a paso (◀ ▶ o flechas del teclado) ──
// Solo las actuaciones con actividad en el diagrama; en Verificar, solo las visibles antes del corte.
function wfWalkList(){
  const c=wfState.causa; if(!c || !c.walk) return [];
  const hxOn = typeof hxActive==='function' && hxActive();
  return hxOn ? c.walk.filter(p=>hxSeqVisible(p.seq)) : c.walk;
}
function wfWalk(dir){
  const c=wfState.causa, list=wfWalkList();
  if(!c || !list.length) return;
  const n=list.length;
  c.walkI = (c.walkI==null || c.walkI<0 || c.walkI>=n) ? (dir>0 ? 0 : n-1) : Math.max(0, Math.min(n-1, c.walkI+dir));
  const p=list[c.walkI], node=wfNodeById(p.nodeId);
  wfState.walkId=p.nodeId;
  wfMarks(); wfPaintWalk();
  const z=wfSafe(); if(!node || !z) return;
  // Si ya se ve entera, con letra legible y lejos de los controles, el diagrama no se mueve.
  const sc=wfState.scale, x0=node.x*sc+wfState.tx, x1=(node.x+node.w)*sc+wfState.tx, y0=node.y*sc+wfState.ty, y1=(node.y+node.h)*sc+wfState.ty;
  const m=24, visible = sc>=WF_READ*0.95 && x0>z.l+m && x1<z.l+z.w-m && y0>z.t+m && y1<z.t+z.h-m;
  if(!visible) wfSetView(wfViewAtSafe(node.x+node.w/2, node.y+node.h/2, Math.max(WF_READ, Math.min(sc, 1.1))), 450);
}
function wfPaintWalk(){
  const bar=document.getElementById('wf-walk'), info=document.getElementById('wf-walk-info'), path=document.getElementById('wf-nav-path');
  const c=wfState.causa, list=wfWalkList();
  if(path) path.hidden=!c;
  if(c && c.walkI>=0 && (!list[c.walkI] || list[c.walkI].nodeId!==wfState.walkId)){ c.walkI=-1; wfState.walkId=null; }
  if(!bar || !info) return;
  if(!c || !list.length){ bar.hidden=true; info.innerHTML=''; return; }
  bar.hidden=false;
  if(c.walkI==null || c.walkI<0){
    info.innerHTML=`<b>Recorra la causa paso a paso</b><span>${list.length} actuaciones en el diagrama${c.sinUbicar?` · ${c.sinUbicar} sin ubicar`:''} · use ◀ ▶</span>`;
    return;
  }
  const p=list[c.walkI], node=wfNodeById(p.nodeId)||{};
  info.innerHTML=`<b>Paso ${wfEsc(p.seq)} de ${wfEsc(c.totalPasos)} · ${wfEsc(wfFecha(p.fecha))}</b>
    <span>${wfEsc(wfNice(p.nombre||node.label||''))}${node.stage?'':' · actividad de apoyo'}${p.ubic?' · '+wfEsc(p.ubic):''}</span>
    <button type="button" class="wf-walk__open" onclick="wfOpenActivity('${wfEsc(p.nodeId)}', ${Number(p.seq)})">Ver providencia</button>`;
}

// ════════════════════════════════════════════════════════════════════
//  «¿EN QUÉ VA ESTA CAUSA?» — tarjeta sobre el diagrama.
//  El resumen llega en GET /api/harness/causa («avance»): lo calcula el servidor con el flujo BPMN y
//  el catálogo del COGEP, sin IA. Aquí solo se presenta; todo el texto se inserta escapado.
// ════════════════════════════════════════════════════════════════════
const WF_ETAPA_TIP = { hecha:'Etapa recorrida', actual:'La causa está en esta etapa', pendiente:'Todavía no se llega a esta etapa',
  fin:'Aquí terminó el proceso', no_recorrida:'No se recorrió: el proceso terminó antes', saltada:'El proceso no pasó por esta etapa' };
const WF_GLOSARIO = [
  ['Actividad del flujo', 'Cada recuadro del diagrama (en el BPMN, «nodo»).'],
  ['Actividad de apoyo', 'Recuadro de la cuadrícula de abajo (antes, «transversal»): puede ocurrir en cualquier etapa y no la cambia.'],
  ['Notificación', 'Aviso oficial a las partes.'],
  ['Razón', 'Constancia que deja el secretario.'],
  ['Oficio', 'Comunicación a otra institución.'],
  ['Desglose', 'Devolución de documentos a quien los presentó.'],
  ['Archivo', 'El proceso termina y se guarda.'],
  ['Ejecutoria', 'La decisión ya no se puede impugnar y debe cumplirse.'],
  ['SATJE', 'Sistema de trámite de la Función Judicial: de ahí vienen las actuaciones y a qué actividad pertenece cada una.'],
];

function wfAvance(ov){
  const box=document.getElementById('wf-avance'), info=document.getElementById('wf-causa-info');
  if(!box) return;
  const c=wfState.causa, a=ov && ov.avance;
  if(!a || !c){
    box.hidden=true; box.innerHTML='';
    if(c && info && !info.textContent) info.textContent=c.infoText||'';
    return;
  }
  c.avance=a;
  if(info) info.textContent='';
  const e=a.estado||{}, G=a.grupos||{}, n=k=>(G[k]||[]).length, ex=a.explicacion;
  const etapas=(a.etapas||[]).map(s=>{
    const mark = s.estado==='hecha' ? '✓' : s.estado==='fin' ? '■' : String(s.numero);
    const tip = WF_ETAPA_TIP[s.estado]||'';
    return `<li class="is-${wfEsc(s.estado)}" title="${wfEsc(tip)}">
        <span class="wf-av__dot" aria-hidden="true">${wfEsc(mark)}</span>
        <span class="wf-av__sname">${wfEsc(s.numero)}. ${wfEsc(s.nombre)}</span>
        <small>${s.desde?`desde ${wfEsc(wfFecha(s.desde))}`:''}<span class="wf-sr"> · ${wfEsc(tip)}</span></small>
      </li>`;
  }).join('');
  const ver=k=> n(k) ? `<button type="button" class="wf-av__btn" onclick="wfAvVer('${k}')" title="Encuadrar esas actividades en el diagrama">Ver</button>` : '';
  const grp=(k, titulo, sub, btn)=>`<li class="wf-av__grp is-${k}"><b class="wf-av__num">${n(k)}</b>
      <span class="wf-av__gtext"><span>${titulo}</span><small>${sub}</small></span>${btn}</li>`;
  const grupos=[
    grp('avanzan', 'hicieron avanzar el proceso', 'actividades de los recuadros de etapa', ver('avanzan')),
    n('apoyo') ? grp('apoyo', 'actividades de apoyo: avisos, constancias y peticiones', 'pueden ocurrir en cualquier etapa y no la cambian', ver('apoyo')) : '',
    n('sin_ubicar') ? grp('sin_ubicar', 'sin ubicar en el flujo', 'la Función Judicial no indicó a qué actividad pertenecen',
      `<button type="button" class="wf-av__btn" aria-expanded="false" aria-controls="wf-av-sin" onclick="wfAvToggle('sin', this)">Ver lista</button>`) : '',
  ].join('');
  // Actuaciones que SATJE no ubicó y que el sistema ubicó por su nombre: se dice, con «Ver» para resaltarlas.
  const U=a.ubicadas||[], uno=U.length===1;
  const rev=U.filter(x=>x.ubicacion && x.ubicacion.por==='revision').length;
  const como = !rev ? 'por su nombre' : rev===U.length ? 'tras revisar su texto' : 'por su nombre o tras revisar su texto';
  const ubicadas = U.length ? `<p class="wf-av__note wf-av__ubic">
      ${uno?'Una actuación':`${U.length} actuaciones`} no ${uno?'traía':'traían'} del sistema de la Función Judicial (SATJE) una actividad que esté en este diagrama:
      ${uno?'se ubicó':'se ubicaron'} ${como} (${wfEsc(wfAvLista(U))}).
      <button type="button" class="wf-av__btn" onclick="wfAvVer('ubicadas')" title="Resaltarlas en el diagrama">Ver</button></p>` : '';
  const why = ex ? `<div class="wf-av__more" id="wf-av-why" hidden>
      ${(ex.parrafos||[]).map(p=>`<p>${wfEsc(p)}</p>`).join('')}
      ${wfAvReq(ex.requisitos)}
      <p class="wf-av__foot">Calculado por código con el flujo BPMN y el catálogo del COGEP, sin IA.</p>
    </div>` : '';
  const help = `<div class="wf-av__more" id="wf-av-help" hidden>
      <ul class="wf-av__rules">
        <li><span class="wf-sw wf-sw--ink" aria-hidden="true"></span><span><b>Borde grueso de tinta</b> (negra; blanca en el tema oscuro): la actividad ya se hizo en esta causa.</span></li>
        <li><span class="wf-sw wf-sw--num" aria-hidden="true">11</span><span><b>Número</b>: en qué orden se hizo (11 = la actuación número 11). <b>×8</b>: se repitió 8 veces.</span></li>
        <li><span class="wf-sw wf-sw--stage" aria-hidden="true"></span><span><b>Recuadros grandes punteados</b>: las ${wfEsc(a.etapas_total)} etapas del procedimiento, de izquierda a derecha.</span></li>
        <li><span class="wf-sw wf-sw--grid" aria-hidden="true"></span><span><b>Cuadrícula de abajo</b>: actividades de apoyo. Pueden ocurrir en cualquier etapa y no la cambian.</span></li>
      </ul>
      <p class="wf-av__how"><b>Para moverse:</b> arrastre el diagrama; para acercar o alejar, <kbd>Ctrl</kbd> + rueda o los botones + y −.
        <b>◎ Recorrido</b> vuelve a la causa, <b>⤢ Ver todo</b> muestra el flujo completo y <b>◀ ▶</b> (o las flechas del teclado)
        recorren las actuaciones una por una.</p>
      <dl class="wf-av__gloss">${WF_GLOSARIO.map(([t,d])=>`<div><dt>${wfEsc(t)}</dt><dd>${wfEsc(d)}</dd></div>`).join('')}</dl>
    </div>`;
  const sin = n('sin_ubicar') ? `<div class="wf-av__more" id="wf-av-sin" hidden>
      <p>Constan en el expediente, pero sin la actividad del flujo a la que pertenecen: por eso no aparecen en el diagrama.</p>
      <ul class="wf-av__list">${G.sin_ubicar.map(x=>`<li>
          <span class="wf-av__date">${wfEsc(wfFecha(x.fecha))}</span>
          <span class="wf-av__item">Paso ${wfEsc(x.seq)} · ${wfEsc(x.nombre)}<small>${wfEsc(x.tipo||'')}</small></span>
          <button type="button" class="wf-av__btn" onclick="wfAvRead(${Number(x.seq)})">Leer</button></li>`).join('')}</ul>
    </div>` : '';
  box.className='wf-av is-'+(e.clave||'abierta');
  box.innerHTML=`
    <div class="wf-av__head">
      <h3 class="wf-av__kicker" id="wf-avance-title">¿En qué va esta causa?</h3>
      <span class="wf-av__meta">${wfEsc(wfNice(c.label||('Causa '+(c.juicio||''))))} · ${wfEsc(a.total)} actuaciones</span>
    </div>
    <p class="wf-av__status"><b class="wf-av__badge">${wfEsc(e.titulo||'')}</b> <span>${wfEsc(e.detalle||'')}</span>${e.nota?` <small>(${wfEsc(e.nota)})</small>`:''}</p>
    <ol class="wf-av__steps" aria-label="Etapas del procedimiento">${etapas}</ol>
    ${e.no_recorridas?`<p class="wf-av__note">${wfEsc(e.no_recorridas)}</p>`:''}
    <ul class="wf-av__groups">${grupos}</ul>
    ${ubicadas}
    <div class="wf-av__links">
      ${ex?`<button type="button" class="wf-av__link" aria-expanded="false" aria-controls="wf-av-why" onclick="wfAvToggle('why', this)">${wfEsc(ex.pregunta)}</button>`:''}
      <button type="button" class="wf-av__link" aria-expanded="false" aria-controls="wf-av-help" onclick="wfAvToggle('help', this)">¿Cómo leer el diagrama?</button>
    </div>
    ${sin}${why}${help}`;
  box.hidden=false;
}
// Requisitos de la etapa siguiente, según el catálogo (se enuncian; no se comprueba si ya se cumplen).
function wfAvReq(r){
  if(!r) return '';
  const art=a=>`<span class="hx-art">${wfEsc(a)} COGEP</span>`;
  const head=`Para pasar a la etapa ${wfEsc(r.etapa)} (${wfEsc(r.nombre)}),`;
  const body=(r.comunes||[]).length
    ? `<p><b>${head} el COGEP exige:</b></p><ul>${r.comunes.map(q=>`<li>${wfEsc(q.descripcion)} ${art(q.articulo)}</li>`).join('')}</ul>`
    : `<p><b>${head} el flujo espera una de estas actuaciones:</b></p><ul>${(r.opciones||[]).map(o=>
        `<li><b>${wfEsc(o.actividad)}</b>: ${o.exige.map(q=>`${wfEsc(q.descripcion)} ${art(q.articulo)}`).join('; ')}</li>`).join('')}</ul>`;
  return `<div class="wf-av__req">${body}<small>Es lo que pide la ley para avanzar; aquí no se comprueba si ya se cumplió.</small></div>`;
}
function wfAvToggle(which, btn){
  const el=document.getElementById('wf-av-'+which); if(!el) return;
  el.hidden=!el.hidden;
  if(btn) btn.setAttribute('aria-expanded', el.hidden?'false':'true');
}
// «Ver»: encuadra en el diagrama las actividades del grupo y las resalta unos segundos.
// «paso 14 en Razón, pasos 17, 20, 21 y 22 en Oficio».
function wfAvLista(U){
  const por={}; U.forEach(x=>{ const k=wfNice(x.actividad||''); (por[k]=por[k]||[]).push(x.seq); });
  return Object.entries(por).map(([k,s])=>`${s.length===1?'paso':'pasos'} ${s.length===1?s[0]:s.slice(0,-1).join(', ')+' y '+s[s.length-1]} en «${k}»`).join(', ');
}
function wfAvVer(key){
  const c=wfState.causa, a=c && c.avance; if(!a) return;
  const items=((key==='ubicadas' ? a.ubicadas : a.grupos[key])||[]).filter(x=>x.nodeId && wfNodeById(x.nodeId));
  const ids=[...new Set(items.map(x=>x.nodeId))];
  if(!ids.length) return;
  wfShowCanvas();
  if(key==='avanzan') wfFrameIds(ids, { minScale:WF_READ, maxScale:1.05, focus:items[items.length-1].nodeId });
  else wfFrameIds(ids, { maxScale:1.05 });
  wfFlash(ids);
}
// Actuación sin ubicar: su texto en la ventana de detalle (providencia real, sin IA).
function wfAvRead(seq){
  const c=wfState.causa; if(!c || typeof hxModal!=='function') return;
  const x=((c.avance && c.avance.grupos.sin_ubicar)||[]).find(p=>p.seq===seq)||{};
  const body=hxModal(x.nombre||('Paso '+seq), `${wfNice(c.label||('Causa '+(c.juicio||'')))} · paso ${seq} · sin ubicar en el flujo`,
    '<section class="hx-panel" data-panel="prov"><p class="wf-muted">Leyendo la providencia…</p></section>', true);
  if(body && typeof hxLoadProv==='function') hxLoadProv(seq, body.querySelector('[data-panel="prov"]'));
}

// ════════════════════════════════════════════════════════════════════
//  ANÁLISIS DE LA CAUSA: plazos (razonador COGEP) e integridad
// ════════════════════════════════════════════════════════════════════

function wfCaseTab(name){
  document.querySelectorAll('#wf-case-panel [data-ctab]').forEach(b=>{
    const on=b.dataset.ctab===name; b.classList.toggle('active',on); b.setAttribute('aria-selected',on?'true':'false'); });
  document.querySelectorAll('#wf-case-panel [data-cpanel]').forEach(p=>{ p.hidden = p.dataset.cpanel!==name; });
}

// Panel inferior de la causa: se muestra al elegirla; cada pestaña se llena cuando llegan sus datos.
async function wfCasePanel(file){
  const panel=document.getElementById('wf-case-panel'); if(!panel) return;
  panel.hidden=false; wfCaseTab('plazos');
  const wait=document.getElementById('wf-salud-wait'), box=document.getElementById('wf-salud-panel');
  if(wait){ wait.hidden=false; wait.textContent='Calculando los plazos de la causa…'; }
  if(box) box.hidden=true;
  try{
    const z=await (await fetch('/api/security/context?_='+Date.now())).json();
    const zi=(z&&z.identity)||{};
    setTxt('wf-zt-line', `${zi.subject||'Usuario'} (${zi.role||'sin rol'}) · cada solicitud se verifica con Keycloak, solo se abren causas asignadas y cada acceso queda en la bitácora.`);
  }catch(e){ setTxt('wf-zt-line','No se pudo leer el contexto de acceso.'); }
}

function renderSaludPanel(j, failed){
  const wait=document.getElementById('wf-salud-wait'), box=document.getElementById('wf-salud-panel');
  if(!box) return;
  if(!j){
    box.hidden=true;
    if(wait){ wait.hidden=false; wait.textContent = failed ? 'El razonador de plazos no respondió.' : 'No hay plazos evaluables para esta causa.'; }
    return;
  }
  if(wait) wait.hidden=true;
  box.hidden=false;
  const s=j.salud;
  const col = s==null ? '#64748b' : s>=90?'#10e98c': s>=60?'#ffc947':'#ff4d6d';
  const ring=document.getElementById('wf-salud-ring');
  if(ring){
    const pct=(s==null?0:s)/100, R=52, C=2*Math.PI*R;
    ring.innerHTML=`
      <circle cx="65" cy="65" r="${R}" fill="none" stroke="${col}22" stroke-width="11"/>
      <circle cx="65" cy="65" r="${R}" fill="none" stroke="${col}" stroke-width="11" stroke-linecap="round"
              stroke-dasharray="${(C*pct).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 65 65)"/>
      <text x="65" y="66" text-anchor="middle" font-family="'Plus Jakarta Sans',sans-serif" font-size="30" font-weight="700" fill="${col}">${s==null?'—':s}</text>
      <text x="65" y="88" text-anchor="middle" font-size="12" fill="currentColor" opacity=".7">de 100</text>`;
  }
  setTxt('wf-salud-proc', j.procedimiento ? j.procedimiento.nombre : '');
  const res=document.getElementById('wf-salud-resumen');
  if(res){ res.textContent = j.resumen || ''; res.style.color = col; }
  const wrap=document.getElementById('wf-salud-reglas');
  if(wrap){
    const rows=(j.resultados||[]).filter(r=>r.estado!=='NO_EVALUABLE');
    const off=(j.resultados||[]).length-rows.length;
    wrap.innerHTML=rows.map((r,i)=>{
      const c=SALUD_COL[r.estado]||'#64748b';
      const dias = r.dias==null?'':`${r.dias} de ${r.termino_dias} días`;
      return `<details class="wf-rule-row" style="--c:${c}">
        <summary><span class="wf-dot" style="color:${c}"></span>
          <span class="wf-rule__name">${wfEsc(r.nombre)} <small>${wfEsc(r.articulo)}</small></span>
          <span class="wf-rule__state" style="color:${c}">${wfEsc(WF_VEREDICTO[r.estado]||r.estado)}${r.exceso?` · +${r.exceso} días`:''}</span>
          <span class="wf-rule__days">${dias}</span></summary>
        <p>${wfEsc(r.dictamen||'')}</p>
      </details>`;
    }).join('') + (off?`<p class="wf-muted">${off} regla(s) no aplican o no tienen datos suficientes en esta causa.</p>`:'');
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

// Lo ya realizado usa una tinta según el tema: al cambiarlo, se vuelve a pintar el diagrama.
(function wfWatchTheme(){
  if(typeof MutationObserver==="undefined") return;
  new MutationObserver(()=>{ if(wfState.data) wfRerenderKeepView(); })
    .observe(document.documentElement, { attributes:true, attributeFilter:["data-theme"] });
})();

// ════════════════════════════════════════════════════════════════════
//  CHAT FLOTANTE COGEP — Q&A sobre la causa seleccionada
// ════════════════════════════════════════════════════════════════════
// ── Asistente COGEP (determinista, sin LLM): respuestas con su fuente ──
const wfChat = { open:false, min:false, file:null, busy:false };

function wfChatEl(id){ return document.getElementById(id); }

function wfChatToggle(){
  const w=wfChatEl('wf-chat'); if(!w) return;
  wfChat.open=!wfChat.open;
  w.style.display = wfChat.open ? 'flex' : 'none';
  if(!wfChat.open) return;
  if(wfChat.min) wfChatMin();
  wfChatSync();
  const inp=wfChatEl('wf-chat-input'); if(inp) setTimeout(()=>inp.focus(),80);
}
function wfChatHide(){ wfChat.open=false; const w=wfChatEl('wf-chat'); if(w) w.style.display='none'; }
function wfChatMin(){
  const w=wfChatEl('wf-chat'); if(!w) return;
  wfChat.min=!wfChat.min;
  w.classList.toggle('minimized', wfChat.min);
  const b=wfChatEl('wf-chat-minbtn'); if(b){ b.textContent=wfChat.min?'▢':'—'; b.setAttribute('aria-label', wfChat.min?'Restaurar':'Minimizar'); }
}

// La conversación es de una causa: al cambiarla se empieza de nuevo.
function wfChatSync(){
  const sel=document.getElementById('wf-causa');
  const file=(sel&&sel.value)||'';
  const lbl=wfChatEl('wf-chat-causa');
  if(lbl) lbl.textContent = file ? (sel.options[sel.selectedIndex].text||file) : 'Sin causa: elíjala en el diagrama';
  if(file!==wfChat.file){
    wfChat.file=file;
    const box=wfChatEl('wf-chat-msgs'); if(box) box.innerHTML='';
    wfChatChips([]);
    if(wfChat.open) wfChatAsk('', true);
  }
  return file;
}

// skills: traza del enrutador (hub › skill, puntaje y términos que decidieron), una por pregunta respondida.
function wfChatPush(who, text, fuentes, skills){
  const box=wfChatEl('wf-chat-msgs'); if(!box) return null;
  const d=document.createElement('div');
  d.className='wf-chat-bub '+who;
  d.textContent=text;
  (skills||[]).filter(Boolean).forEach(s=>{
    const k=document.createElement('small');
    k.className='wf-chat-skill';
    k.textContent=(s.hub_nombre||s.hub)+' › '+(s.nombre||s.skill)+(typeof s.puntaje==='number' ? ' · '+Math.round(s.puntaje*100)+'%' : '');
    const why=[].concat(s.claves||[], (s.terminos||[]).filter(t=>!(s.claves||[]).includes(t)));
    k.title='Skill elegida por el enrutador determinista'+(why.length ? ': '+why.join(', ') : '');
    d.appendChild(k);
  });
  if(fuentes && fuentes.length){
    const src=document.createElement('small');
    src.className='wf-chat-src';
    src.textContent='Fuente: '+fuentes.join(' · ');
    d.appendChild(src);
  }
  box.appendChild(d);
  box.scrollTop=box.scrollHeight;
  return d;
}

function wfChatChips(list){
  const c=wfChatEl('wf-chat-chips'); if(!c) return;
  c.innerHTML='';
  (list||[]).forEach(s=>{
    const b=document.createElement('button');
    b.type='button'; b.className='wf-chat-chip'; b.textContent=s;
    b.addEventListener('click',()=>{ const inp=wfChatEl('wf-chat-input'); if(inp) inp.value=s; wfChatSend(); });
    c.appendChild(b);
  });
}

function wfChatSend(){
  const inp=wfChatEl('wf-chat-input'); if(!inp || wfChat.busy) return;
  const q=inp.value.trim(); if(!q) return;
  inp.value='';
  wfChatPush('user', q);
  wfChatAsk(q, false);
}

function wfChatBusy(on){
  wfChat.busy=on;
  ['wf-chat-input','wf-chat-send'].forEach(id=>{ const e=wfChatEl(id); if(e) e.disabled=on; });
  document.querySelectorAll('#wf-chat-chips button').forEach(b=>{ b.disabled=on; });
}

async function wfChatAsk(question){
  const file=wfChatSync();
  if(!file){ wfChatPush('bot','Elija primero una causa en el selector «Causa / Expediente» del diagrama.'); return; }
  const typing=wfChatPush('bot typing','Consultando la causa…');
  wfChatBusy(true);
  try{
    const r=await fetch('/api/cogep/chat',{method:'POST',credentials:'same-origin',
      headers:{'Content-Type':'application/json',Accept:'application/json'}, body:JSON.stringify({file, question})});
    const j=await r.json().catch(()=>({}));
    if(typing) typing.remove();
    if(file!==wfChat.file) return;                       // la causa cambió mientras tanto
    if(!r.ok){
      wfChatPush('bot', r.status===401 ? 'La sesión expiró: vuelva a iniciar sesión.'
        : r.status===403 ? 'No tiene acceso a esta causa.' : 'No pude responder ahora ('+(j.detail||r.status)+').');
      return;
    }
    wfChatPush('bot', j.answer||'Sin respuesta.', j.fuentes, j.skills || (j.skill ? [j.skill] : []));
    wfChatChips(j.sugerencias||[]);
  }catch(e){
    if(typing) typing.remove();
    wfChatPush('bot','No hay conexión con el servidor. Inténtelo de nuevo.');
  }finally{
    wfChatBusy(false);
    const inp=wfChatEl('wf-chat-input'); if(inp && wfChat.open) inp.focus();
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

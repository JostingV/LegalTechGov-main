// ════════════════════════════════════════════════════════════════════
//  IA EXPLICABLE — siguiente actuación sobre el propio diagrama BPMN
//  (vía API, sin entrenamiento).
//  · Elegir la causa, Verificar y Continuar no gastan tokens: leen el
//    recorrido y calculan las opciones con reglas del flujo y del COGEP.
//  · Solo el clic en una actividad siguiente (o en una que lleve al FIN)
//    llama a /api/harness/generar y abre la hoja. Repetir el clic lee la
//    caché; un doble clic no genera dos llamadas.
//  · Verificar: cada clic retrocede una actuación del recorrido (con las
//    transversales que la siguen). La hoja alterna entre la generada y la
//    real del juzgado.
//  · Continuar: «Aceptar y avanzar» agrega la providencia al recorrido; las
//    aceptadas son antecedentes de la siguiente. Reconstruir la ruta lee lo
//    guardado (caché del servidor) y no vuelve a llamar a la API.
//  Todo el contenido dinámico se inserta escapado (hEsc) o con textContent;
//  el HTML de las providencias reales llega saneado por el servidor.
// ════════════════════════════════════════════════════════════════════
const HX = {
  file: null, overview: null, ia: null,
  modo: 'real',
  n: null,                    // Verificar: actuaciones visibles (corte «seq:n»)
  ruta: [], aceptadas: [],    // Continuar: nodos aceptados y el id de su providencia
  data: null,                 // respuesta de /api/harness/opciones
  opts: {}, post: {},         // nodeId → opción (de la etapa, transversal, FIN) / posterior al orden
  antNodes: new Set(), antSeqs: new Set(), realNodes: new Set(), seqByNode: {}, hyp: {},
  req: 0, busy: false, note: '',
  pend: new Set(),            // hojas que se están redactando (clave → una sola solicitud)
  sheets: {},                 // clave → hoja recibida (repetir no vuelve a consultar)
  provs: {},                  // providencias reales ya leídas
  sheet: null, sheetKey: null, sheetCtx: null, last: null,
};

const hEsc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const hPct = v => (v == null ? '—' : Math.round(v * 100) + '%');
const hNum = v => (v == null ? '—' : Number(v).toFixed(2));
const hNice = s => (typeof wfNice === 'function' ? wfNice(s) : String(s || ''));
const hStageNum = s => { const m = /^\s*(\d+(?:\.\d+)*)/.exec(String(s || '')); return m ? m[1].split('.').map(Number) : null; };
const hCmp = (a, b) => { for (let i = 0; i < Math.max(a.length, b.length); i++) { const d = (a[i] || 0) - (b[i] || 0); if (d) return d; } return 0; };
const hStageName = s => hNice(String(s || '').replace(/^\s*[\d.]+\s*/, ''));
const hStage = s => (s ? `${(hStageNum(s) || []).join('.')} ${hStageName(s)}` : '');
const hDate = iso => (typeof wfFecha === 'function' && iso ? wfFecha(String(iso).slice(0, 10)) : String(iso || '').slice(0, 10));
const hName = o => (o && o.grupo === 'fin' ? 'Cierre del proceso' : hNice(o && o.actividad));
const hEl = id => document.getElementById(id);
const hSim = () => !!(HX.ia && HX.ia.modo === 'simulado');

const H_COMP = { requisitos: 'Requisitos legales', articulos: 'Artículos citados', practica: 'Práctica judicial', parecido: 'Parecido con la real' };
const H_NA = { requisitos: 'sin requisitos que comprobar', articulos: 'no cita artículos del COGEP',
  practica: 'sin causas comparables en el corpus', parecido: 'solo en Verificar, con el texto real' };
const H_CMP = { decision: 'decisión', contenido: 'contenido', normativa: 'normativa', hechos: 'hechos', estructura: 'estructura' };
const H_CLASE = { auto: 'un auto', sentencia: 'una sentencia', razon: 'una razón de secretaría', acta: 'un acta de audiencia', oficio: 'un oficio' };

async function hFetch(url, opts = {}) {
  const r = await fetch(url, { credentials: 'same-origin', ...opts, headers: { Accept: 'application/json', ...(opts.headers || {}) } });
  let body = {};
  try { body = await r.json(); } catch (e) { body = {}; }
  if (!r.ok) {
    const msg = body.error || (typeof body.detail === 'string' ? body.detail : '') || ('HTTP ' + r.status);
    const err = new Error(msg); err.status = r.status; err.body = body;
    throw err;
  }
  return body;
}
function hStatus(text) { const e = hEl('hx-status'); if (e) e.textContent = text || ''; }
function hAccepted(list) {
  return (list || HX.aceptadas).map((id, i) => (/^[0-9a-f]{64}$/.test(id || '') ? `${i + 1}:${id}` : '')).filter(Boolean).join(',');
}

// ── Interfaz con el diagrama (tab-workflow.js) ───────────────────────
function hxActive() { return !!(HX.data && HX.modo !== 'real'); }
function hxPick(id) { return hxActive() ? HX.opts[id] || HX.post[id] || null : null; }
function hxIsHyp(id) { return hxActive() && !!HX.hyp[id] && !HX.realNodes.has(id); }   // solo actuaciones aceptadas en la ruta
function hxSeqVisible(seq) { return !hxActive() || HX.antSeqs.has(seq); }
function hxSeqByNode() { return HX.seqByNode; }

function hxTipHtml(id, done) {
  const o = hxPick(id);
  const line = (txt, cls) => `<div class="${cls || 'hx-tip__go'}">▸ ${txt}</div>`;
  if (o && o.grupo !== 'transversal') {
    if (o.grupo === 'fin' && HX.modo === 'validacion') return line('El cierre se redacta en Continuar', 'hx-tip__muted');
    if (o.procede === false) return line(`No procede ahora${o.grupo === 'posterior' ? ' (fuera del orden del flujo)' : ''} · clic para ver el motivo`, 'hx-tip__warn');
    const what = o.grupo === 'fin' ? 'el cierre del proceso' : 'la providencia';
    return line(`Clic para redactar ${what} con IA${hSim() ? ' (simulada, sin llamada a la API)' : ''}`) +
      (done ? '<div class="hx-tip__muted">También se dictó antes: véala en Recorrido real.</div>' : '');
  }
  if (done) {
    const s = (HX.seqByNode[id] || []).filter(x => typeof x === 'number');
    return `<span class="wf-tip__step">Recorrido: paso ${hEsc(s.join(', '))}</span>` + line('Clic para ver la providencia dictada (sin IA)');
  }
  if (HX.hyp[id]) return line(`Paso ${HX.hyp[id].map(r => r.paso).join(', ')} de la ruta · clic para ver la providencia aceptada`);
  if (o) return line('Actividad de apoyo: informativa, no se elige', 'hx-tip__muted');
  return '<div class="hx-tip__muted">No disponible en este punto · clic para ver por qué</div>';
}
function hxOpenNode(id, done) {
  const o = hxPick(id);
  if (o && o.grupo !== 'transversal') return hxChoose(o);
  if (done && typeof wfOpenActivity === 'function') return wfOpenActivity(id);
  if (HX.hyp[id]) return hxOpenHyp(id);
  if (o) return hxOpenInfo(o);
  hxOpenLocked(id);
}
function hxReset() {
  HX.data = null; HX.opts = {}; HX.post = {}; HX.antNodes = new Set(); HX.antSeqs = new Set(); HX.realNodes = new Set();
  HX.seqByNode = {}; HX.hyp = {}; HX.modo = 'real'; HX.n = null; HX.ruta = []; HX.aceptadas = []; HX.note = '';
  HX.req++; HX.busy = false;                      // descarta respuestas en vuelo
  hxSheetClose();
  hxPaintTop();
}

// ── Ruta de Continuar guardada en la sesión del navegador (solo ids) ──
const hRouteKey = f => 'hx-ruta:' + f;
function hxSaveRoute() {
  try {
    if (!HX.file) return;
    if (HX.ruta.length) sessionStorage.setItem(hRouteKey(HX.file), JSON.stringify({ ruta: HX.ruta, aceptadas: HX.aceptadas }));
    else sessionStorage.removeItem(hRouteKey(HX.file));
  } catch (e) { /* sin almacenamiento: la ruta vive mientras la página esté abierta */ }
}
function hxRestoreRoute(file) {
  try {
    const v = JSON.parse(sessionStorage.getItem(hRouteKey(file)) || 'null');
    if (v && Array.isArray(v.ruta) && Array.isArray(v.aceptadas) && v.ruta.length === v.aceptadas.length && v.ruta.length <= 40) {
      HX.ruta = v.ruta.map(String); HX.aceptadas = v.aceptadas.map(x => String(x || ''));
    }
  } catch (e) { HX.ruta = []; HX.aceptadas = []; }
}

// ── Causa seleccionada ───────────────────────────────────────────────
window.harnessOnCase = async function (file) {
  const top = hEl('hx-top');
  hxReset();
  HX.file = file || null; HX.overview = null; HX.sheets = {}; HX.provs = {};
  if (!top) return;
  if (!file) { top.hidden = true; return; }
  hxRestoreRoute(file);
  top.hidden = false;
  hStatus('Leyendo la trayectoria de la causa…');
  try {
    const [ov, est] = await Promise.all([
      hFetch('/api/harness/causa?file=' + encodeURIComponent(file)),
      HX.ia ? Promise.resolve(null) : hFetch('/api/harness/estado').catch(() => null),
    ]);
    if (HX.file !== file) return;
    HX.overview = ov;
    if (est && est.ia) HX.ia = est.ia;
    hxPaintTop();
    if (typeof wfAvance === 'function') wfAvance(ov);       // «¿En qué va esta causa?» (sin IA)
  } catch (e) {
    if (HX.file !== file) return;
    hxPaintTop();
    if (typeof wfAvance === 'function') wfAvance(null);
    hStatus('La IA explicable no está disponible para esta causa: ' + e.message);
  }
};

// Posiciones de corte de Verificar: antes de cada actuación decisiva. Las transversales
// que la siguen (razones, notificaciones) quedan ocultas con ella.
function hxCuts() {
  const t = (HX.overview && HX.overview.trayectoria) || [];
  const cuts = [];
  for (let i = 1; i < t.length; i++) if (t[i].decisiva) cuts.push(i);
  if (!cuts.length) for (let i = 1; i < t.length; i++) cuts.push(i);
  return cuts;
}
const hTotal = () => ((HX.overview && HX.overview.trayectoria) || []).length;

function hxPaintTop() {
  const ready = !!HX.overview;
  const cuts = ready ? hxCuts() : [];
  document.querySelectorAll('#hx-top .hx-seg [data-mode]').forEach(b => {
    const on = b.dataset.mode === HX.modo;
    b.classList.toggle('active', on); b.setAttribute('aria-checked', on ? 'true' : 'false');
    if (b.dataset.mode === 'validacion') {
      b.disabled = !cuts.length;
      b.textContent = HX.modo === 'validacion' ? '◀ Verificar' : 'Verificar';
      b.title = !ready ? '' : cuts.length
        ? (HX.modo === 'validacion' ? 'Retroceder una actuación más' : 'Ocultar la última actuación y decidir desde ahí; cada clic retrocede una')
        : 'La causa no tiene una actuación anterior desde la cual verificar';
    } else if (b.dataset.mode === 'continuacion') b.disabled = !ready;
  });
  const step = hEl('hx-step');
  if (step) {
    if (HX.modo === 'validacion' && HX.n != null) {
      const nextCut = cuts.find(c => c > HX.n);
      step.hidden = false;
      step.innerHTML = `Se ven <b>${hEsc(HX.n)}</b> de ${hEsc(hTotal())} actuaciones
        <button type="button" class="hx-link" onclick="hxForward()" ${HX.busy ? 'disabled' : ''}>${nextCut ? 'Adelantar una ▸' : 'Volver al recorrido real ▸'}</button>`;
    } else { step.hidden = true; step.innerHTML = ''; }
  }
  hxPaintIa();
  hxPaintRoute();
  if (HX.modo === 'real') {   // la etapa alcanzada ya la dice la tarjeta «¿En qué va esta causa?»
    hStatus(HX.overview ? 'Verificar retrocede una actuación por clic y compara con lo dictado; Continuar avanza hasta el FIN. Elegir el modo no gasta tokens: solo el clic en una actividad redacta con IA.' : '');
  }
}

function hxPaintIa() {
  const el = hEl('hx-ia'); if (!el) return;
  const ia = HX.ia;
  if (!ia) { el.hidden = true; return; }
  const m = ia.modelos || {};
  const mods = ['auto', 'sentencia'].filter(k => m[k]).map(k => `${k === 'auto' ? 'Autos' : 'Sentencias'}: ${m[k].modelo} (esfuerzo ${m[k].esfuerzo})`).join(' · ');
  let txt, cls, tip;
  if (ia.modo === 'simulado') { txt = 'Modo simulado · sin llamadas a la API'; cls = 'is-sim'; tip = (ia.automatico ? 'Sin ANTHROPIC_API_KEY en .env' : 'HARNESS_IA_MODO=simulado') + ': la redacción la hace un cliente simulado; no se gastan tokens.'; }
  else if (ia.listo) { txt = 'Vía API de Anthropic'; cls = 'is-api'; tip = mods + ` · instrucciones ${ia.version_instrucciones || ''}`; }
  else { txt = 'Modo API sin clave'; cls = 'is-warn'; tip = ia.falta || ''; }
  el.hidden = false; el.className = 'hx-ia ' + cls; el.textContent = txt; el.title = tip;
}

// Ruta de Continuar: migas con deshacer / reiniciar y acceso directo al FIN.
function hxPaintRoute() {
  const box = hEl('hx-route'); if (!box) return;
  const d = HX.data;
  if (HX.modo !== 'continuacion' || !d) { box.hidden = true; box.innerHTML = ''; return; }
  const steps = d.ruta || [];
  const fin = Object.values(HX.opts).find(o => o.grupo === 'fin');
  box.hidden = false;
  const chips = steps.map(s => `<li><button type="button" onclick="hxOpenHyp('${hEsc(s.nodeId)}', ${Number(s.paso)})"
      title="${hEsc(hDate(s.fecha))}${s.aceptada ? ' · providencia aceptada' : ''}${s.confirmada ? ' · confirmada fuera del orden' : ''}">
      <span>${Number(s.paso)}</span>${hEsc(hNice(s.actividad))}</button></li>`).join('');
  const finChip = fin ? `<li class="is-fin"><button type="button" onclick="hxChooseId('${hEsc(fin.nodeId)}')"><span>FIN</span>Redactar el cierre</button></li>` : '';
  const list = (chips || finChip) ? `<span class="hx-route__label">Ruta</span><ol class="hx-route__steps">${chips}${finChip}</ol>` : '';
  const hint = steps.length ? '' : `<span class="hx-route__hint">Haga clic en una actividad siguiente: en la hoja, <b>Aceptar y avanzar</b> la agrega al recorrido.</span>`;
  const actions = steps.length ? `<div class="hx-route__actions">
      <button type="button" class="vis-ctrl-btn" onclick="hxUndo()" ${HX.busy ? 'disabled' : ''}>↶ Deshacer</button>
      <button type="button" class="vis-ctrl-btn" onclick="hxClearRoute()" ${HX.busy ? 'disabled' : ''}>Reiniciar</button></div>` : '';
  box.innerHTML = list + hint + actions;
}

function hxSetMode(m) {
  if (!HX.file || !HX.overview) return;
  if (m === 'validacion') return hxVerify();
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  hxSheetClose();
  HX.modo = m; HX.n = null;
  if (m === 'real') {
    HX.req++; HX.busy = false;
    HX.data = null; HX.opts = {}; HX.post = {}; HX.hyp = {};
    const c = wfState.causa;
    wfState.highlight = c ? new Set(Object.keys(c.seqByNode || {})) : null;
    hxPaintTop();
    if (typeof wfRerenderKeepView === 'function') wfRerenderKeepView();
    return;
  }
  hxLoad();
}

// Verificar: el primer clic oculta la última actuación; cada clic siguiente retrocede una más.
function hxVerify() {
  const cuts = hxCuts(); if (!cuts.length || HX.busy) return;
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  hxSheetClose();
  if (HX.modo !== 'validacion' || HX.n == null) HX.n = cuts[cuts.length - 1];
  else {
    const prev = cuts.filter(c => c < HX.n);
    if (!prev.length) { hStatus('Ya está en la primera actuación desde la que se puede verificar.'); return; }
    HX.n = prev[prev.length - 1];
  }
  HX.modo = 'validacion';
  hxLoad();
}
function hxForward() {
  if (HX.busy) return;
  const next = hxCuts().find(c => c > HX.n);
  if (!next) return hxSetMode('real');
  hxSheetClose();
  HX.n = next; hxLoad();
}

function hxUndo() { if (HX.ruta.length && !HX.busy) { HX.ruta.pop(); HX.aceptadas.pop(); hxSaveRoute(); hxSheetClose(); hxLoad(); } }
function hxClearRoute() { if (HX.ruta.length && !HX.busy) { HX.ruta = []; HX.aceptadas = []; hxSaveRoute(); hxSheetClose(); hxLoad(); } }
function hxCutRoute(paso) {   // volver a decidir desde un paso de la ruta
  if (HX.busy) return;
  HX.ruta = HX.ruta.slice(0, Math.max(0, paso - 1));
  HX.aceptadas = HX.aceptadas.slice(0, HX.ruta.length);
  hxSaveRoute();
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  hxSheetClose();
  hxLoad();
}

async function hxLoad() {
  if (!HX.file || HX.modo === 'real') return;
  const ticket = ++HX.req;
  HX.busy = true;
  hxPaintTop();
  hStatus(HX.modo === 'validacion' ? 'Ocultando lo posterior y calculando las opciones (sin IA)…'
    : HX.ruta.length ? `Reconstruyendo la ruta (${HX.ruta.length} actuación${HX.ruta.length > 1 ? 'es' : ''}) desde lo guardado, sin llamar a la API…`
    : 'Calculando las actividades siguientes (sin IA)…');
  try {
    const q = new URLSearchParams({ file: HX.file, modo: HX.modo, limite: '400' });
    if (HX.modo === 'validacion') q.set('corte', 'seq:' + HX.n);
    if (HX.modo === 'continuacion' && HX.ruta.length) {
      q.set('ruta', HX.ruta.join(','));
      const a = hAccepted(); if (a) q.set('aceptadas', a);
    }
    const d = await hFetch('/api/harness/opciones?' + q.toString());
    if (ticket !== HX.req) return;                       // llegó otra selección mientras tanto
    HX.data = d;
    HX.opts = {}; (d.opciones || []).forEach(o => { HX.opts[o.nodeId] = o; });
    HX.post = {}; (d.posteriores || []).forEach(o => { if (!HX.opts[o.nodeId]) HX.post[o.nodeId] = o; });
    HX.antNodes = new Set(); HX.antSeqs = new Set(); HX.realNodes = new Set(); HX.seqByNode = {}; HX.hyp = {};
    const route = d.ruta || [];
    (d.antecedentes || []).forEach(s => {
      HX.antSeqs.add(s.seq);
      if (!s.nodeId) return;
      HX.antNodes.add(s.nodeId);
      const r = s.hipotetica ? route.find(x => x.seq === s.seq) : null;
      if (r) (HX.hyp[s.nodeId] = HX.hyp[s.nodeId] || []).push(r);
      else HX.realNodes.add(s.nodeId);
      (HX.seqByNode[s.nodeId] = HX.seqByNode[s.nodeId] || []).push(s.seq);
    });
    wfState.highlight = new Set(HX.antNodes);
    HX.busy = false;
    hxPaintTop();
    hStatus((HX.note ? HX.note + ' ' : '') + hxSummary(d));
    HX.note = '';
    if (typeof wfRerenderKeepView === 'function') wfRerenderKeepView();
  } catch (e) {
    if (ticket !== HX.req) return;
    HX.busy = false;
    if (HX.modo === 'continuacion' && HX.ruta.length) {   // la última actuación de la ruta ya no se puede reconstruir
      HX.ruta.pop(); HX.aceptadas.pop(); hxSaveRoute();
      HX.note = `No se pudo reconstruir la última actuación de la ruta (${e.message}): se quitó.`;
      return hxLoad();
    }
    hxPaintTop();
    hStatus('No se pudieron calcular las opciones: ' + e.message);
  }
}

function hxSummary(d) {
  const sim = hSim() ? ' (modo simulado: sin llamadas a la API)' : '';
  if (HX.modo === 'validacion')
    return `Verificar: se ocultaron las últimas ${d.ocultas} actuaciones; la decisión se toma al ${hDate(d.fecha_decision)}. ` +
      `Haga clic en la actividad que dictaría ahora: solo ese clic redacta con IA${sim}. Cada clic en Verificar retrocede una actuación.`;
  if (d.fin_disponible)
    return 'El proceso ya puede concluir: haga clic en el evento FIN para redactar el cierre, o siga con otra actividad.';
  return (d.ruta && d.ruta.length ? `Ruta de ${d.ruta.length} actuaciones aceptadas · ` : '') +
    `Próxima decisión al ${hDate(d.fecha_decision)}. Haga clic en una actividad siguiente para redactarla${sim}; la hoja permite «Aceptar y avanzar».`;
}
function hxSub() {
  const d = HX.data || {};
  if (HX.modo === 'validacion') return `Verificar · tras ${HX.n} de ${hTotal()} actuaciones · decisión al ${hDate(d.fecha_decision)}`;
  return `Continuar${HX.ruta.length ? ` · tras ${HX.ruta.length} actuaciones aceptadas` : ''} · ${hDate(d.fecha_decision)}`;
}

// ── Ventana pequeña sobre el diagrama (motivos, informativas) ─────────
function hxModal(title, sub, html, wide) {
  const modal = hEl('wf-modal'); if (!modal) return null;
  hEl('wf-modal-title').textContent = title;
  hEl('wf-modal-sub').textContent = sub;
  const body = hEl('wf-modal-body');
  body.innerHTML = html;
  const box = modal.querySelector('.wf-modal__box');
  if (box) { box.classList.toggle('is-wide', !!wide); box.scrollTop = 0; }
  if (typeof wfModalShow === 'function') wfModalShow(modal); else modal.style.display = 'flex';
  return body;
}
function hxTab(name) {
  document.querySelectorAll('#wf-modal-body .hx-tabs [data-tab]').forEach(b => {
    const on = b.dataset.tab === name;
    b.classList.toggle('active', on); b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('#wf-modal-body .hx-panel').forEach(p => { p.hidden = p.dataset.panel !== name; });
}

// ── Elegir una actividad ─────────────────────────────────────────────
function hxChooseId(id) { const o = hxPick(id); if (o) { if (typeof wfCloseActivity === 'function') wfCloseActivity(); hxChoose(o); } }
function hxChoose(o) {
  if (o.grupo === 'transversal') return hxOpenInfo(o);
  if (o.grupo === 'fin' && HX.modo === 'validacion') return hxOpenFinVerify();
  const q = hxGenParams(o, o.procede === false);
  if (HX.sheets[hxKeyOf(q)]) return hxGenerate(o, q);            // ya redactada: se abre sin consultar
  if (o.procede === false) return hxOpenBlocked(o);
  hxGenerate(o, q);
}
function hxConfirm(id) {
  const o = hxPick(id); if (!o) return;
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  hxGenerate(o, hxGenParams(o, true));
}
function hxGenParams(o, confirmar) {
  const q = { file: HX.file, modo: HX.modo, opcion: o.nodeId };
  if (HX.modo === 'validacion') q.corte = 'seq:' + HX.n;
  if (HX.modo === 'continuacion' && HX.ruta.length) {
    q.ruta = HX.ruta.join(',');
    const a = hAccepted(); if (a) q.aceptadas = a;
  }
  if (confirmar) q.confirmar = '1';
  return q;
}
const hxKeyOf = q => [q.file, q.modo, q.corte || '', q.ruta || '', q.aceptadas || '', q.opcion].join('|');
function hxKicker() {
  const d = HX.data || {};
  if (HX.modo === 'validacion') return `Verificar · tras ${HX.n} de ${hTotal()} actuaciones · ${hDate(d.fecha_decision)}`;
  return `Continuar · ${HX.ruta.length ? `paso ${HX.ruta.length + 1} de la ruta` : 'primer paso de la ruta'} · ${hDate(d.fecha_decision)}`;
}

// Única función que llama a /api/harness/generar. Una clave = una solicitud: un segundo clic
// mientras se redacta solo vuelve a mostrar la espera; repetir después abre lo ya recibido.
async function hxGenerate(o, q, extra) {
  const key = hxKeyOf(q);
  const ctx = { kicker: hxKicker(), ruta: q.ruta || '', modo: q.modo, ...(extra || {}) };
  HX.last = { o, q, extra };
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  if (HX.sheets[key]) return hxShowSheet(HX.sheets[key], key, ctx);
  hxSheetLoading(key, o, ctx);
  if (HX.pend.has(key)) return;
  HX.pend.add(key);
  try {
    const s = await hFetch('/api/harness/generar?' + new URLSearchParams(q).toString(), { method: 'POST' });
    HX.sheets[key] = s;
    if (HX.sheetKey === key) hxShowSheet(s, key, HX.sheetCtx || ctx);
    else hStatus(`Lista la providencia de «${hName(o)}»: vuelva a hacer clic en la actividad para abrirla (se lee de la caché).`);
  } catch (e) {
    if (e.status === 409 && e.body && e.body.requiere_confirmacion) {
      if (HX.sheetKey === key) hxSheetClose();
      hxOpenBlocked(o, e.body.motivos);
    } else if (HX.sheetKey === key) hxSheetError(e);
    else hStatus(`No se pudo redactar «${hName(o)}»: ${e.message}`);
  } finally {
    HX.pend.delete(key);
  }
}
function hxRetry() { const l = HX.last; if (l) hxGenerate(l.o, l.q, l.extra); }

// La actividad no procede (COGEP o flujo): motivo con su artículo; solo se redacta si el juez confirma.
function hxOpenBlocked(o, motivos) {
  const reqs = motivos && motivos.length ? motivos : (o.precondiciones || []).filter(c => c.cumple === false);
  const best = HX.data && HX.data.recomendada;
  const art = a => (a ? `<span class="hx-art">${hEsc(a)}${/COGEP|COFJ|Flujo/i.test(a) ? '' : ' COGEP'}</span>` : '');
  hxModal(hName(o), hxSub(), `<article class="wfx hx-just">
      <div class="hx-verdict" style="--c:var(--warn)"><b>No procede en este punto</b>
        <span>${o.grupo === 'posterior' ? 'fuera del orden del flujo' : 'según el COGEP y el flujo'}</span></div>
      <ul class="hx-reqs">${reqs.map(c => `<li class="hx-req is-bad"><span class="hx-req__ic">✕</span>
        <div>${hEsc(c.descripcion)} ${art(c.articulo)}${c.evidencia ? `<small>${hEsc(c.evidencia)}</small>` : ''}</div></li>`).join('')
        || `<li class="hx-req is-bad"><span class="hx-req__ic">✕</span><div>${hEsc((o.bloqueos || []).join('; ') || 'Bloqueada por los antecedentes.')}</div></li>`}</ul>
      ${o.flujo_detalle ? `<p class="hx-text">${hEsc(o.flujo_detalle)}</p>` : ''}
      ${best && best.nodeId !== o.nodeId ? `<p class="hx-text">Lo mejor sustentado ahora, según el flujo: «${hEsc(hNice(best.actividad))}».</p>` : ''}
      <p class="hx-text">Si de todos modos la quiere, se redacta solo con su confirmación${hSim() ? ' (modo simulado: sin llamada a la API)' : ': es una llamada a la API'}.</p>
      <div class="hx-actions">
        <button type="button" class="hx-cta" onclick="hxConfirm('${hEsc(o.nodeId)}')">Generar de todos modos</button>
        <button type="button" class="vis-ctrl-btn" onclick="wfCloseActivity()">Cancelar</button>
      </div>
    </article>`, true);
}
// Transversal: informativa, no se elige.
function hxOpenInfo(o) {
  hxModal(hName(o), hxSub(), `<article class="wfx">
      <div class="hx-verdict" style="--c:var(--cyan)"><b>Actividad de apoyo</b><span>informativa · no se elige</span></div>
      <p class="wfx-lead">Puede ocurrir en cualquier etapa y no la cambia (constancias, avisos, escritos). No se redacta desde el diagrama: la IA redacta la actuación siguiente del flujo o la que lleva al FIN.</p>
      ${(o.articulos || []).length ? `<div>${o.articulos.map(a => `<span class="hx-art">${hEsc(a)} COGEP</span>`).join(' ')}</div>` : ''}
      ${o.flujo_detalle ? `<p class="hx-text">${hEsc(o.flujo_detalle)}</p>` : ''}
    </article>`, false);
}
function hxOpenFinVerify() {
  hxModal('Fin del proceso', hxSub(), `<article class="wfx">
      <div class="hx-verdict" style="--c:var(--t3)"><b>Se redacta en Continuar</b></div>
      <p class="wfx-lead">En Verificar se decide solo la actuación siguiente al punto elegido. El cierre del proceso se redacta en Continuar.</p>
      <div class="hx-actions"><button type="button" class="vis-ctrl-btn" onclick="hxSetMode('continuacion')">Ir a Continuar</button></div>
    </article>`, false);
}
// Actividad que no se puede elegir en este punto: por qué, según el flujo.
function hxOpenLocked(id) {
  const d = HX.data; if (!d) return;
  const node = (wfState.data.nodes || []).find(n => n.id === id) || {};
  if (node.kind === 'event') return hxOpenLockedEnd(node);
  const stage = (wfState.data.stages || []).find(s => s.id === node.stage);
  const same = Object.values(HX.opts).find(o => (o.actividad || '').trim().toUpperCase() === (node.label || '').trim().toUpperCase());
  const cutN = hStageNum(d.etapa_corte), unl = d.etapa_desbloqueada ? hStageNum(d.etapa_desbloqueada) : null;
  const sN = stage ? hStageNum(stage.numero || stage.label) : null;
  let why;
  if (sN && cutN && hCmp(sN, cutN) < 0) why = `Pertenece a ${hStage(stage.label)}, una etapa ya superada: el proceso no retrocede.`;
  else if (sN && unl && hCmp(sN, unl) > 0) why = `Pertenece a ${hStage(stage.label)}, posterior a la etapa que corresponde ahora.`;
  else if (!stage) why = 'Es una actividad de apoyo: informativa, no se elige desde el diagrama.';
  else if (same && same.nodeId !== id) why = 'El diagrama repite esta actividad: se elige desde una sola de sus copias.';
  else why = 'No es una actuación que se decida en este punto del flujo.';
  const extra = same && same.nodeId !== id
    ? `<p class="hx-text">La misma actividad está disponible ${same.grupo === 'transversal' ? 'como actividad de apoyo' : 'en la etapa que corresponde'}.</p>
       <div class="hx-actions"><button type="button" class="vis-ctrl-btn" onclick="hxChooseId('${hEsc(same.nodeId)}')">${same.grupo === 'transversal' ? 'Ver esa actividad' : 'Redactarla con IA'}</button></div>` : '';
  hxModal(hNice(node.label || 'Actividad'), hxSub(), `<article class="wfx">
      <div class="hx-verdict" style="--c:var(--t3)"><b>No disponible en este punto</b></div>
      <p class="wfx-lead">${hEsc(why)}</p>${extra}
    </article>`, false);
}
// Evento FIN aún no alcanzable: qué actuaciones conducen a él.
function hxOpenLockedEnd(node) {
  if ((node.eventType || '').toLowerCase() !== 'end') return;
  const byId = {}; (wfState.data.nodes || []).forEach(n => { byId[n.id] = n; });
  const from = [...new Set((wfState.data.flows || []).filter(f => f.target === node.id && byId[f.source])
    .map(f => hNice(byId[f.source].label)))].sort();
  if (HX.modo === 'validacion') return hxOpenFinVerify();
  hxModal('Fin del proceso', hxSub(), `<article class="wfx">
      <div class="hx-verdict" style="--c:var(--t3)"><b>Aún no disponible</b></div>
      <p class="wfx-lead">El proceso aún no puede concluir: la última actuación no conduce a este evento FIN.${from.length ? ' Llegan a él:' : ''}</p>
      ${from.length ? `<ul class="hx-plain">${from.map(f => `<li>${hEsc(f)}</li>`).join('')}</ul>` : ''}
    </article>`, false);
}

// Actuación de la ruta: su providencia aceptada (se relee de la caché del servidor, sin tokens).
function hxOpenHyp(id, paso) {
  const route = (HX.data && HX.data.ruta) || [];
  const list = route.filter(r => r.nodeId === id);
  const r = (paso && route.find(x => x.paso === paso)) || list[list.length - 1];
  if (!r) return;
  const kicker = `Continuar · paso ${r.paso} de la ruta · aceptada`;
  if (r.generacion) {
    const q = { file: HX.file, modo: 'continuacion', opcion: r.nodeId };
    const prev = HX.ruta.slice(0, r.paso - 1);
    if (prev.length) { q.ruta = prev.join(','); const a = hAccepted(HX.aceptadas.slice(0, r.paso - 1)); if (a) q.aceptadas = a; }
    if (r.confirmada) q.confirmar = '1';
    return hxGenerate({ nodeId: r.nodeId, actividad: r.actividad, grupo: r.grupo }, q, { aceptadaEn: r.paso, kicker });
  }
  hxModal(hNice(r.actividad), `Paso ${r.paso} de la ruta · ${hDate(r.fecha)}`, `<article class="wfx">
      <div class="hx-verdict" style="--c:var(--t3)"><b>Sin providencia aceptada</b><span>se usó su señal mínima como antecedente</span></div>
      <p class="hx-text">${hEsc(r.senal || '')}</p>
      <div class="hx-actions"><button type="button" class="vis-ctrl-btn" onclick="hxCutRoute(${Number(r.paso)})">↶ Decidir de nuevo desde este paso</button></div>
    </article>`, true);
}

// ── Providencia real ya dictada (clic en una actividad cumplida) ──────
async function hxLoadProv(seq, el) {
  const file = HX.file || (wfState.causa && wfState.causa.file);
  if (!file || !el) return;
  const key = file + '|' + seq;
  let d = HX.provs[key];
  if (!d) {
    try {
      d = await hFetch(`/api/harness/providencia?file=${encodeURIComponent(file)}&seq=${encodeURIComponent(seq)}`);
      HX.provs[key] = d;
    } catch (e) {
      if (el.isConnected) el.innerHTML = `<p class="wf-status">No se pudo leer la providencia: ${hEsc(e.message)}</p>`;
      return;
    }
  }
  if (el.isConnected) el.innerHTML = hxProvHtml(d);
}
function hxProvHtml(d) {
  const meta = [`Paso ${d.seq}`, d.id_providencia ? `IdProvidencia ${d.id_providencia}` : '', hNice(d.tipo), hDate(d.fecha)].filter(Boolean).join(' · ');
  let body;
  if (typeof d.html === 'string' && d.html.trim()) body = `<div class="hx-paper__html">${d.html}</div>`;
  else if (d.texto) body = `<div class="hx-paper__text">${hEsc(d.texto)}</div>`;
  else body = '';
  return `<div class="hx-prov">
      <p class="hx-meta">${hEsc(meta)}${d.fuente ? ` · ${hEsc(d.fuente)}` : ''}</p>
      ${body ? `<article class="hx-paper hx-paper--real"><p class="hx-paper__stamp is-real">Providencia dictada · ${hEsc(hNice(d.nombre))}</p>${body}</article>`
             : '<p class="hx-empty">El expediente no trae el texto ni el PDF de esta actuación: consta su registro (número, nombre y fecha).</p>'}
      <div class="hx-actions">${d.pdf ? `<a class="vis-ctrl-btn" href="${hEsc(d.pdf)}" target="_blank" rel="noopener">Abrir PDF ↗</a>` : ''}</div>
      <p class="wf-muted">Providencia ya dictada: se muestra sin llamar a la IA.</p>
    </div>`;
}

// ════════════════════════════════════════════════════════════════════
//  LA HOJA — documento a la izquierda; confianza, justificación y camino
//  a la derecha. Ventana grande, fija sobre la página.
// ════════════════════════════════════════════════════════════════════
// <main> crea su propio contexto de apilamiento (z-index: 1): dentro de él la ventana quedaría bajo
// el header. Se cuelga de <body> la primera vez que se abre.
function hxToBody(dlg) { if (dlg && dlg.parentNode !== document.body) document.body.appendChild(dlg); }
function hxSheetShow(title, kicker) {
  const dlg = hEl('hx-sheet'); if (!dlg) return;
  hxToBody(dlg);
  hEl('hx-sheet-title').textContent = title || '';
  hEl('hx-sheet-kicker').textContent = kicker || '';
  if (dlg.hidden) {
    dlg.hidden = false;
    document.body.classList.add('hx-lock');
    const box = dlg.querySelector('.hx-sheet'); if (box) box.focus();
  }
}
function hxSheetClose() {
  const dlg = hEl('hx-sheet'); if (!dlg) return;
  hxSubClose();
  dlg.hidden = true;
  HX.sheet = null; HX.sheetKey = null; HX.sheetCtx = null;
  document.body.classList.remove('hx-lock');
}
function hxSheetLoading(key, o, ctx) {
  HX.sheetKey = key; HX.sheet = null; HX.sheetCtx = ctx;
  hEl('hx-sheet-chips').innerHTML = '';
  hEl('hx-sheet-body').innerHTML = `<div class="hx-wait" role="status">
      <span class="hx-spin" aria-hidden="true"></span>
      <p>Redactando ${o.grupo === 'fin' ? 'el cierre del proceso' : 'la providencia'}…</p>
      <small>${hSim() ? 'Modo simulado: no se llama a la API.' : 'Una sola llamada a la API; si vuelve a elegirla, se lee de la caché.'}</small>
    </div>`;
  hxSheetShow(hName(o), ctx.kicker);
}
function hxSheetError(e) {
  const b = e.body || {};
  hEl('hx-sheet-body').innerHTML = `<div class="hx-wait is-error" role="alert">
      <p><b>No se pudo redactar la providencia.</b></p>
      <p>${hEsc(e.message)}</p>
      ${b.codigo ? `<small>Código: ${hEsc(b.codigo)}</small>` : ''}
      <div class="hx-actions"><button type="button" class="vis-ctrl-btn" onclick="hxRetry()">Reintentar</button></div>
    </div>`;
}

function hxShowSheet(s, key, ctx) {
  ctx = ctx || {};
  HX.sheetKey = key; HX.sheet = s; HX.sheetCtx = ctx;
  const a = s.actividad || {};
  const m = s.modelo || {}, uso = m.uso || {};
  const chips = [];
  if (s.simulado) chips.push('<span class="hx-chip hx-chip--sim">IA simulada · sin llamada a la API</span>');
  chips.push(s.desde_cache ? '<span class="hx-chip">Desde la caché · 0 tokens</span>'
                           : `<span class="hx-chip">${s.simulado ? 'Recién redactada' : '1 llamada a la API'}</span>`);
  if (m.respondio) chips.push(`<span class="hx-chip" title="Pedido: ${hEsc(m.pedido)} · instrucciones ${hEsc(m.instrucciones)}">${hEsc(m.respondio)} · esfuerzo ${hEsc(m.esfuerzo)}</span>`);
  if (uso.input_tokens != null) {
    // En una hoja de la caché, los tokens son los que gastó la redacción original (esta vez: 0).
    const n = `${uso.estimado ? '≈ ' : ''}${Number(uso.input_tokens).toLocaleString('es')} + ${Number(uso.output_tokens || 0).toLocaleString('es')} tokens`;
    const tip = (uso.estimado ? 'Estimación del modo simulado (caracteres ÷ 4). ' : '') + 'Tokens de entrada + salida'
      + (uso.cache_read_input_tokens ? ` · ${uso.cache_read_input_tokens} leídos de la caché del prompt` : '')
      + (s.desde_cache ? ' que gastó la redacción original; volver a abrirla no gasta tokens.' : '.');
    chips.push(`<span class="hx-chip" title="${hEsc(tip)}">${s.desde_cache ? 'Redacción original: ' : ''}${n}</span>`);
  }
  if (a.procede === false) chips.push('<span class="hx-chip hx-chip--warn">Confirmada: no procedía</span>');
  hEl('hx-sheet-chips').innerHTML = chips.join('');
  hEl('hx-sheet-body').innerHTML = `<div class="hx-sheet__cols">
      <section class="hx-sheet__main" aria-label="Documento">${hxSheetMain(s, ctx)}</section>
      <aside class="hx-sheet__side" aria-label="Explicación">${hxConfBox(s)}${hxJustBox(s)}${hxPathBox(s)}</aside>
    </div>`;
  hxSheetShow(hName(a), ctx.kicker);
}

function hxPaper(s) {
  const text = hEsc(s.documento || '').replace(/\[[^\]\n]{1,160}\]/g, x => `<mark class="hx-gap">${x}</mark>`);
  return `<article class="hx-paper" aria-label="Providencia generada">
      <p class="hx-paper__stamp">Borrador generado por IA · requiere revisión humana</p>
      <div class="hx-paper__text">${text}</div>
      <div class="hx-paper__sign" aria-label="Espacio para la firma"><span></span><small>Firma: ${s.firma === 'secretaría' ? 'secretaría' : 'juez'}</small></div>
    </article>`;
}

function hxSheetMain(s, ctx) {
  const a = s.actividad || {};
  const actions = ['<button type="button" class="vis-ctrl-btn" onclick="hxCopy(this)">Copiar</button>'];
  let foot = '';
  if (s.modo === 'continuacion') {
    if (ctx.aceptadaEn) {
      foot = `<p class="hx-note">Aceptada como paso ${hEsc(ctx.aceptadaEn)} de la ruta: es antecedente de lo que sigue.</p>`;
      actions.push(`<button type="button" class="vis-ctrl-btn" onclick="hxCutRoute(${Number(ctx.aceptadaEn)})">↶ Decidir de nuevo desde este paso</button>`);
    } else if (a.grupo === 'fin') {
      foot = '<p class="hx-note">Cierre del proceso: la ruta termina en el evento FIN.</p>';
    } else {
      const vigente = HX.modo === 'continuacion' && (ctx.ruta || '') === HX.ruta.join(',');
      actions.unshift(`<button type="button" class="hx-cta" onclick="hxAccept()" ${vigente ? '' : 'disabled'}
        title="${vigente ? 'Agrega esta actividad al recorrido; su texto será antecedente de la siguiente' : 'La ruta cambió desde que se redactó: vuelva a elegir la actividad'}">Aceptar y avanzar →</button>`);
    }
  }
  const faltan = s.datos_faltantes || [];
  const gaps = faltan.length ? `<div class="hx-gaps"><b>Datos por completar</b>${faltan.map(f => `<mark class="hx-gap">${hEsc(f)}</mark>`).join(' ')}</div>` : '';
  const unk = (s.seudonimos_desconocidos || []).length
    ? `<p class="hx-warnline">El texto trae marcadores sin correspondencia (${hEsc(s.seudonimos_desconocidos.join(', '))}): complételos antes de usarlo.</p>` : '';
  const gen = `<div data-doc="gen">${hxPaper(s)}<div class="hx-sheet__actions">${actions.join('')}</div>${gaps}${unk}${foot}</div>`;
  if (s.modo !== 'validacion') return gen;
  return hxRealBanner(s) + `<div class="hx-seg hx-seg--doc" role="tablist" aria-label="Documento que se muestra">
      <button type="button" role="tab" data-dtab="gen" class="active" aria-selected="true" onclick="hxDocTab('gen')">Generada</button>
      <button type="button" role="tab" data-dtab="real" aria-selected="false" onclick="hxDocTab('real')" ${s.real ? '' : 'disabled'}>Real del juzgado</button>
    </div>` + gen + `<div data-doc="real" hidden>${hxRealPanel(s)}</div>`;
}
function hxDocTab(which) {
  document.querySelectorAll('#hx-sheet-body [data-dtab]').forEach(b => {
    const on = b.dataset.dtab === which; b.classList.toggle('active', on); b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('#hx-sheet-body [data-doc]').forEach(p => { p.hidden = p.dataset.doc !== which; });
}

// Verificar: ¿eligió lo que dictó el juzgado? Si no, se dice cuál fue.
function hxRealBanner(s) {
  const r = s.real;
  if (!r) return '<div class="hx-banner" style="--c:var(--t3)"><span aria-hidden="true">i</span><p>No hay una providencia real posterior con la cual comparar.</p></div>';
  const nx = r.siguiente;
  const elegida = hEsc(hName(s.actividad));
  const parecido = s.comparacion && s.comparacion.efectividad != null ? ` Parecido con la real: <b>${hPct(s.comparacion.efectividad)}</b>.` : '';
  if (!r.difiere)
    return `<div class="hx-banner" style="--c:var(--ok)"><span aria-hidden="true">✓</span><p>Eligió lo mismo que dictó el juzgado: «${elegida}»${nx ? ` (paso ${hEsc(nx.seq)}, ${hEsc(hDate(nx.fecha))})` : ''}.${parecido}</p></div>`;
  const real = nx ? `«${hEsc(hNice(nx.actividad || nx.nombre))}» (paso ${hEsc(nx.seq)}, ${hEsc(hDate(nx.fecha))})` : 'ninguna actuación decisiva';
  const later = r.relacion === 'misma_opcion' && r.seq && (!nx || r.seq !== nx.seq)
    ? ` La actividad que eligió consta después, en el paso ${hEsc(r.seq)}: es la que muestra «Real del juzgado».`
    : ' «Real del juzgado» muestra lo que se dictó.';
  return `<div class="hx-banner" style="--c:var(--warn)"><span aria-hidden="true">≠</span><p>Eligió «${elegida}», distinta de lo que dictó el juzgado a continuación: ${real}.${later}${parecido}</p></div>`;
}
function hxRealPanel(s) {
  const r = s.real; if (!r) return '';
  const meta = [r.seq ? `Paso ${r.seq}` : '', hNice(r.nombre), hDate(r.fecha), r.id_providencia ? `IdProvidencia ${r.id_providencia}` : ''].filter(Boolean).join(' · ');
  let body;
  if (typeof r.html === 'string' && r.html.trim()) body = `<div class="hx-paper__html">${r.html}</div>`;
  else if (r.texto) body = `<div class="hx-paper__text">${hEsc(r.texto)}</div>`;
  else body = '<p class="hx-empty">El expediente no trae el texto de esta actuación.</p>';
  return `<p class="hx-meta">${hEsc(meta)}</p>
    <article class="hx-paper hx-paper--real"><p class="hx-paper__stamp is-real">Providencia real del juzgado</p>${body}</article>
    <div class="hx-sheet__actions">${r.pdf ? `<a class="vis-ctrl-btn" href="${hEsc(r.pdf)}" target="_blank" rel="noopener">Abrir PDF ↗</a>` : ''}</div>`;
}

function hxConfBox(s) {
  const c = s.confianza || {}, comp = c.componentes || {};
  const pct = c.porcentaje;
  const rows = ['requisitos', 'articulos', 'practica', 'parecido'].map(k => {
    const v = comp[k] || {};
    if (!v.disponible)
      return `<tr class="is-off"><td>${H_COMP[k]}<small>${hEsc(H_NA[k])}</small></td><td class="num">—</td><td class="num">${hNum(v.peso)}</td><td class="num">—</td></tr>`;
    return `<tr><td>${H_COMP[k]}<small>${hEsc(hCompNote(k, v))}</small></td><td class="num">${hPct(v.valor)}</td>
      <td class="num" title="Peso nominal ${hNum(v.peso)} · efectivo ${hNum(v.peso_efectivo)}">${hNum(v.peso)}<em>→ ${hNum(v.peso_efectivo)}</em></td>
      <td class="num">${Math.round((v.aporte || 0) * 100)}</td></tr>`;
  }).join('');
  return `<section class="hx-box" aria-labelledby="hx-conf-t">
      <h3 class="hx-box__title" id="hx-conf-t">Confianza</h3>
      <div class="hx-conf"><b>${pct == null ? '—' : pct + '%'}</b><span>sustento verificable del borrador, calculado por el código</span></div>
      <div class="hx-meter" role="img" aria-label="Confianza ${pct == null ? 'no disponible' : pct + ' por ciento'}"><i style="width:${pct || 0}%"></i></div>
      <details class="hx-calc"><summary>Cómo se calcula</summary>
        <p class="hx-formula">${hEsc(c.formula || 'C = Σ wᵢ·cᵢ / Σ wᵢ')}</p>
        <table>
          <thead><tr><th>Componente</th><th class="num">Valor</th><th class="num">Peso</th><th class="num">Aporte</th></tr></thead>
          <tbody>${rows}</tbody>
          <tfoot><tr><td>Confianza</td><td class="num" colspan="3">${pct == null ? '—' : pct + '%'}</td></tr></tfoot>
        </table>
        <p class="hx-note">Los componentes no disponibles no cuentan ni restan: su peso se reparte entre los demás (peso efectivo). La cifra mide el sustento verificable del borrador, no la probabilidad de que se firme; los datos entre corchetes se listan aparte.</p>
      </details>
    </section>`;
}
function hCompNote(k, v) {
  if (k === 'requisitos') {
    const it = v.items || [];
    return `${it.filter(i => i.valor === 1).length} de ${it.length} cumplidos o presentes`;
  }
  if (k === 'articulos') return `${v.validos} de ${v.total} existen en el COGEP y estaban entregados`;
  if (k === 'practica') {
    // El valor es el mayor de: misma actuación en la etapa, misma familia (×0,8) y lo que siguió tras la
    // misma actuación previa. Se muestran las cifras que entran, para que la nota cuadre con el valor.
    const cp = v.corpus || {}, parts = [];
    const a = cp.misma_actividad || 0, f = cp.misma_familia || 0;
    if (cp.causas) {
      parts.push(`${a} de ${cp.causas} causas dictaron esta actuación en la misma etapa`);
      if (f > a) parts.push(`${f} de ${cp.causas}, una de la misma familia (cuenta 0,8)`);
    }
    if (cp.causas_tras) parts.push(`tras la misma actuación previa, ${cp.siguieron_igual} de ${cp.causas_tras} siguieron igual`);
    if (!parts.length) return 'frecuencia en otras causas del mismo flujo';
    return parts.join(' · ') + (parts.length > 1 ? ' · se toma la mayor' : '');
  }
  if (k === 'parecido') {
    const cc = v.componentes || {};
    return Object.entries(cc).map(([x, y]) => `${H_CMP[x] || x} ${hPct(y)}`).join(' · ') || 'frente a la providencia real';
  }
  return v.descripcion || '';
}

function hxJustBox(s) {
  const items = (s.justificacion || []).map(a => `<li class="${a.existe && a.entregado ? '' : 'is-bad'}">
      <div class="hx-arts__head"><b>${hEsc(a.articulo)}</b><span>${hEsc(a.titulo || '')}</span></div>
      ${a.motivo ? `<p>${hEsc(a.motivo)}</p>` : ''}
      ${(a.avisos || []).map(x => `<p class="hx-flag">⚠ ${hEsc(x)}</p>`).join('')}
    </li>`).join('');
  const otras = (s.otras_leyes || []).length
    ? `<p class="hx-note">También menciona: ${hEsc(s.otras_leyes.map(x => `${x.articulo} ${x.ley}`).join('; '))} (fuera del COGEP; no se verifican aquí).</p>` : '';
  return `<section class="hx-box" aria-labelledby="hx-just-t">
      <div class="hx-box__head"><h3 class="hx-box__title" id="hx-just-t">Justificación</h3>
        <button type="button" class="hx-link" onclick="hxSubCogep()" ${(s.ver_cogep || []).length ? '' : 'disabled'}>Ver COGEP</button></div>
      ${items ? `<ul class="hx-arts">${items}</ul>` : '<p class="hx-note">La providencia no cita artículos del COGEP.</p>'}${otras}
    </section>`;
}

function hxPathBox(s) {
  const c = s.camino || {}, b = c.bloques || {}, et = b.etapas || [];
  const now = et.find(e => e.actual), pick = et.find(e => e.elegida);
  const acts = c.actuaciones || [], conTexto = acts.filter(x => x.texto).length;
  const req = c.requisitos || [], pres = req.filter(r => r.estado === 'presente').length;
  const arts = c.articulos || [];
  const steps = [
    ['Ubicó el bloque del proceso', `${now ? hStage(now.nombre) : 'Bloque actual'} · ${et.length} bloques${pick && now && pick !== now ? ` · eligió ${pick.numero}` : ''}`],
    ['Leyó las actuaciones previas', `${acts.length} actuaciones · ${conTexto} con texto`],
    ['Aplicó los artículos del COGEP', arts.length ? arts.join(', ') : 'sin artículos entregados'],
    ['Comprobó los elementos exigidos', req.length ? `${pres} de ${req.length} presentes, según el código` : 'sin elementos exigidos'],
  ];
  return `<section class="hx-box" aria-labelledby="hx-path-t">
      <h3 class="hx-box__title" id="hx-path-t">¿Cómo llegó a este texto?</h3>
      <ol class="hx-path">${steps.map(([t, sub], i) => `<li><button type="button" onclick="hxSubPath(${i + 1})">
          <span class="hx-path__n">${i + 1}</span>
          <span class="hx-path__t"><b>${hEsc(t)}</b><small title="${hEsc(sub)}">${hEsc(sub)}</small></span>
          <span class="hx-path__go" aria-hidden="true">›</span></button></li>`).join('')}</ol>
    </section>`;
}

function hxAccept() {
  const s = HX.sheet, ctx = HX.sheetCtx || {};
  if (!s || HX.busy || HX.modo !== 'continuacion' || (ctx.ruta || '') !== HX.ruta.join(',')) return;
  HX.ruta.push(s.actividad.nodeId); HX.aceptadas.push(s.id);
  hxSaveRoute(); hxSheetClose(); hxLoad();
}
async function hxCopy(btn) {
  const t = (HX.sheet && HX.sheet.documento) || '';
  try { await navigator.clipboard.writeText(t); }
  catch (e) {
    const ta = document.createElement('textarea'); ta.value = t; ta.setAttribute('readonly', '');
    ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); } catch (x) { /* sin portapapeles */ }
    ta.remove();
  }
  if (btn) { btn.textContent = 'Copiado ✓'; setTimeout(() => { btn.textContent = 'Copiar'; }, 1600); }
}

// ── Subventanas: cada paso del camino y «Ver COGEP» abren su fuente ──
function hxSubOpen(kicker, title, html) {
  const d = hEl('hx-sub'); if (!d) return;
  hxToBody(d);
  hEl('hx-sub-kicker').textContent = kicker || '';
  hEl('hx-sub-title').textContent = title || '';
  const body = hEl('hx-sub-body'); body.innerHTML = html; body.scrollTop = 0;
  d.hidden = false;
  const box = d.querySelector('.hx-subwin'); if (box) box.focus();
}
function hxSubClose() { const d = hEl('hx-sub'); if (d) d.hidden = true; }
function hxSubCogep() { const s = HX.sheet; if (s) hxSubOpen('Justificación', 'Artículos del COGEP', hxLawsHtml(s)); }
function hxSubPath(i) {
  const s = HX.sheet; if (!s) return;
  const k = `¿Cómo llegó a este texto? · paso ${i} de 4`;
  if (i === 1) return hxSubOpen(k, 'Ubicó el bloque del proceso', hxBlocksHtml(s));
  if (i === 2) return hxSubOpen(k, 'Leyó las actuaciones previas', hxActsHtml(s));
  if (i === 3) return hxSubOpen(k, 'Aplicó los artículos del COGEP', hxLawsHtml(s));
  return hxSubOpen(k, 'Comprobó los elementos exigidos', hxReqsHtml(s));
}

function hxBlocksHtml(s) {
  const b = (s.camino || {}).bloques || {}, et = b.etapas || [];
  const tag = (txt, cls) => `<i class="hx-tag${cls ? ' ' + cls : ''}">${txt}</i>`;
  return `<p class="hx-note">El ${hEsc(hNice(b.procedimiento || 'procedimiento'))} (flujo ${hEsc(b.flujo || '')}) avanza en ${et.length} bloques.
      La IA recibe el bloque en que está el proceso y redacta solo la actuación elegida.</p>
    <ol class="hx-blocks">${et.map(e => `<li class="hx-block${e.cumplida ? ' is-done' : ''}${e.actual ? ' is-now' : ''}${e.elegida && !e.actual ? ' is-pick' : ''}">
        <b>${hEsc(e.numero)}</b><span>${hEsc(hStageName(e.nombre))}</span>
        <div class="hx-block__tags">${e.cumplida ? tag('✓ Cumplido') : ''}${e.actual ? tag('● Aquí está el proceso', 'is-on') : ''}${e.elegida ? tag('◆ Actividad elegida', e.actual ? 'is-on' : 'is-warn') : ''}</div>
      </li>`).join('')}</ol>
    ${b.pdf ? `<div class="hx-actions"><a class="vis-ctrl-btn" href="${hEsc(b.pdf)}" target="_blank" rel="noopener">Abrir el diagrama oficial del flujo ${hEsc(b.flujo || '')} (PDF) ↗</a></div>` : ''}`;
}
function hxActsHtml(s) {
  const acts = (s.camino || {}).actuaciones || [];
  if (!acts.length) return '<p class="hx-note">No hay actuaciones previas.</p>';
  return `<p class="hx-note">Las ${acts.length} actuaciones anteriores a la decisión, en orden.${s.modo === 'validacion' ? ' En Verificar no se entrega nada posterior al punto elegido.' : ''}
      Aquí se ve el texto original; al modelo se envió seudonimizado y, si es muy extenso, recortado.</p>
    <div class="hx-acts">${acts.map(a => {
      const sub = [hDate(a.fecha), a.id_providencia ? `IdProvidencia ${a.id_providencia}` : '', hNice(a.tipo), a.especulada ? 'aceptada en la ruta' : ''].filter(Boolean).join(' · ');
      const head = `<span class="hx-act__seq${a.especulada ? ' is-hyp' : ''}">${hEsc(a.seq)}</span>
        <span class="hx-act__name"><b>${hEsc(hNice(a.nombre))}</b><small>${hEsc(sub)}</small></span>`;
      const pdf = a.pdf ? `<a class="hx-link" href="${hEsc(a.pdf)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Abrir PDF ↗</a>` : '';
      if (!a.texto) return `<div class="hx-act"><div class="hx-act__row">${head}<span class="hx-act__end">${pdf}</span></div></div>`;
      return `<details class="hx-act"><summary class="hx-act__row">${head}<span class="hx-act__end">${pdf}<i class="hx-act__more" aria-hidden="true"></i></span></summary>
          ${a.fuente ? `<p class="hx-act__src">Fuente: ${hEsc(a.fuente)}</p>` : ''}<div class="hx-act__text">${hEsc(a.texto)}</div></details>`;
    }).join('')}</div>`;
}
function hxLawsHtml(s) {
  const laws = s.ver_cogep || [];
  if (!laws.length) return '<p class="hx-note">No hay artículos que mostrar.</p>';
  const cited = new Set((s.justificacion || []).map(a => a.articulo));
  return `<p class="hx-note">Texto oficial del COGEP: los artículos entregados al modelo para esta actuación y los que citó. Cada uno abre el PDF oficial en su página.</p>` +
    laws.map(n => `<article class="hx-law">
        <div class="hx-law__head"><div><b>${hEsc(n.articulo)}</b> <span>${hEsc(n.titulo || '')}</span></div>
          <a class="hx-link" href="${hEsc(n.url)}" target="_blank" rel="noopener">PDF${n.pagina ? `, pág. ${hEsc(n.pagina)}` : ''} ↗</a></div>
        <div class="hx-block__tags">${cited.has(n.articulo) ? '<i class="hx-tag is-on">Citado</i>' : ''}${n.entregado ? '<i class="hx-tag">Entregado al modelo</i>' : '<i class="hx-tag is-warn">Citado sin haberse entregado</i>'}${(n.reformas_posteriores || []).map(f => `<i class="hx-tag is-warn">Reformado el ${hEsc(hDate(f))}, después de la actuación</i>`).join('')}</div>
        <p class="hx-law__text">${hEsc(n.texto || '')}</p>
        ${n.nota_reforma ? `<p class="hx-note">${hEsc(n.nota_reforma)}</p>` : ''}
        ${(n.notas || []).length ? `<p class="hx-note">${n.notas.map(hEsc).join('<br>')}</p>` : ''}
      </article>`).join('');
}
function hxReqsHtml(s) {
  const req = (s.camino || {}).requisitos || [];
  const icon = { presente: ['✓', 'is-ok', 'Presente'], faltan_datos: ['◐', 'is-unk', 'Con datos por completar'], ausente: ['✕', 'is-bad', 'Ausente'] };
  const pre = (((s.confianza || {}).componentes || {}).requisitos || {}).items || [];
  const precond = pre.filter(i => i.tipo === 'precondicion');
  const pIcon = v => (v === 1 ? icon.presente : v === 0 ? icon.ausente : ['?', 'is-unk', 'No verificable con los datos']);
  const clase = (s.actividad || {}).clase;
  const li = ([ic, cls, lab], desc, fuente, ev) => `<li class="hx-req ${cls}"><span class="hx-req__ic" title="${lab}">${ic}</span>
      <div><b>${hEsc(desc)}</b> ${fuente ? `<span class="hx-art">${hEsc(fuente)}</span>` : ''}<small>${lab}${ev ? ` · «${hEsc(ev.length > 220 ? ev.slice(0, 220) + '…' : ev)}»` : ''}</small></div></li>`;
  return `<p class="hx-note">Elementos que la ley exige a ${H_CLASE[clase] || 'este tipo de documento'}. El código los busca en el texto generado, sin IA.</p>
    <ul class="hx-reqs">${req.map(r => li(icon[r.estado] || icon.ausente, r.descripcion, r.fuente, r.evidencia)).join('') || '<li class="hx-note">Sin elementos exigidos para esta clase.</li>'}</ul>
    ${precond.length ? `<h4 class="hx-subhead">Requisitos procesales de la actuación</h4>
      <ul class="hx-reqs">${precond.map(p => li(pIcon(p.valor), p.descripcion, p.fuente, null)).join('')}</ul>` : ''}
    ${(s.datos_faltantes || []).length ? `<div class="hx-gaps"><b>Datos por completar en el texto</b>${s.datos_faltantes.map(f => `<mark class="hx-gap">${hEsc(f)}</mark>`).join(' ')}</div>` : ''}`;
}

// Escape cierra la ventana de arriba: subventana, hoja o ventana de la actividad.
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  const sub = hEl('hx-sub'), sheet = hEl('hx-sheet'), modal = hEl('wf-modal');
  if (sub && !sub.hidden) { hxSubClose(); e.preventDefault(); return; }
  if (sheet && !sheet.hidden) { hxSheetClose(); e.preventDefault(); return; }
  if (modal && modal.style.display === 'flex' && typeof wfCloseActivity === 'function') { wfCloseActivity(); e.preventDefault(); }
});

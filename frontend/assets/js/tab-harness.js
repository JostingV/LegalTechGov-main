// ════════════════════════════════════════════════════════════════════
//  HARNESS XAI — siguiente actuación sobre el propio diagrama BPMN
//  (determinista, sin LLM).
//  · Validación: el diagrama retrocede hasta la etapa de corte; lo posterior
//    queda oculto. La providencia se compara con la real (efectividad).
//  · Continuación: se desbloquea la etapa siguiente. El juez elige una
//    actuación y «Continuar» la agrega a una ruta especulada; así avanza
//    hasta el evento FIN, que emite la providencia de cierre con su
//    confianza y efectividad.
//  Todo el contenido dinámico se inserta escapado (hEsc) o con textContent.
// ════════════════════════════════════════════════════════════════════
const HX = {
  file: null, overview: null, modo: 'real', corte: null,
  ruta: [],                  // nodeIds elegidos en continuación (ruta especulada)
  data: null,                // respuesta de /api/harness/opciones
  opts: {}, best: null,      // nodeId → opción; nodeId de la recomendada
  antNodes: new Set(), antSeqs: new Set(), seqByNode: {}, hyp: {},
  runs: {}, req: 0, busy: false,
};

const hEsc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const hPct = v => (v == null ? '—' : Math.round(v * 100) + '%');
const hLower = s => { s = String(s || ''); return s.charAt(0).toLowerCase() + s.slice(1); };
const hNice = s => (typeof wfNice === 'function' ? wfNice(s) : String(s || ''));
const hStageNum = s => { const m = /^\s*(\d+(?:\.\d+)*)/.exec(String(s || '')); return m ? m[1].split('.').map(Number) : null; };
const hCmp = (a, b) => { for (let i = 0; i < Math.max(a.length, b.length); i++) { const d = (a[i] || 0) - (b[i] || 0); if (d) return d; } return 0; };
const hStageName = s => hNice(String(s || '').replace(/^\s*[\d.]+\s*/, ''));
const hStage = s => (s ? `${(hStageNum(s) || []).join('.')} ${hStageName(s)}` : '');
const hDate = iso => (typeof wfFecha === 'function' && iso ? wfFecha(String(iso).slice(0, 10)) : String(iso || '').slice(0, 10));
const hName = o => (o && o.grupo === 'fin' ? 'Fin del proceso' : hNice(o && o.actividad));

const H_TIER = {
  ok:  { txt: 'Recomendada',     col: '#10e98c' },
  go:  { txt: 'Procede',         col: '#00e5ff' },
  low: { txt: 'Poco sustentada', col: '#94a3b8' },
  bad: { txt: 'Bloqueada',       col: '#ff4d6d' },
};
const H_HYP = '#a78bfa';    // actuaciones especuladas
const H_FUENTE = { flujo: 'Flujo BPMN', norma: 'Norma COGEP', corpus: 'Práctica judicial', evidencia: 'Documentos' };
const H_COMP = { decision: 'Decisión', contenido: 'Contenido', normativa: 'Normativa', hechos: 'Hechos', estructura: 'Estructura' };
const H_RELACION = {
  misma_opcion: 'la misma actuación que dictó el juzgado',
  decision_real_distinta: 'la actuación que realmente dictó el juzgado',
  documento_posterior: 'un documento posterior de la misma naturaleza',
};

async function hFetch(url, opts = {}) {
  const r = await fetch(url, { credentials: 'same-origin', ...opts, headers: { Accept: 'application/json', ...(opts.headers || {}) } });
  let body = {};
  try { body = await r.json(); } catch (e) { body = {}; }
  if (!r.ok) throw new Error(body.detail || body.error || ('HTTP ' + r.status));
  return body;
}
const hEl = id => document.getElementById(id);
function hStatus(text) { const e = hEl('hx-status'); if (e) e.textContent = text || ''; }
const hRouteParam = () => (HX.modo === 'continuacion' && HX.ruta.length ? HX.ruta.join(',') : '');

// ── Interfaz con el diagrama (tab-workflow.js) ───────────────────────
function hxActive() { return !!(HX.data && HX.modo !== 'real'); }
function hxOptionOf(id) { return hxActive() ? HX.opts[id] || null : null; }
function hxIsAntecedent(id) { return HX.antNodes.has(id); }
function hxIsHyp(id) { return hxActive() && !!HX.hyp[id]; }
function hxSeqVisible(seq) { return HX.antSeqs.has(seq); }
function hxSeqByNode() { return HX.seqByNode; }
function hxTier(o) {
  if (o.procede === false) return 'bad';
  if (o.nodeId === HX.best) return 'ok';
  return o.puntaje >= 0.5 ? 'go' : 'low';
}
function hxColor(o) { return H_TIER[hxTier(o)].col; }
function hxHypColor() { return H_HYP; }
function hxNodeBadge(n, o, font) {
  const txt = (o.nodeId === HX.best ? '★ ' : '') + hPct(o.puntaje);
  const w = 16 + txt.length * 8.6, x = n.x + n.w - w + 10, y = n.y - 13;
  return `<g><rect x="${x.toFixed(1)}" y="${y}" width="${w.toFixed(1)}" height="26" rx="13" fill="${hxColor(o)}"/>
    <text x="${(x + w / 2).toFixed(1)}" y="${y + 18}" text-anchor="middle" font-family="${font}" font-size="14" font-weight="700" fill="#0a0f1d">${hEsc(txt)}</text></g>`;
}
function hxTipHtml(id, isAntecedent) {
  const o = HX.opts[id];
  if (o) {
    const t = H_TIER[hxTier(o)];
    return `<div style="margin-top:6px"><b style="color:${t.col}">${t.txt}</b> · ${hPct(o.puntaje)}</div>` +
      `<div style="color:var(--cyan);margin-top:6px">▸ Clic para ver por qué${HX.modo === 'continuacion' && o.procede !== false && o.grupo !== 'fin' ? ' y continuar' : ''}</div>`;
  }
  if (HX.hyp[id]) return `<div style="color:${H_HYP};margin-top:6px">▸ Actuación especulada (paso ${HX.hyp[id].map(r => r.paso).join(', ')} de la ruta)</div>`;
  if (isAntecedent) return '<div style="color:var(--cyan);margin-top:6px">▸ Antecedente de la causa · clic para ver el detalle</div>';
  return '<div class="wf-muted" style="margin-top:6px">No disponible en este punto · clic para ver por qué</div>';
}
function hxOpenNode(id, isAntecedent) {
  if (HX.opts[id]) return hxOpenOption(id);
  if (HX.hyp[id]) return hxOpenHyp(id);
  if (isAntecedent && typeof wfOpenActivity === 'function') return wfOpenActivity(id);
  hxOpenLocked(id);
}
function hxReset() {
  HX.data = null; HX.opts = {}; HX.best = null; HX.antNodes = new Set(); HX.antSeqs = new Set(); HX.seqByNode = {}; HX.hyp = {};
  HX.runs = {}; HX.modo = 'real'; HX.ruta = []; HX.req++;   // descarta respuestas en vuelo
  hxPaintTop();
}

// ── Causa seleccionada ───────────────────────────────────────────────
window.harnessOnCase = async function (file) {
  const top = hEl('hx-top');
  hxReset();
  HX.file = file || null; HX.overview = null;
  if (!top) return;
  if (!file) { top.hidden = true; return; }
  top.hidden = false;
  hStatus('Leyendo la trayectoria de la causa…');
  try {
    HX.overview = await hFetch('/api/harness/causa?file=' + encodeURIComponent(file));
    if (HX.file !== file) return;
    const cuts = (HX.overview.modo_validacion || {}).cortes_disponibles || [];
    const sel = hEl('hx-corte');
    sel.innerHTML = cuts.map(c => `<option value="${hEsc(c.corte)}">${hEsc(hStage(c.etapa))}</option>`).join('');
    if (cuts.length) sel.value = cuts[cuts.length - 1].corte;
    const vbtn = document.querySelector('.hx-seg [data-mode="validacion"]');
    if (vbtn) {
      vbtn.disabled = !cuts.length;
      vbtn.title = cuts.length ? 'Retroceder la causa hasta una etapa y comparar con lo que realmente se dictó'
                               : 'La causa no ha pasado de su primera etapa: no hay punto de corte que validar';
    }
    hxPaintTop();
  } catch (e) {
    hStatus('El Harness XAI no está disponible para esta causa: ' + e.message);
  }
};

function hxPaintTop() {
  document.querySelectorAll('.hx-seg [data-mode]').forEach(b => {
    const on = b.dataset.mode === HX.modo;
    b.classList.toggle('active', on); b.setAttribute('aria-checked', on ? 'true' : 'false');
  });
  const cut = hEl('hx-cut'); if (cut) cut.hidden = HX.modo !== 'validacion';
  const leg = hEl('hx-legend'); if (leg) leg.hidden = !hxActive();
  const hypLeg = hEl('hx-legend-hyp'); if (hypLeg) hypLeg.hidden = !HX.ruta.length;
  hxPaintRoute();
  if (HX.modo === 'real') {
    const o = HX.overview;
    hStatus(o ? `La causa llegó a ${hStage(o.etapa_alcanzada)}. Elija Validación para comparar con lo dictado, o Continuación para especular hasta el FIN.` : '');
  }
}

// Ruta especulada: migas con deshacer / reiniciar y acceso directo al FIN.
function hxPaintRoute() {
  const box = hEl('hx-route'); if (!box) return;
  const d = HX.data;
  if (HX.modo !== 'continuacion' || !d) { box.hidden = true; box.innerHTML = ''; return; }
  const steps = d.ruta || [];
  const fin = Object.values(HX.opts).find(o => o.grupo === 'fin');
  box.hidden = false;
  if (!steps.length) {
    box.innerHTML = `<span class="hx-route__hint">Ruta especulada vacía: abra una actividad resaltada y pulse <b>Continuar</b>.</span>`;
    return;
  }
  box.innerHTML = `<ol class="hx-route__steps">${steps.map(s =>
      `<li><button type="button" onclick="hxOpenHyp('${hEsc(s.nodeId)}', ${Number(s.paso)})" title="${hEsc(hDate(s.fecha))} · ${hPct(s.puntaje)}">
        <span>${Number(s.paso)}</span>${hEsc(hNice(s.actividad))}</button></li>`).join('')}
      ${fin ? `<li class="is-fin"><button type="button" onclick="hxOpenOption('${hEsc(fin.nodeId)}')"><span>FIN</span>Ver resolución</button></li>` : ''}
    </ol>
    <div class="hx-route__actions">
      <button type="button" class="vis-ctrl-btn" onclick="hxUndo()" ${HX.busy ? 'disabled' : ''}>↶ Deshacer</button>
      <button type="button" class="vis-ctrl-btn" onclick="hxClearRoute()" ${HX.busy ? 'disabled' : ''}>Reiniciar</button>
    </div>`;
}

function hxSetMode(m) {
  if (!HX.file) return;
  HX.modo = m;
  HX.ruta = [];
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  if (m === 'real') {
    HX.data = null; HX.opts = {}; HX.hyp = {};
    const c = wfState.causa;
    wfState.highlight = c ? new Set(Object.keys(c.seqByNode || {})) : null;
    hxPaintTop();
    if (typeof wfRerenderKeepView === 'function') wfRerenderKeepView();
    return;
  }
  hxLoad();
}

function hxContinue(id) {
  const o = HX.opts[id];
  if (!o || HX.busy || HX.modo !== 'continuacion' || o.grupo === 'fin' || o.procede === false) return;
  HX.ruta.push(id);
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  hxLoad();
}
function hxUndo() { if (HX.ruta.length && !HX.busy) { HX.ruta.pop(); hxLoad(); } }
function hxClearRoute() { if (HX.ruta.length && !HX.busy) { HX.ruta = []; hxLoad(); } }
function hxCutRoute(paso) {   // volver a decidir desde un paso de la ruta
  if (HX.busy) return;
  HX.ruta = HX.ruta.slice(0, Math.max(0, paso - 1));
  if (typeof wfCloseActivity === 'function') wfCloseActivity();
  hxLoad();
}

async function hxLoad() {
  if (!HX.file || HX.modo === 'real') return;
  const ticket = ++HX.req;
  HX.corte = HX.modo === 'validacion' ? (hEl('hx-corte') || {}).value || null : null;
  HX.busy = true;
  hxPaintTop();
  hStatus(HX.ruta.length ? `Especulando la ruta (${HX.ruta.length} actuación${HX.ruta.length > 1 ? 'es' : ''})…`
    : HX.modo === 'validacion' ? 'Retrocediendo la causa hasta el corte…' : 'Desbloqueando la etapa siguiente…');
  try {
    const q = new URLSearchParams({ file: HX.file, modo: HX.modo, limite: '400' });
    if (HX.corte) q.set('corte', HX.corte);
    if (hRouteParam()) q.set('ruta', hRouteParam());
    const d = await hFetch('/api/harness/opciones?' + q.toString());
    if (ticket !== HX.req) return;                       // llegó otra selección mientras tanto
    const all = d.opciones || [];
    d.total = all.length;
    HX.data = d;
    HX.runs = {};
    HX.opts = {}; all.forEach(o => { HX.opts[o.nodeId] = o; });
    HX.best = d.recomendada && d.recomendada.nodeId;
    HX.antNodes = new Set(); HX.antSeqs = new Set(); HX.seqByNode = {}; HX.hyp = {};
    const route = d.ruta || [];
    (d.antecedentes || []).forEach(s => {
      HX.antSeqs.add(s.seq);
      if (!s.nodeId) return;
      HX.antNodes.add(s.nodeId);
      const r = s.hipotetica ? route.find(x => x.seq === s.seq) : null;
      if (r) (HX.hyp[s.nodeId] = HX.hyp[s.nodeId] || []).push(r);
      (HX.seqByNode[s.nodeId] = HX.seqByNode[s.nodeId] || []).push(r ? 'E' + r.paso : s.seq);
    });
    wfState.highlight = new Set(HX.antNodes);
    HX.busy = false;
    hxPaintTop();
    hStatus(hxSummary(d));
    if (typeof wfRerenderKeepView === 'function') wfRerenderKeepView();
  } catch (e) {
    if (ticket !== HX.req) return;
    HX.busy = false;
    const failed = HX.ruta.length ? HX.ruta.pop() : null;   // la última actuación elegida no pudo especularse
    hxPaintTop();
    hStatus((failed ? 'No se pudo continuar con esa actuación: ' : 'No se pudieron calcular las opciones: ') + e.message);
  }
}

function hxSummary(d) {
  const rec = d.recomendada ? `Recomendada: ${hName(HX.opts[d.recomendada.nodeId] || d.recomendada)} (${hPct(d.recomendada.puntaje)}).` : '';
  if (HX.modo === 'validacion')
    return `Corte en ${hStage(d.etapa_corte)}: ${d.ocultas} actuaciones posteriores ocultas. ${d.total} opciones en el diagrama. ${rec}`;
  if (d.fin_disponible)
    return 'El proceso ya puede concluir: haga clic en el evento FIN para ver la resolución, o siga especulando.';
  const where = d.etapa_desbloqueada ? hStage(d.etapa_desbloqueada) : 'la última etapa';
  return (d.ruta && d.ruta.length ? `Ruta de ${d.ruta.length} actuaciones · próxima decisión al ${hDate(d.fecha_decision)}. ` : `Desde ${hStage(d.etapa_corte)}. `) +
    `Opciones en ${where} y transversales. ${rec}`;
}

// ── Ventana de la actividad: pestañas ────────────────────────────────
function hxModal(title, sub, html, wide) {
  const modal = hEl('wf-modal'); if (!modal) return null;
  hEl('wf-modal-title').textContent = title;
  hEl('wf-modal-sub').textContent = sub;
  const body = hEl('wf-modal-body');
  body.innerHTML = html;
  const box = modal.querySelector('.wf-modal__box');
  if (box) { box.classList.toggle('is-wide', !!wide); box.scrollTop = 0; }
  modal.style.display = 'flex';
  return body;
}
function hxTab(name) {
  document.querySelectorAll('#wf-modal-body .hx-tabs [data-tab]').forEach(b => {
    const on = b.dataset.tab === name;
    b.classList.toggle('active', on); b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('#wf-modal-body .hx-panel').forEach(p => { p.hidden = p.dataset.panel !== name; });
}
function hxSub() {
  const d = HX.data;
  if (HX.modo === 'validacion') return `Validación · corte en ${hStage(d.etapa_corte)} · ${hDate(d.fecha_decision)}`;
  return `Continuación${(d.ruta || []).length ? ` · tras ${d.ruta.length} actuaciones especuladas` : ''} · ${hDate(d.fecha_decision)}`;
}

function hxOpenOption(id) {
  const o = HX.opts[id]; if (!o) return;
  const isFin = o.grupo === 'fin';
  const html = `
    <div class="hx-tabs" role="tablist">
      <button type="button" role="tab" data-tab="just" class="active" aria-selected="true" onclick="hxTab('just')">Justificación</button>
      <button type="button" role="tab" data-tab="conf" aria-selected="false" onclick="hxTab('conf')">${isFin ? 'Resolución' : 'Confianza y efectividad'}</button>
    </div>
    <section class="hx-panel" data-panel="just">${hxJustification(o)}</section>
    <section class="hx-panel" data-panel="conf" hidden><p class="wf-muted">Redactando la providencia…</p></section>`;
  hxModal(hName(o), hxSub(), html, true);
  if (isFin && o.procede !== false) hxTab('conf');
  hxLoadRun(o);
}

function hxJustification(o) {
  const tier = hxTier(o), t = H_TIER[tier], best = HX.opts[HX.best];
  const isFin = o.grupo === 'fin';
  const blocked = (o.precondiciones || []).filter(c => c.cumple === false);
  let lead;
  if (tier === 'bad') lead = blocked.length
    ? `No procede. ${blocked.length > 1 ? 'Requisitos no cumplidos' : 'Requisito no cumplido'}: ${blocked.map(c => hLower(c.descripcion)).join('; ')}.`
    : `No procede por los antecedentes: ${(o.bloqueos || []).join('; ')}.`;
  else if (isFin) lead = `El proceso puede concluir: «${hNice(o.conclusion.actividad)}» conduce al evento FIN del BPMN.`;
  else if (tier === 'ok') lead = 'Es la actuación mejor sustentada desde este punto.';
  else if (tier === 'go') lead = `Procede, aunque «${hName(best)}» está mejor sustentada (${hPct(best.puntaje)}).`;
  else lead = `El flujo la permite, pero tiene poco sustento en esta causa. La mejor sustentada es «${hName(best)}».`;

  const icon = c => c.cumple === true ? ['✓', 'is-ok'] : c.cumple === false ? ['✕', 'is-bad'] : ['?', 'is-unk'];
  const reqs = (o.precondiciones || []).map(c => {
    const [ic, cls] = icon(c);
    return `<li class="hx-req ${cls}"><span class="hx-req__ic">${ic}</span>
      <div>${hEsc(c.descripcion)} <span class="hx-art">${hEsc(c.articulo)}</span>${c.evidencia ? `<small>${hEsc(c.evidencia)}</small>` : ''}</div></li>`;
  }).join('');
  const sup = o.corpus_detalle;
  let corpus;
  if (isFin) corpus = sup && sup.causas ? `${sup.misma_familia} de ${sup.causas} causas concluidas del corpus terminaron igual.` : 'Sin causas concluidas comparables en el corpus.';
  else if (sup && sup.causas_tras) corpus = `Tras la misma actuación previa, ${sup.siguieron_igual} de ${sup.causas_tras} causas reales continuaron así.`;
  else corpus = sup && sup.causas ? `${sup.misma_actividad} de ${sup.causas} causas que llegaron a esta etapa continuaron con esta actividad.` : 'Sin causas comparables en el corpus.';
  const ind = (o.indicios || []).slice(0, 2).map(i =>
    `<blockquote class="wfx-quote"><div class="wfx-quote__ref">${hEsc(i.documento)}</div><p>«${hEsc(i.fragmento)}»</p></blockquote>`).join('');
  const laws = (o.articulos || []).map(a => `<span class="hx-art">${hEsc(a)} COGEP</span>`).join(' ');
  const bars = Object.entries(o.componentes || {}).map(([k, v]) => hBar(H_FUENTE[k] || k, v)).join('');

  const actions = [];
  if (HX.modo === 'continuacion' && !isFin && o.procede !== false)
    actions.push(`<button type="button" class="hx-cta" onclick="hxContinue('${hEsc(o.nodeId)}')" ${HX.busy ? 'disabled' : ''}>Continuar con esta actuación →</button>`);
  if (tier !== 'ok' && best)
    actions.push(`<button type="button" class="vis-ctrl-btn" onclick="hxOpenOption('${hEsc(best.nodeId)}')">Ver la recomendada</button>`);
  if (HX.hyp[o.nodeId]) actions.push(`<button type="button" class="vis-ctrl-btn" onclick="hxOpenHyp('${hEsc(o.nodeId)}')">Ver la actuación ya especulada</button>`);
  else if (hxIsAntecedent(o.nodeId)) actions.push(`<button type="button" class="vis-ctrl-btn" onclick="wfOpenActivity('${hEsc(o.nodeId)}')">Ver cuándo ya se dictó</button>`);

  return `<article class="wfx hx-just">
      <div class="hx-verdict" style="--c:${t.col}"><b>${t.txt}</b><span>${hPct(o.puntaje)} de sustento</span></div>
      <p class="wfx-lead">${hEsc(lead)}</p>
      ${actions.length ? `<div class="hx-actions">${actions.join('')}</div>` : ''}
      <dl class="hx-why">
        <dt>Flujo</dt><dd>${hEsc(o.flujo_detalle || '')}</dd>
        <dt>Norma</dt><dd><div>${laws || '<span class="wf-muted">Sin artículo específico.</span>'}</div>
          ${reqs ? `<ul class="hx-reqs">${reqs}</ul>` : ''}</dd>
        <dt>Práctica</dt><dd>${hEsc(corpus)}</dd>
        ${ind ? `<dt>Documentos</dt><dd>${ind}</dd>` : ''}
      </dl>
      <details class="hx-more"><summary>Cómo se calcula el ${hPct(o.puntaje)}</summary>${bars}</details>
    </article>`;
}
const hBar = (label, v) => v == null
  ? `<div class="hx-bar is-off"><span>${hEsc(label)}</span><b class="hx-bar__track"></b><em>n/a</em></div>`
  : `<div class="hx-bar"><span>${hEsc(label)}</span><b class="hx-bar__track"><i style="--v:${Math.round(v * 100)}%"></i></b><em>${hPct(v)}</em></div>`;

async function hxLoadRun(o) {
  const key = `${HX.modo}|${HX.corte || ''}|${hRouteParam()}|${o.nodeId}`;
  const title = hName(o);
  const paint = r => {
    const panel = document.querySelector('#wf-modal-body .hx-panel[data-panel="conf"]');
    if (panel && hEl('wf-modal-title').textContent === title) panel.innerHTML = r.error ? `<p class="wf-status">${hEsc(r.error)}</p>` : hxConfidence(r);
  };
  if (HX.runs[key]) return paint(HX.runs[key]);
  const runs = HX.runs;          // si la ruta cambia mientras tanto, el resultado no se mezcla con la nueva
  let r;
  try {
    const q = new URLSearchParams({ file: HX.file, modo: HX.modo, opcion: o.nodeId });
    if (HX.corte) q.set('corte', HX.corte);
    if (hRouteParam()) q.set('ruta', hRouteParam());
    r = await hFetch('/api/harness/ejecutar?' + q.toString(), { method: 'POST' });
  } catch (e) {
    r = { error: 'No se pudo evaluar la opción: ' + e.message };
  }
  if (!r.error) runs[key] = r;
  if (runs === HX.runs) paint(r);
}

function hxConfidence(r) {
  const comp = r.comparacion, conf = r.confianza || {}, m = r.metrica, ref = r.referencia_real;
  const ce = r.efectividad_corpus, isFin = !!r.conclusion;
  const route = r.ruta || [];
  const tone = v => (v == null ? 'muted' : v >= 0.7 ? 'ok' : v >= 0.5 ? 'warn' : 'bad');
  const kpi = (label, v, note) => `<div class="hx-kpi hx-kpi--${tone(v)}"><span>${label}</span><b>${hPct(v)}</b><small>${note}</small></div>`;

  const eff = comp ? comp.efectividad : ce ? ce.efectividad : null;
  let effNote;
  if (comp) effNote = `frente al documento real (${hEsc(H_RELACION[ref.relacion] || 'documento real')})`;
  else if (ce) {
    const parts = ce.componentes || {};
    effNote = `frente a ${ce.causas_comparadas || 0} causa(s) reales` +
      (parts.trayectoria != null ? ` · trayectoria ${hPct(parts.trayectoria)}` : '') +
      (parts.documental != null ? ` · texto ${hPct(parts.documental)}` : '');
  } else effNote = 'sin documento real ni causas comparables';
  const confNote = route.length ? `promedio del sustento de ${route.length} actuaciones${isFin ? ' y del cierre' : ''}`
                                : 'flujo, norma, práctica y documentos';
  const verdict = `<p class="hx-gate ${m.aceptada ? 'is-ok' : 'is-low'}">${m.aceptada ? '✓ Supera' : '✕ No alcanza'} el umbral de ${hPct(m.umbral)}
      <span>en ${m.tipo === 'confianza' ? 'confianza' : 'efectividad'}</span></p>`;

  const doc = r.texto_real
    ? `<div class="hx-seg hx-seg--sm" role="tablist">
         <button type="button" class="active" onclick="hxDoc(this,'gen')">Generada</button>
         <button type="button" onclick="hxDoc(this,'real')">Real</button>
       </div>
       <pre class="hx-doc" data-doc="gen">${hEsc(r.providencia.texto)}</pre>
       <pre class="hx-doc" data-doc="real" hidden>${hEsc(r.texto_real)}</pre>`
    : `<pre class="hx-doc" data-doc="gen">${hEsc(r.providencia.texto)}</pre>`;

  const routeList = route.length ? `<details class="hx-more"><summary>Ruta especulada (${route.length})</summary>
      <ol class="hx-steps">${route.map(s => `<li><b>${hEsc(hNice(s.actividad))}</b>
        <span>${hEsc(hDate(s.fecha))} · sustento ${hPct(s.puntaje)}${s.efectividad != null ? ` · texto ${hPct(s.efectividad)}` : ''}</span></li>`).join('')}</ol>
      ${r.supuesto_ruta ? `<p class="wf-muted">Supuesto: ${hEsc(hLower(r.supuesto_ruta))}</p>` : ''}</details>` : '';

  const detail = comp
    ? Object.entries(comp.componentes).map(([k, v]) => hBar(H_COMP[k] || k, v)).join('')
    : Object.entries(conf.componentes || {}).map(([k, v]) => hBar(H_FUENTE[k] || k, v)).join('');

  return `<article class="wfx hx-conf">
      ${isFin ? `<div class="hx-verdict" style="--c:${H_HYP}"><b>${hEsc(r.conclusion.tipo)}</b>
        <span>tras «${hEsc(hNice(r.conclusion.actividad))}» · ${hEsc(hDate(r.conclusion.fecha))}</span></div>` : ''}
      <div class="hx-kpis">
        ${kpi('Confianza', conf.confianza, confNote)}
        ${kpi('Efectividad', eff, effNote)}
      </div>
      ${verdict}
      <section class="wfx-block"><h4 class="wfx-label">${isFin ? 'Providencia de cierre' : 'Providencia'}</h4>${doc}</section>
      ${routeList}
      <details class="hx-more"><summary>Detalle del cálculo</summary>
        ${detail}
        <p class="wf-muted">${hEsc(r.providencia.aviso || '')}</p>
        <p class="hx-mono">${hEsc(r.trazabilidad.harness)} · sin LLM · ${hEsc((r.trazabilidad.resultado_hash || '').slice(0, 16))}</p>
      </details>
    </article>`;
}
function hxDoc(btn, which) {
  const box = btn.closest('.hx-panel');
  box.querySelectorAll('.hx-seg--sm button').forEach(b => b.classList.toggle('active', b === btn));
  box.querySelectorAll('.hx-doc').forEach(p => { p.hidden = p.dataset.doc !== which; });
}

// Actuación especulada de la ruta: su providencia y la opción de decidir de nuevo desde ahí.
function hxOpenHyp(id, paso) {
  const list = HX.hyp[id] || ((HX.data && HX.data.ruta) || []).filter(r => r.nodeId === id);
  const s = (paso && list.find(r => r.paso === paso)) || list[list.length - 1];
  if (!s) return;
  hxModal(hNice(s.actividad), `Actuación especulada · paso ${s.paso} de la ruta · ${hDate(s.fecha)}`, `<article class="wfx">
      <div class="hx-verdict" style="--c:${H_HYP}"><b>Especulada</b><span>${hPct(s.puntaje)} de sustento al elegirla</span></div>
      <pre class="hx-doc">${hEsc(s.texto || '')}</pre>
      <div class="hx-actions"><button type="button" class="vis-ctrl-btn" onclick="hxCutRoute(${Number(s.paso)})">↶ Decidir de nuevo desde este paso</button></div>
    </article>`, true);
}

// Actividad que no se puede elegir en este punto: por qué, según el flujo y los antecedentes.
function hxOpenLocked(id) {
  const d = HX.data; if (!d) return;
  const node = (wfState.data.nodes || []).find(n => n.id === id) || {};
  if (node.kind === 'event') return hxOpenLockedEnd(node);
  const stage = (wfState.data.stages || []).find(s => s.id === node.stage);
  const same = Object.values(HX.opts).find(o => (o.actividad || '').trim().toUpperCase() === (node.label || '').trim().toUpperCase());
  const cutN = hStageNum(d.etapa_corte), unl = d.etapa_desbloqueada ? hStageNum(d.etapa_desbloqueada) : null;
  const sN = stage ? hStageNum(stage.numero || stage.label) : null;
  let why;
  if (sN && cutN && hCmp(sN, cutN) <= 0) why = `Pertenece a ${hStage(stage.label)}, una etapa ya superada: el proceso no retrocede.`;
  else if (sN && unl && hCmp(sN, unl) > 0) why = `Pertenece a ${hStage(stage.label)}, que sigue bloqueada: antes debe cumplirse ${hStage(d.etapa_desbloqueada)}.`;
  else if (sN && !unl) why = `Ya se realizó en ${hStage(stage.label)} o no corresponde a lo pendiente.`;
  else why = 'No es una actuación de decisión en este punto del flujo.';
  const extra = same
    ? `<p class="hx-text">La misma actuación está disponible como opción ${same.grupo === 'transversal' ? 'transversal' : 'de la etapa'}${same.procede === false ? ', aunque también bloqueada.' : '.'}</p>
       <div class="hx-actions"><button type="button" class="vis-ctrl-btn" onclick="hxOpenOption('${hEsc(same.nodeId)}')">Abrir esa opción</button></div>` : '';
  hxModal(hNice(node.label || 'Actividad'), hxSub(), `<article class="wfx">
      <div class="hx-verdict" style="--c:#64748b"><b>No disponible</b></div>
      <p class="wfx-lead">${hEsc(why)}</p>${extra}
    </article>`, false);
}
// Evento FIN aún no alcanzable: qué actuaciones conducen a él.
function hxOpenLockedEnd(node) {
  if ((node.eventType || '').toLowerCase() !== 'end') return;
  const byId = {}; (wfState.data.nodes || []).forEach(n => { byId[n.id] = n; });
  const from = [...new Set((wfState.data.flows || []).filter(f => f.target === node.id && byId[f.source])
    .map(f => hNice(byId[f.source].label)))].sort();
  const lead = HX.modo === 'validacion'
    ? 'En validación solo se decide la actuación siguiente al corte. Use Continuación para especular hasta el FIN.'
    : 'El proceso aún no puede concluir: la última actuación no conduce a este evento FIN. Continúe la ruta con alguna de estas actuaciones:';
  hxModal('Fin del proceso', hxSub(), `<article class="wfx">
      <div class="hx-verdict" style="--c:#64748b"><b>Aún no disponible</b></div>
      <p class="wfx-lead">${hEsc(lead)}</p>
      ${HX.modo === 'continuacion' && from.length ? `<ul class="hx-plain">${from.map(f => `<li>${hEsc(f)}</li>`).join('')}</ul>` : ''}
    </article>`, false);
}

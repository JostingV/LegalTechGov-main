// ════════════════════════════════════════════════════════════════════
//  HARNESS XAI — siguiente actuación (determinista, sin LLM)
//  Modo validación: se corta la causa en una etapa, el juez elige la
//  actuación, el harness redacta la providencia y la compara con la real.
//  Modo continuación: se desbloquea la etapa siguiente y la métrica es la
//  confianza (antecedentes, artículos y corpus).
//  Todo el contenido dinámico se inserta escapado (hEsc) o con textContent.
// ════════════════════════════════════════════════════════════════════
const HX = { file: null, overview: null, modo: 'validacion', corte: null, opciones: null, busy: false };

const hEsc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const hPct = v => (v == null ? '—' : Math.round(v * 100) + '%');
const hTone = v => (v == null ? 'muted' : v >= 0.7 ? 'ok' : v >= 0.5 ? 'warn' : 'bad');
const hCase = s => {
  const t = String(s || '').toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
};
const H_VEREDICTO = { optima: 'Óptima', admisible: 'Admisible', no_recomendada: 'No recomendada' };
const H_RELACION = {
  misma_opcion: 'misma actuación que la real', decision_real_distinta: 'el juzgado decidió otra actuación',
  documento_posterior: 'documento posterior de la misma familia',
};
const H_COMP = { decision: 'Decisión', contenido: 'Contenido', normativa: 'Normativa', hechos: 'Hechos', estructura: 'Estructura' };
const H_FUENTE = { flujo: 'Flujo BPMN', norma: 'Norma COGEP', corpus: 'Corpus', evidencia: 'Evidencia' };

async function hFetch(url, opts = {}) {
  const r = await fetch(url, { credentials: 'same-origin', ...opts, headers: { Accept: 'application/json', ...(opts.headers || {}) } });
  let body = {};
  try { body = await r.json(); } catch (e) { body = {}; }
  if (!r.ok) throw new Error(body.detail || body.error || ('HTTP ' + r.status));
  return body;
}

function hSet(id, html) { const e = document.getElementById(id); if (e) e.innerHTML = html; }
function hStatus(text) { const e = document.getElementById('hx-status'); if (e) e.textContent = text || ''; }

window.harnessOnCase = async function (file) {
  const panel = document.getElementById('hx-panel');
  if (!panel) return;
  HX.file = file || null; HX.overview = null; HX.opciones = null;
  hSet('hx-options', ''); hSet('hx-result', '');
  if (!file) { panel.style.display = 'none'; return; }
  panel.style.display = 'block';
  hStatus('Leyendo la trayectoria de la causa…');
  try {
    HX.overview = await hFetch('/api/harness/causa?file=' + encodeURIComponent(file));
    hRenderControls();
    hStatus('');
  } catch (e) {
    hStatus('El Harness XAI no está disponible para esta causa: ' + e.message);
  }
};

function hRenderControls() {
  const o = HX.overview;
  const cuts = (o.modo_validacion || {}).cortes_disponibles || [];
  document.getElementById('hx-reached').textContent =
    `${o.flujo || ''} · etapa alcanzada: ${hCase(o.etapa_alcanzada || '—')}`;
  const sel = document.getElementById('hx-corte');
  sel.innerHTML = cuts.map(c =>
    `<option value="${hEsc(c.corte)}">${hEsc(c.corte)} ${hEsc(hCase(c.etapa.replace(/^[\d.]+\s*/, '')))} — ${c.antecedentes} antecedentes</option>`).join('');
  if (cuts.length) sel.value = cuts[cuts.length - 1].corte;
  const cont = o.modo_continuacion || {};
  document.getElementById('hx-unlock').textContent = cont.etapa_desbloqueada
    ? 'Se desbloquea ' + hCase(cont.etapa_desbloqueada)
    : (cont.nota || 'Sin etapa siguiente');
  hMode(cuts.length ? HX.modo : 'continuacion');
}

function hMode(m) {
  HX.modo = m;
  document.querySelectorAll('.hx-seg button').forEach(b => b.classList.toggle('active', b.dataset.mode === m));
  document.getElementById('hx-corte-field').style.display = m === 'validacion' ? '' : 'none';
  document.getElementById('hx-unlock').style.display = m === 'continuacion' ? '' : 'none';
  hSet('hx-options', ''); hSet('hx-result', '');
}

async function hLoadOptions() {
  if (!HX.file || HX.busy) return;
  HX.busy = true; hSet('hx-result', '');
  HX.corte = HX.modo === 'validacion' ? document.getElementById('hx-corte').value : null;
  hStatus('Calculando opciones a partir del flujo, la norma y el corpus…');
  try {
    const q = new URLSearchParams({ file: HX.file, modo: HX.modo, limite: '12' });
    if (HX.corte) q.set('corte', HX.corte);
    HX.opciones = await hFetch('/api/harness/opciones?' + q.toString());
    hRenderOptions();
    hStatus('');
  } catch (e) { hStatus('No se pudieron calcular las opciones: ' + e.message); }
  HX.busy = false;
}

function hRenderOptions() {
  const d = HX.opciones;
  const hidden = d.modo === 'validacion'
    ? `<span>${d.ocultas} actuaciones posteriores ocultas para la prueba</span>` : '';
  const rows = d.opciones.map(o => {
    const bars = Object.entries(o.componentes || {}).map(([k, v]) =>
      `<span class="hx-mini" title="${hEsc(H_FUENTE[k] || k)}: ${hPct(v)}"><i style="--v:${Math.round((v || 0) * 100)}%"></i>${hEsc(H_FUENTE[k] || k)}</span>`).join('');
    return `<li class="hx-opt${o.procede === false ? ' is-blocked' : ''}">
      <button class="hx-opt__main" onclick="hRun('${hEsc(o.nodeId)}')" title="Generar la providencia de esta actuación">
        <span class="hx-opt__rank">${o.posicion}</span>
        <span class="hx-opt__name">${hEsc(hCase(o.actividad))}
          <small>${hEsc(o.grupo === 'transversal' ? 'Transversal' : hCase(o.grupo || ''))}${o.procede === false ? ' · no procede' : ''}</small></span>
        <span class="hx-score hx-score--${hTone(o.puntaje)}">${hPct(o.puntaje)}</span>
      </button>
      <details class="hx-why"><summary>Por qué</summary><p>${hEsc(o.por_que || '')}</p><div class="hx-minis">${bars}</div></details>
    </li>`;
  }).join('');
  hSet('hx-options', `
    <div class="hx-head"><span>Decisión al ${hEsc(d.fecha_decision)} · ${d.antecedentes.length} antecedentes</span>${hidden}</div>
    <ol class="hx-list">${rows}</ol>`);
}

async function hRun(nodeId) {
  if (!HX.file || HX.busy) return;
  HX.busy = true;
  hStatus('Redactando la providencia y comparándola con el expediente…');
  try {
    const q = new URLSearchParams({ file: HX.file, modo: HX.modo, opcion: nodeId });
    if (HX.corte) q.set('corte', HX.corte);
    const r = await hFetch('/api/harness/ejecutar?' + q.toString(), { method: 'POST' });
    hRenderResult(r);
    hStatus('');
    document.getElementById('hx-result').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (e) { hStatus('No se pudo ejecutar el harness: ' + e.message); }
  HX.busy = false;
}

function hRenderResult(r) {
  const m = r.metrica, tone = hTone(m.valor);
  const ref = r.referencia_real;
  const metricName = m.tipo === 'efectividad' ? 'Efectividad frente al documento real' : 'Confianza (sin documento real)';
  const comp = r.comparacion;
  const compBars = comp ? Object.entries(comp.componentes).map(([k, v]) => `
      <div class="hx-bar"><span>${hEsc(H_COMP[k] || k)}</span><b class="hx-bar__track"><i style="--v:${Math.round(v * 100)}%"></i></b><em>${hPct(v)}</em></div>`).join('')
    + (comp.componentes_excluidos || []).map(k =>
      `<div class="hx-bar is-off"><span>${hEsc(H_COMP[k] || k)}</span><b class="hx-bar__track"></b><em>n/a</em></div>`).join('') : '';
  const confBars = Object.entries((r.confianza || {}).componentes || {}).map(([k, v]) => `
      <div class="hx-bar"><span>${hEsc(H_FUENTE[k] || k)}</span><b class="hx-bar__track"><i style="--v:${Math.round((v || 0) * 100)}%"></i></b><em>${hPct(v)}</em></div>`).join('');
  const refLine = ref
    ? `Referencia: ${hEsc(H_RELACION[ref.relacion] || ref.relacion)}${ref.fuente ? ' · ' + hEsc(ref.fuente) : ''}${ref.fecha ? ' · ' + hEsc(String(ref.fecha).slice(0, 10)) : ''}`
    : 'No existe un documento real con el cual comparar.';
  const laws = (r.providencia.normas_citadas || []).map(a => `<span class="wfx-chip wfx-chip--law">${hEsc(a)}</span>`).join('');
  hSet('hx-result', `
    <div class="hx-res">
      <div class="hx-res__score hx-res__score--${tone}">
        <b>${hPct(m.valor)}</b><span>${hEsc(metricName)}</span>
        <small>Umbral ${hPct(m.umbral)} · ${m.aceptada ? 'aceptada' : 'por debajo del umbral'}</small>
      </div>
      <div class="hx-res__body">
        <p class="hx-res__title">${hEsc(hCase(r.opcion.actividad))} <span class="hx-tag hx-tag--${r.veredicto === 'optima' ? 'ok' : r.veredicto === 'admisible' ? 'warn' : 'bad'}">${hEsc(H_VEREDICTO[r.veredicto] || r.veredicto)}</span></p>
        <p class="hx-res__why">${hEsc(r.opcion.por_que || '')}</p>
        <p class="hx-res__ref">${refLine}</p>
        <div class="wfx-chips">${laws}</div>
      </div>
    </div>
    <div class="hx-cols">
      <div><p class="wfx-label">${comp ? 'Comparación por componente' : 'Fuentes de la confianza'}</p>${comp ? compBars : confBars}</div>
      <div><p class="wfx-label">Opción recomendada</p>
        <p class="hx-res__why">${hEsc(hCase(r.recomendada.actividad))} · ${hPct(r.recomendada.puntaje)}</p>
        <p class="wfx-label">Trazabilidad</p>
        <p class="hx-mono">${hEsc(r.trazabilidad.harness)} · sin LLM · ${hEsc((r.trazabilidad.resultado_hash || '').slice(0, 16))}</p></div>
    </div>
    <div class="hx-docs${r.texto_real ? '' : ' is-single'}">
      <div><p class="wfx-label">Providencia generada</p><pre class="hx-doc">${hEsc(r.providencia.texto)}</pre></div>
      ${r.texto_real ? `<div><p class="wfx-label">Documento real</p><pre class="hx-doc">${hEsc(r.texto_real)}</pre></div>` : ''}
    </div>`);
}

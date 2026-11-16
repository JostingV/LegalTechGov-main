// ════════════════════════════════════════════════════════════════════
//  PILOTO INTEGRADO — Módulo 06 (Plan TIC)
//  · Sesión Zero Trust con Keycloak (BFF: el navegador nunca ve tokens)
//  · Evaluación con el orquestador de agentes y revisión humana
//  · Evidencia anclada en Hyperledger Besu y verificación independiente
//  Todo el contenido dinámico se inserta escapado (pEsc) o con textContent.
//  Estilos: assets/css/workflow.css (sin tamaños de letra en línea).
// ════════════════════════════════════════════════════════════════════
const PILOT = { me: null, cases: {}, caseRef: null, evaluation: null };

const pEsc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const pHas = perm => !!(PILOT.me && (PILOT.me.permissions || []).includes(perm));
const pShort = h => (h ? String(h).slice(0, 10) + '…' + String(h).slice(-6) : '—');
const pDate = iso => { try { return new Date(iso).toLocaleString('es-EC', { dateStyle: 'medium', timeStyle: 'short' }); } catch (e) { return iso || '—'; } };
const pKv = rows => rows.map(([k, v, full]) =>
  `<dt>${pEsc(k)}</dt><dd title="${pEsc(full == null ? v : full)}">${pEsc(v)}</dd>`).join('');

const STATUS_COL = { COMPLETED: 'var(--ok)', NEEDS_REVIEW: 'var(--warn)', NOT_EVALUABLE: 'var(--muted)', FAILED: 'var(--bad)' };
const STATUS_TXT = { COMPLETED: 'Completada', NEEDS_REVIEW: 'Requiere revisión', NOT_EVALUABLE: 'No evaluable', FAILED: 'Fallida' };
const REVIEW_TXT = { PENDING: 'pendiente', CONFIRMED: 'confirmada', CORRECTED: 'corregida', REJECTED: 'rechazada', NOT_REQUIRED: 'no requerida' };

async function pFetch(url, opts = {}) {
  const r = await fetch(url, { credentials: 'same-origin', ...opts,
    headers: { 'Accept': 'application/json', ...(opts.body ? { 'Content-Type': 'application/json' } : {}), ...(opts.headers || {}) } });
  let body = {};
  try { body = await r.json(); } catch (e) { body = {}; }
  if (r.status === 401) pilotRenderSession(null);
  return { status: r.status, ok: r.ok, body };
}

// ── Sesión ───────────────────────────────────────────────────────────
async function pilotLoadSession() {
  const { body } = await pFetch('/auth/me');
  const id = body && body.identity;
  PILOT.me = id && id.authenticated ? id : null;
  pilotRenderSession(PILOT.me, body && body.zero_trust_mode);
  return PILOT.me;
}

function pilotRenderSession(me, mode) {
  let bar = document.getElementById('pilot-session');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'pilot-session';
    bar.className = 'panel wf-session';
    const sec = document.getElementById('sec-workflow');
    sec.insertBefore(bar, sec.querySelector('.panel'));
  }
  const next = encodeURIComponent(location.pathname + location.search);
  if (!me) {
    bar.innerHTML = `<span class="wf-session__icon" aria-hidden="true">🛡</span>
      <div class="wf-session__text"><b>Acceso protegido por Zero Trust.</b>
        <span class="wf-session__meta">Inicie sesión con su identidad institucional (Keycloak). Sin sesión, la API deniega todas las solicitudes.</span></div>
      <a class="vis-ctrl-btn" href="/auth/login?next=${next}" style="text-decoration:none">🔐 Iniciar sesión</a>`;
    return;
  }
  bar.innerHTML = `<span class="wf-session__icon" aria-hidden="true">🛡</span>
    <div class="wf-session__text"><b id="pilot-user"></b> · <span id="pilot-roles"></span>
      <span class="wf-session__meta">Sesión verificada en cada solicitud (RS256/JWKS) · modo
        <b class="wf-ok">${pEsc((mode || 'enforce').toUpperCase())}</b> · los tokens permanecen en el servidor (BFF)</span></div>
    <button class="vis-ctrl-btn" onclick="pilotLogout()">Cerrar sesión</button>`;
  document.getElementById('pilot-user').textContent = me.subject;
  document.getElementById('pilot-roles').textContent = 'rol: ' + ((me.roles || []).join(', ') || 'sin roles');
}

async function pilotLogout() {
  const { body } = await pFetch('/auth/logout', { method: 'POST' });
  location.href = (body && body.logout_url) || '/pages/workflow.html';
}

async function pilotLoadCases() {
  if (!pHas('case:read')) return;
  const { ok, body } = await pFetch('/api/v1/cases');
  if (!ok) return;
  PILOT.cases = {};
  (body.items || []).forEach(c => { PILOT.cases[c.legacy_file] = c; });
}

// ── Panel de evaluación integrada ────────────────────────────────────
function pilotPanel() {
  let panel = document.getElementById('pilot-panel');
  if (panel) return panel;
  panel = document.createElement('section');
  panel.id = 'pilot-panel';
  panel.className = 'panel';
  panel.setAttribute('aria-labelledby', 'pilot-title');
  panel.innerHTML = `
    <div class="ph">
      <h2 class="ptitle" id="pilot-title">🤝 Evaluación integrada — agentes, revisión humana y blockchain</h2>
      <span class="pbadge" id="pilot-badge">Sin evaluar</span>
    </div>
    <div class="pbody">
      <div class="pilot-actions">
        <div class="pilot-actions__buttons">
          <button class="vis-ctrl-btn" id="pilot-eval-btn" onclick="pilotEvaluate()">⚙ Evaluar con agentes</button>
          <button class="vis-ctrl-btn" id="pilot-verify-case-btn" onclick="pilotVerifyCase()">🔎 Verificar expediente</button>
          <button class="vis-ctrl-btn" id="pilot-anchor-btn" onclick="pilotAnchorNow()" hidden>⛓ Anclar ahora</button>
        </div>
        <div id="pilot-status" class="wf-status" aria-live="polite"></div>
      </div>
      <div id="pilot-result" class="pilot-layout" hidden></div>
    </div>`;
  const after = document.getElementById('wf-salud-panel');
  after.parentNode.insertBefore(panel, after.nextSibling);
  return panel;
}

function pilotSetStatus(text, color) {
  const st = document.getElementById('pilot-status');
  if (st) { st.textContent = text || ''; st.style.color = color || ''; }
}

window.pilotOnCase = async function (file) {
  const panel = pilotPanel();
  PILOT.evaluation = null;
  const entry = PILOT.cases[file];
  PILOT.caseRef = entry ? entry.case_ref : null;
  panel.style.display = PILOT.caseRef ? '' : 'none';
  if (!PILOT.caseRef) return;
  document.getElementById('pilot-eval-btn').hidden = !pHas('workflow:evaluate');
  document.getElementById('pilot-anchor-btn').hidden = !pHas('integrity:anchor');
  document.getElementById('pilot-result').hidden = true;
  const badge = document.getElementById('pilot-badge');
  badge.textContent = 'Sin evaluar'; badge.style.color = '';
  pilotSetStatus('Causa ' + PILOT.caseRef + ' (pseudónimo) · consultando evaluaciones previas…');
  const { ok, body } = await pFetch('/api/v1/workflow-evaluations?case_ref=' + encodeURIComponent(PILOT.caseRef));
  if (ok && body.items && body.items.length) {
    await pilotShowEvaluation(body.items[0].evaluation_id);
    pilotSetStatus(body.items.length + ' evaluación(es) registradas para esta causa. Se muestra la más reciente.');
  } else {
    pilotSetStatus('Esta causa aún no tiene evaluaciones registradas.');
  }
};

async function pilotEvaluate() {
  if (!PILOT.caseRef) return;
  pilotSetStatus('⏳ Orquestando los agentes…');
  const key = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now());
  const { status, body } = await pFetch('/api/v1/workflow-evaluations', {
    method: 'POST', headers: { 'Idempotency-Key': key },
    body: JSON.stringify({ case_ref: PILOT.caseRef, purpose: 'JUDICIAL_SUPPORT' }),
  });
  if (status !== 201) { pilotSetStatus('No se pudo evaluar: ' + (body.title || body.code || status), 'var(--bad)'); return; }
  PILOT.evaluation = body;
  pilotRenderEvaluation(body);
  pilotSetStatus('Evaluación registrada. Su huella se anclará en blockchain en unos segundos.', 'var(--ok)');
}

async function pilotShowEvaluation(id) {
  const { ok, body } = await pFetch('/api/v1/workflow-evaluations/' + encodeURIComponent(id));
  if (ok) { PILOT.evaluation = body; pilotRenderEvaluation(body); }
}

// Salida de cada agente como pares clave–valor legibles (sin JSON crudo).
const AGENT_LABELS = {
  activities: 'Actuaciones', case_source_root: 'Huella origen', mapped: 'Mapeadas', unmapped: 'Sin mapear',
  coverage: 'Cobertura', rules_total: 'Reglas', evaluated: 'Evaluadas', procedure: 'Procedimiento',
  status: 'Estado', human_review_required: 'Revisión humana', traces: 'Trazas', record_id: 'Registro', leaf_hash: 'Hoja Merkle',
};
const AGENT_NAMES = {
  'expediente-ingestion': 'Ingesta del expediente', 'act-mapping': 'Mapeo de actos', 'cogep-rules': 'Reglas COGEP',
  'xai-explanation': 'Explicación XAI', 'integrity-registration': 'Registro de integridad',
};
function pAgentValue(key, value) {
  if (typeof value === 'boolean') return value ? 'sí' : 'no';
  if (key === 'coverage') return Math.round(Number(value) * 100) + ' %';
  if (typeof value === 'string' && value.length > 24) return pShort(value);
  return value == null ? '—' : String(value);
}

function pilotRenderEvaluation(ev) {
  const box = document.getElementById('pilot-result');
  box.hidden = false;
  const col = STATUS_COL[ev.status] || 'var(--cyan)';
  const badge = document.getElementById('pilot-badge');
  badge.textContent = (STATUS_TXT[ev.status] || ev.status) + ' · revisión ' + (REVIEW_TXT[ev.review_status] || ev.review_status);
  badge.style.color = col;

  const agents = (ev.agent_trace || []).map(a => {
    const okA = a.outcome === 'OK';
    const outputs = Object.entries(a.output || {}).map(([k, v]) => [AGENT_LABELS[k] || k, pAgentValue(k, v), v]);
    return `<article class="agent-step" style="color:${okA ? 'var(--ok)' : 'var(--bad)'}">
      <div class="agent-step__head"><span class="agent-step__num">Paso ${pEsc(a.step)}</span>
        <span class="wf-chip">${okA ? '✔ OK' : '✘ Falló'}</span></div>
      <div class="agent-step__name">${pEsc(AGENT_NAMES[a.agent] || a.agent)}</div>
      <div class="agent-step__role">${pEsc(a.responsibility)}</div>
      <dl class="wf-kv">${pKv(outputs)}</dl>
      <div class="agent-step__time">${pEsc(a.agent)} v${pEsc(a.version)} · ${pEsc(a.duration_ms)} ms</div>
    </article>`;
  }).join('');

  const rules = (ev.rule_results || []).map(r => {
    const c = (typeof SALUD_COL !== 'undefined' ? SALUD_COL : {})[r.estado] || '#64748b';
    const dias = r.dias == null ? '' : ` · ${r.dias}/${r.termino_dias} días`;
    return `<div class="wf-rule" style="color:${c}">
      <span class="wf-dot"></span>
      <span class="wf-rule__name">${pEsc(r.nombre)} <small>(${pEsc(r.articulo)})</small></span>
      <span class="wf-chip">${pEsc(r.estado)}${pEsc(dias)}</span></div>`;
  }).join('');

  const reviews = (ev.reviews || []).map(r => `<p class="review-item">✔ <b>${pEsc(REVIEW_TXT[r.decision] || r.decision)}</b>
      por ${pEsc(r.reviewer)} · ${pEsc(pDate(r.created_at))}${r.comment ? `<br><span class="wf-muted">“${pEsc(r.comment)}”</span>` : ''}</p>`).join('');
  const canReview = pHas('workflow:review') && ev.review_status === 'PENDING' && PILOT.me && PILOT.me.subject !== ev.requested_by;
  const reviewHint = ev.review_status === 'PENDING' && !canReview
    ? '<p class="wf-muted">Pendiente: debe registrarla un usuario con rol de revisor distinto de quien solicitó la evaluación.</p>' : '';
  const s = ev.summary || {};

  box.innerHTML = `
    <div class="pilot-cols">
      <section class="wf-card" aria-label="Resultado explicable">
        <h3 class="wf-subtitle" style="margin:0">Resultado explicable · apoyo, no decisión</h3>
        <div class="wf-callout" style="--accent:${col}" id="pilot-summary"></div>
        <div class="wf-rules wf-rules--compact">${rules}</div>
      </section>
      <div class="pilot-stack">
        <section class="wf-card review-box" aria-label="Revisión humana">
          <h3 class="wf-subtitle" style="margin:0">Revisión humana</h3>
          ${reviews || '<p class="wf-muted">Sin revisión registrada.</p>'}
          ${reviewHint}
          ${canReview ? `<label class="wf-field"><span>Observación del revisor (opcional)</span>
              <textarea id="pilot-review-comment" maxlength="2000"></textarea></label>
            <div class="review-buttons">
              <button class="vis-ctrl-btn" onclick="pilotReview('CONFIRMED')">✔ Confirmar</button>
              <button class="vis-ctrl-btn" onclick="pilotReview('CORRECTED')">✎ Corregir</button>
              <button class="vis-ctrl-btn" onclick="pilotReview('REJECTED')">✘ Rechazar</button>
            </div>` : ''}
        </section>
        <section class="wf-card" aria-label="Evidencia en blockchain">
          <h3 class="wf-subtitle" style="margin:0">Evidencia en blockchain</h3>
          <div id="pilot-proof"><p class="wf-muted">Consultando…</p></div>
          <button class="vis-ctrl-btn" style="align-self:flex-start" onclick="pilotVerifyRecord()">✔ Verificar contra la cadena</button>
          <div id="pilot-verify" class="wf-status" aria-live="polite"></div>
        </section>
      </div>
    </div>
    <section class="wf-card" aria-label="Orquestación de agentes">
      <h3 class="wf-subtitle" style="margin:0">Orquestación determinista de agentes · secuencia fija</h3>
      <div class="agent-steps">${agents}</div>
    </section>
    <section class="wf-card" aria-label="Huellas criptográficas">
      <h3 class="wf-subtitle" style="margin:0">Huellas criptográficas y trazabilidad</h3>
      <dl class="wf-kv">${pKv([
        ['Entrada (input_hash)', pShort(ev.input_hash), ev.input_hash],
        ['Conocimiento (knowledge_hash)', pShort(ev.knowledge_hash), ev.knowledge_hash],
        ['Resultado (result_hash)', pShort(ev.result_hash), ev.result_hash],
        ['Expediente (source_root)', pShort(ev.case_source_root), ev.case_source_root],
        ['Solicitada por', ev.requested_by],
        ['Fecha', pDate(ev.created_at), ev.created_at],
      ])}</dl>
    </section>`;
  document.getElementById('pilot-summary').textContent = s.summary || 'Sin resumen.';
  pilotLoadProof(ev.integrity_record_id);
}

function pilotTechChain(text, cls) {
  const el = document.getElementById('wf-tech-bc-state');
  if (el) { el.textContent = text; el.className = cls || 'wf-muted'; }
}

async function pilotLoadProof(recordId) {
  const el = document.getElementById('pilot-proof');
  if (!el || !recordId) return;
  const { ok, body } = await pFetch('/api/v1/integrity/records/' + encodeURIComponent(recordId) + '/proof');
  if (!ok) { el.innerHTML = '<p class="wf-muted">Sin acceso a la prueba de integridad.</p>'; return; }
  if (body.status !== 'ANCHORED') {
    el.innerHTML = `<p><span class="wf-chip wf-warn">${pEsc(body.status)}</span></p>
      <p class="wf-muted">El trabajador agrupa los registros en un lote Merkle y lo ancla en Besu; se actualiza solo.</p>`;
    pilotTechChain('Evidencia pendiente de anclaje (' + body.status + ').', 'wf-warn');
    setTimeout(() => { if (PILOT.evaluation && PILOT.evaluation.integrity_record_id === recordId) pilotLoadProof(recordId); }, 6000);
    return;
  }
  el.innerHTML = `<p><span class="wf-chip wf-ok">✔ ANCLADA</span></p>
    <dl class="wf-kv">${pKv([
      ['Red', 'Besu QBFT · cadena ' + body.chain_id],
      ['Bloque', body.block_number],
      ['Transacción', pShort(body.tx_hash), body.tx_hash],
      ['Raíz Merkle', pShort(body.merkle_root), body.merkle_root],
      ['Posición', `hoja ${body.leaf_index + 1} de ${body.tree_size} · prueba de ${(body.inclusion_path || []).length} nodos`],
      ['Contrato', pShort(body.contract_address), body.contract_address],
    ])}</dl>`;
  pilotTechChain(`Evidencia anclada en el bloque ${body.block_number} (cadena ${body.chain_id}).`, 'wf-ok');
}

async function pilotVerifyRecord() {
  const el = document.getElementById('pilot-verify');
  if (!PILOT.evaluation) return;
  el.style.color = ''; el.textContent = '⏳ Recalculando la hoja y la prueba, y leyendo la raíz desde la cadena…';
  const { body } = await pFetch('/api/v1/integrity/records/' + encodeURIComponent(PILOT.evaluation.integrity_record_id) + '/verify', { method: 'POST' });
  const okv = body.status === 'VERIFIED';
  const LABELS = { payload_matches_leaf: 'registro = hoja', inclusion_proof_vs_db_root: 'prueba vs. base', inclusion_proof_vs_chain_root: 'prueba vs. cadena', chain_record_count_matches: 'tamaño del lote' };
  el.innerHTML = `<b class="${okv ? 'wf-ok' : 'wf-bad'}">${okv ? '✔ VERIFICADA' : '✘ ' + pEsc(body.status || 'ERROR')}</b><br>` +
    Object.entries(body.checks || {}).map(([k, v]) => `${v ? '✔' : '✘'} ${pEsc(LABELS[k] || k)}`).join(' · ');
}

async function pilotVerifyCase() {
  if (!PILOT.caseRef) return;
  pilotSetStatus('⏳ Recalculando la huella del expediente y comparándola con la evaluación anclada…');
  const { status, body } = await pFetch('/api/v1/cases/' + encodeURIComponent(PILOT.caseRef) + '/integrity');
  if (status === 404) { pilotSetStatus('Primero evalúe la causa: no hay una huella anclada con la cual comparar.', 'var(--warn)'); return; }
  if (status !== 200) { pilotSetStatus('No se pudo verificar: ' + (body.title || status), 'var(--bad)'); return; }
  const integro = body.verdict === 'INTEGRO';
  pilotSetStatus((integro ? '✔ Expediente íntegro' : '✘ ' + body.verdict) + ' · huella actual ' + pShort(body.current_source_root) +
    ' = anclada ' + pShort(body.recorded_source_root), integro ? 'var(--ok)' : 'var(--bad)');
}

async function pilotReview(decision) {
  if (!PILOT.evaluation) return;
  const comment = (document.getElementById('pilot-review-comment') || {}).value || '';
  const { status, body } = await pFetch('/api/v1/workflow-evaluations/' + encodeURIComponent(PILOT.evaluation.evaluation_id) + '/reviews', {
    method: 'POST', body: JSON.stringify({ decision, comment }),
  });
  if (status !== 201) { pilotSetStatus('Revisión rechazada: ' + (body.title || body.code || status), 'var(--bad)'); return; }
  PILOT.evaluation = body;
  pilotRenderEvaluation(body);
  pilotSetStatus('Revisión humana registrada y enviada a anclaje.', 'var(--ok)');
}

async function pilotAnchorNow() {
  pilotSetStatus('⏳ Cerrando el lote Merkle y anclándolo en Besu…');
  const { status, body } = await pFetch('/api/v1/integrity/anchor-batches', { method: 'POST' });
  if (status !== 200) { pilotSetStatus('No se pudo anclar: ' + (body.title || status), 'var(--bad)'); return; }
  const n = (body.anchoring || []).filter(r => r.status === 'ANCHORED').length;
  pilotSetStatus(n ? `${n} lote(s) anclado(s) en la cadena.` : 'No había registros pendientes de anclaje.', 'var(--ok)');
  if (PILOT.evaluation) pilotLoadProof(PILOT.evaluation.integrity_record_id);
}

// ── Arranque: la página solo carga datos con una sesión válida ────────
(function () {
  const legacyBoot = window.pageBoot;
  window.pageBoot = async function () {
    const me = await pilotLoadSession();
    if (!me) {
      const ov = document.getElementById('overlay'); if (ov) ov.classList.remove('show');
      const empty = document.getElementById('wf-empty');
      if (empty) empty.textContent = 'Inicie sesión para consultar el flujo procesal y sus causas asignadas.';
      return;
    }
    await pilotLoadCases();
    if (typeof legacyBoot === 'function') legacyBoot();
    pilotSelectProcess141();
  };

  // El producto se centra en el Proceso 141 (Sumario COGEP): se abre directamente en él.
  function pilotSelectProcess141(attempt = 0) {
    const sel = document.getElementById('wf-proc');
    const opt = sel && [...sel.options].find(o => /^141\b/.test(o.textContent.trim()));
    if (opt) {
      if (sel.value !== opt.value && typeof wfLoadProcess === 'function') { sel.value = opt.value; wfLoadProcess(opt.value); }
      return;
    }
    if (attempt < 40) setTimeout(() => pilotSelectProcess141(attempt + 1), 250);
  }
})();

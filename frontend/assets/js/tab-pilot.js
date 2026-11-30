// ════════════════════════════════════════════════════════════════════
//  PILOTO INTEGRADO — Módulo 06 (Plan TIC)
//  · Sesión Zero Trust con Keycloak (BFF: el navegador nunca ve tokens)
//  · Evaluación con el orquestador de agentes y revisión humana
//  · Evidencia anclada en Fabric, compatibilidad Besu y recibos del testigo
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
        <span class="wf-session__meta">Inicie sesión con su cuenta del piloto local (Keycloak). Las causas requieren una sesión autorizada.</span></div>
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

async function pilotLoadSecurity() {
  if (!pHas('audit:read')) return;
  let panel = document.getElementById('pilot-security');
  if (!panel) {
    panel = document.createElement('section'); panel.id = 'pilot-security'; panel.className = 'panel';
    panel.setAttribute('aria-label', 'Seguridad del piloto');
    document.getElementById('pilot-session').insertAdjacentElement('afterend', panel);
  }
  const [status, alerts] = await Promise.all([pFetch('/api/v1/security/status'), pFetch('/api/v1/security/alerts')]);
  if (!status.ok || !alerts.ok) { panel.textContent = 'No se pudo consultar el estado de seguridad.'; return; }
  const s = status.body;
  const labels = {REPEATED_ACCESS_DENIAL:'Accesos denegados repetidos', MTLS_REJECTED:'Conexión de servicio rechazada',
    CERTIFICATE_REVOKED:'Certificado retirado', CERTIFICATE_EXPIRING:'Certificado próximo a vencer', INTEGRITY_DIVERGENCE:'Divergencia de integridad'};
  panel.innerHTML = `<div class="ph"><h2 class="ptitle">Seguridad del piloto local</h2>
    <button class="vis-ctrl-btn" onclick="pilotLoadSecurity()">Actualizar</button></div>
    <div class="pbody"><p>Directorio local. La federación institucional aún no está validada.</p>
    <dl class="wf-kv">${pKv([
      ['Validación de sesión en cada petición', s.online_token_introspection ? 'Activa' : 'Inactiva'],
      ['Vigencia máxima de asignación', s.assignment_max_age_seconds + ' segundos'],
      ['Conciliación de asignaciones', s.assignment_reconcile_seconds + ' segundos'],
      ['Asignaciones caducadas', s.stale_assignments], ['Alertas sin atender', s.open_alerts]])}</dl>
    <div class="xai-list">${(alerts.body.items || []).slice(0,20).map(a => `<article class="wf-card">
      <b>${pEsc(labels[a.kind] || a.kind)}</b><span> · ${pEsc(pDate(a.created_at))}</span>
      <p>${a.acknowledged_at ? 'Atendida' : 'Pendiente de atención'} · Evidencia ${pEsc(pShort(a.integrity_record_id))}</p>
      ${!a.acknowledged_at && pHas('security:manage') ? `<button class="vis-ctrl-btn" data-alert="${pEsc(a.id)}">Marcar como atendida</button>` : ''}
      </article>`).join('') || '<p>No hay alertas registradas.</p>'}</div></div>`;
  panel.querySelectorAll('[data-alert]').forEach(button => button.addEventListener('click', async () => {
    button.disabled = true;
    const response = await pFetch('/api/v1/security/alerts/' + encodeURIComponent(button.dataset.alert) + '/acknowledge', {method:'POST'});
    if (response.ok) await pilotLoadSecurity();
    else { button.disabled = false; button.textContent = 'No se pudo atender; reintentar'; }
  }));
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
  const requested = new URLSearchParams(location.search).get('evaluation_id');
  if (requested && /^[0-9a-f-]{36}$/.test(requested)) {
    const selected = await pFetch('/api/v1/workflow-evaluations/' + encodeURIComponent(requested));
    if (selected.ok && selected.body.case_ref === PILOT.caseRef) {
      PILOT.evaluation = selected.body; pilotRenderEvaluation(selected.body);
    }
  }
  const runs = await pFetch('/api/v1/workflow-runs?case_ref=' + encodeURIComponent(PILOT.caseRef));
  const active = runs.ok && (runs.body.items || []).find(r => ['QUEUED','RUNNING','RETRY_WAIT'].includes(r.status));
  if (active) await pilotWatchRun(active.id, PILOT.caseRef);
};

async function pilotEvaluate() {
  if (!PILOT.caseRef) return;
  pilotSetStatus('⏳ Orquestando los agentes…');
  const key = (crypto.randomUUID && crypto.randomUUID()) || String(Date.now());
  const { status, body } = await pFetch('/api/v1/workflow-runs', {
    method: 'POST', headers: { 'Idempotency-Key': key },
    body: JSON.stringify({ case_ref: PILOT.caseRef, purpose: 'JUDICIAL_SUPPORT' }),
  });
  if (status !== 202) { pilotSetStatus('No se pudo iniciar: ' + (body.title || body.code || status), 'var(--bad)'); return; }
  await pilotWatchRun(body.id, PILOT.caseRef);
}

async function pilotWatchRun(runId, caseRef) {
  if (PILOT.caseRef !== caseRef) return;
  const {ok, body} = await pFetch('/api/v1/workflow-runs/' + encodeURIComponent(runId));
  if (!ok) { pilotSetStatus('No se pudo consultar la ejecución. Puede recuperar su avance al seleccionar esta causa.'); return; }
  if (body.evaluation_id) {
    await pilotShowEvaluation(body.evaluation_id);
    pilotSetStatus('Flujo completado: ' + body.step + ' pasos guardados. ' + (body.status === 'AWAITING_REVIEW' ? 'Pendiente de revisión humana.' : 'Resultado disponible.'), 'var(--ok)');
  } else if (['FAILED','CANCELLED'].includes(body.status)) {
    pilotSetStatus('Ejecución ' + body.status + ': ' + (body.error_code || 'cancelada por el solicitante') + '. Puede iniciar otra evaluación.', 'var(--bad)');
  } else {
    pilotSetStatus('Ejecución ' + body.status + ' · paso ' + body.step + '/' + body.total_steps + ' · intento ' + body.attempts + '. El progreso está guardado.');
    setTimeout(() => pilotWatchRun(runId, caseRef).catch(() => pilotSetStatus('Conexión interrumpida. El trabajo sigue guardado.')), 2000);
  }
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
  documents: 'Documentos', facts: 'Hechos', verified: 'Verificados', consistent_dates: 'Fechas coinciden',
  articles_indexed: 'Artículos', rules_with_norm: 'Reglas con norma', source_hash: 'Huella COGEP', index: 'Índice',
  explanations: 'Explicaciones', with_document_evidence: 'Con evidencia doc.',
};
const AGENT_NAMES = {
  'expediente-ingestion': 'Ingesta del expediente', 'act-mapping': 'Mapeo de actos', 'cogep-rules': 'Reglas COGEP',
  'document-evidence': 'Evidencia documental', 'legal-retrieval': 'Recuperación normativa (RAG)',
  'xai-explanation': 'Explicación XAI', 'integrity-registration': 'Registro de integridad',
};
const CONF_COL = { ALTA: 'var(--ok)', MEDIA: 'var(--warn)', BAJA: 'var(--bad)', NO_APLICA: 'var(--muted)' };
const CONSIST_TXT = { CONSISTENT: '✔ coincide con el SATJE', INCONSISTENT: '✘ difiere del SATJE', NOT_VERIFIABLE: 'sin fecha comparable' };
const CONSIST_CLS = { CONSISTENT: 'wf-ok', INCONSISTENT: 'wf-bad', NOT_VERIFIABLE: 'wf-off' };

function pAgentValue(key, value) {
  if (typeof value === 'boolean') return value ? 'sí' : 'no';
  if (key === 'coverage') return Math.round(Number(value) * 100) + ' %';
  if (typeof value === 'string' && value.length > 24) return pShort(value);
  return value == null ? '—' : String(value);
}

// Fragmento literal con el hallazgo resaltado (todo escapado).
function pFragment(fact) {
  if (!fact) return '';
  const frag = String(fact.fragment || '');
  const [a, b] = (fact.details && fact.details.highlight) || [0, 0];
  const mid = b > a ? `<mark>${pEsc(frag.slice(a, b))}</mark>` : '';
  return `<blockquote class="xai-quote">${pEsc(frag.slice(0, a))}${mid}${pEsc(frag.slice(b > a ? b : a))}</blockquote>`;
}

function pXaiMetrics(m) {
  if (!m) return '';
  const cell = (num, den, label, cls) => `<div><b class="${cls || ''}">${pEsc(num)}${den != null ? '<small>/' + pEsc(den) + '</small>' : ''}</b><span>${pEsc(label)}</span></div>`;
  return `<div class="xai-metrics">
    ${cell(m.rules_with_norm_text, m.rules, 'Reglas con norma recuperada', 'wf-ok')}
    ${cell(m.rules_with_document_evidence, m.rules_evaluated, 'Reglas con evidencia documental utilizable')}
    ${cell(m.rules_with_both_dates_verified || 0, m.rules_evaluated, 'Ambas fechas corroboradas')}
    ${cell(m.rules_with_reproducible_calculation || 0, m.rules_evaluated, 'Cálculos reproducidos')}
    ${cell(m.facts_literally_verified, m.facts, 'Hechos verificados literalmente', 'wf-ok')}
    ${cell(m.date_consistent, (m.date_consistent || 0) + (m.date_inconsistent || 0), 'Fechas que coinciden con el SATJE', m.date_inconsistent ? 'wf-bad' : 'wf-ok')}
    ${cell(m.citations_cogep_valid, (m.citations_cogep_valid || 0) + (m.citations_cogep_invalid || 0), 'Citas COGEP válidas', m.citations_cogep_invalid ? 'wf-bad' : 'wf-ok')}
    ${cell(m.documents, null, 'Documentos analizados')}
  </div>`;
}

function pRuleExplanation(x, i) {
  const c = (typeof SALUD_COL !== 'undefined' ? SALUD_COL : {})[x.status] || '#64748b';
  const conf = x.confidence || {};
  const norm = x.norm || {};
  const calc = x.calculation;
  const facts = x.facts || {};
  const normHtml = (norm.articles || []).map(a => `
      <div class="xai-norm"><div class="xai-norm__head"><b>${pEsc(a.label)}</b> · ${pEsc(a.title)}
        <span class="wf-muted">COGEP, pág. ${pEsc(a.page)}</span></div>
        <blockquote class="xai-quote">${pEsc(a.excerpt)}</blockquote></div>`).join('')
    || `<p class="wf-muted">No se recuperó el texto de ${pEsc(norm.reference)}.</p>`;
  const normNote = `<p class="wf-muted">${pEsc(norm.temporal_note || '')}</p>${!norm.found ? '<p class="wf-warn">Referencia no recuperada completamente.</p>' : ''}`;
  const relHtml = (x.related_articles || []).map(r => `<li><b>${pEsc(r.article)}</b> · ${pEsc(r.title)}
      <span class="wf-muted">(pág. ${pEsc(r.page)}, BM25 ${pEsc(r.score)})</span><br>
      ${Object.entries(r.matched_terms || {}).map(([t, w]) => `<span class="xai-term">${pEsc(t)}: ${pEsc(w)}</span>`).join(' ')}</li>`).join('');
  const factRow = (side, label) => {
    const f = facts[side] || {};
    return [label, f.date ? `${f.act_name}: ${f.date}${f.satje_seq ? ' · actuación n.º ' + f.satje_seq : ''}` : `${f.act_name || '—'}: no registrado`,
      f.satje_activity ? `${f.satje_activity} (${f.source})` : f.source];
  };
  const evHtml = (x.document_evidence || []).map(e => `
      <div class="xai-evidence">
        <div class="xai-evidence__head"><b>📄 ${pEsc(e.file)}</b>${e.fact ? ` · página ${pEsc(e.fact.page)}` : ''}
          <span class="${CONSIST_CLS[(e.consistency || {}).status] || 'wf-off'}">${pEsc(CONSIST_TXT[(e.consistency || {}).status] || '')}</span>
          ${e.fact ? `<span class="${e.fact.literal_verified ? 'wf-ok' : 'wf-bad'}">${e.fact.literal_verified ? '✔ verificado literalmente' : '✘ no verificado'}</span>` : ''}</div>
        ${e.fact ? pFragment(e.fact) : '<p class="wf-muted">El documento no contiene una fecha de pronunciamiento extraíble.</p>'}
      </div>`).join('') || '<p class="wf-muted">No hay documentos de la causa asociados a estos actos.</p>';
  const calcHtml = calc ? `<dl class="wf-kv">${pKv([
      ['Desde → hasta', `${calc.from_date} → ${calc.to_date}`],
      ['Días calendario', calc.calendar_days],
      ['No laborables excluidos', `${calc.non_working_days}${calc.holidays_in_range.length ? ' (feriados: ' + calc.holidays_in_range.join(', ') + ')' : ''}`],
      ['Días hábiles', calc.business_days],
      ['Reproducción del motor', calc.matches_engine ? 'Coincide' : 'No coincide: requiere revisión'],
      ['Criterio de clasificación', `CUMPLE ≤ ${calc.deadline_days}; ALERTA ≤ ${calc.deadline_days * calc.alert_factor}; INCUMPLE por encima`],
      ['Término legal', `${calc.deadline_days} días · vence ${calc.deadline_date || '—'}`],
      [calc.excess_days ? 'Exceso' : 'Margen', `${calc.excess_days || calc.margin_days} día(s) hábil(es)`],
    ])}</dl>` : '<p class="wf-muted">No hay cálculo: la regla no es evaluable con los datos disponibles.</p>';
  const narrative = (x.narrative || []).map(n => `<li>${pEsc(n.text)}${(n.refs || []).length ? ` <span class="xai-ref">[${pEsc(n.refs.join(', '))}]</span>` : ''}</li>`).join('');

  return `<details class="xai-rule" style="color:${c}" ${i === 0 ? '' : ''}>
    <summary class="wf-rule">
      <span class="wf-dot"></span>
      <span class="wf-rule__name">${pEsc(x.name)} <small>(${pEsc(norm.reference)})</small></span>
      <span class="xai-rule__chips"><span class="wf-chip">${pEsc(x.status)}</span>
        <span class="wf-chip" style="color:${CONF_COL[conf.level] || 'var(--muted)'}">confianza ${pEsc((conf.level || '').replace('_', ' ').toLowerCase())}</span></span>
    </summary>
    <div class="xai-detail">
      <div class="xai-detail__cols">
        <section><h4 class="wf-subtitle">⚖ Norma aplicada</h4>${normHtml}${normNote}
          ${relHtml ? `<h4 class="wf-subtitle">Artículos relacionados (RAG)</h4><ul class="xai-list">${relHtml}</ul>` : ''}</section>
        <section><h4 class="wf-subtitle">📌 Hechos del expediente</h4>
          <dl class="wf-kv wf-kv--wrap">${pKv([factRow('from', 'Acto inicial'), factRow('to', 'Acto final')])}</dl>
          <h4 class="wf-subtitle">📄 Evidencia documental</h4>${evHtml}
          <h4 class="wf-subtitle">🧮 Cálculo</h4>${calcHtml}</section>
      </div>
      <div class="xai-detail__foot">
        <div class="wf-callout" style="--accent:${c}"><b>Contrafactual.</b> ${pEsc(x.counterfactual || '—')}</div>
        <div class="wf-callout" style="--accent:${CONF_COL[conf.level] || 'var(--muted)'}"><b>Confianza ${pEsc(conf.level || '')} (${pEsc(conf.score)}).</b>
          <p>Índice heurístico de respaldo, no probabilidad de acierto ni medida de validez jurídica.</p>
          <ul class="xai-list">${(conf.reasons || []).map(r => `<li>${pEsc(r)}</li>`).join('')}</ul></div>
      </div>
      <h4 class="wf-subtitle">Explicación en lenguaje natural (generación restringida a evidencia verificada)</h4>
      <ol class="xai-narrative">${narrative}</ol>
    </div>
  </details>`;
}

function pDocuments(docs) {
  if (!docs || !docs.length) return '<p class="wf-muted">La causa no tiene documentos disponibles en el expediente local. Las reglas se evaluaron solo con las actuaciones estructuradas del SATJE.</p>';
  return docs.map(d => {
    const facts = d.facts || [];
    const ocrFacts = facts.filter(f => (f.details || {}).text_source === 'ocr');
    const cites = facts.filter(f => f.factor === 'legal_citation');
    const reqs = facts.filter(f => f.factor === 'requirement');
    const dc = d.date_consistency || {};
    const citeChips = cites.map(f => {
      const law = (f.details || {}).law; const ok = (f.details || {}).article_exists;
      const isOcr = (f.details || {}).text_source === 'ocr';
      const cls = isOcr ? 'wf-warn' : ok === true ? 'wf-ok' : ok === false ? 'wf-bad' : 'wf-off';
      return `<span class="xai-term ${cls}" title="${pEsc(f.fragment)}">${pEsc(f.value)}${law && law !== 'COGEP' ? ' · ' + pEsc(law.replace('_', ' ').toLowerCase()) : ''}${isOcr ? ' · OCR por revisar' : ''}</span>`;
    }).join(' ');
    const findings = (d.findings || []).map(f => `<li class="${f.type === 'ERROR' ? 'wf-bad' : 'wf-warn'}">${pEsc(f.type)} · ${pEsc(f.check)} ${f.legal_basis ? '(' + pEsc(f.legal_basis) + ')' : ''} — <span class="wf-muted">${pEsc(f.detail)}</span></li>`).join('');
    return `<article class="xai-doc">
      <div class="xai-doc__head"><b>📄 ${pEsc(d.file)}</b>
        <span class="wf-muted">${pEsc(d.pages ?? '—')}${d.total_pages ? ' / ' + pEsc(d.total_pages) : ''} pág. · acto: ${pEsc(d.act_name || 'no identificado')} · actuación: ${pEsc(d.linked_activity || '—')}</span></div>
      <dl class="wf-kv wf-kv--wrap">${pKv([
        ['Fecha del documento', dc.document_value ? `${dc.document_value} (SATJE: ${dc.satje_value})` : '—'],
        ['Consistencia', CONSIST_TXT[dc.status] || '—'],
        ['Estado del análisis', d.status || '—'],
        ['Asociación documental', d.link_reason || '—'],
        ['Hechos extraídos', `${facts.length} · ${facts.filter(f => f.literal_verified).length} verificados literalmente`],
        ['Páginas con OCR', (d.ocr_pages || []).join(', ') || '—'],
        ['Páginas sin texto suficiente', (d.empty_pages || []).join(', ') || '—'],
        ['Páginas con error OCR', Object.keys(d.ocr_errors || {}).join(', ') || '—'],
        ['Motor OCR', d.ocr_engine ? `${d.ocr_engine.version || d.ocr_engine.name} · ${d.ocr_engine.language} · ${d.ocr_engine.dpi} dpi` : '—'],
        ['Duplicado de', d.duplicate_of || '—'],
        ['Requisitos con evidencia', `${reqs.length}`],
        ['Huella del documento', pShort(d.sha256), d.sha256],
      ])}</dl>
      ${cites.length ? `<div><h4 class="wf-subtitle">Citas normativas detectadas</h4>${citeChips}</div>` : ''}
      ${ocrFacts.length ? `<div><h4 class="wf-subtitle">Indicios OCR · requieren cotejo con la página original</h4><ul class="xai-list">${ocrFacts.map(f => `<li>Página ${pEsc(f.page)} · ${pEsc(f.factor)}: ${pEsc(f.fragment)}</li>`).join('')}</ul></div>` : ''}
      ${findings ? `<div><h4 class="wf-subtitle">Hallazgos</h4><ul class="xai-list">${findings}</ul></div>` : ''}
    </article>`;
  }).join('');
}

function pModels(models) {
  return `<dl class="wf-kv wf-kv--wrap">${pKv((models || []).map(m => [m.component, `${m.id || '—'} · ${m.kind} — ${m.decides}`]))}</dl>`;
}

function pilotRenderEvaluation(ev) {
  const box = document.getElementById('pilot-result');
  box.hidden = false;
  const col = STATUS_COL[ev.status] || 'var(--cyan)';
  const badge = document.getElementById('pilot-badge');
  badge.textContent = (STATUS_TXT[ev.status] || ev.status) + ' · revisión ' + (REVIEW_TXT[ev.review_status] || ev.review_status);
  badge.style.color = col;
  const xai = ev.xai || {};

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

  const explanations = xai.explanations
    ? xai.explanations.map(pRuleExplanation).join('')
    : '<p class="wf-muted">Esta evaluación se generó con una versión anterior del motor XAI. Pulse «Evaluar con agentes» para obtener la explicación completa.</p>';

  const reviews = (ev.reviews || []).map(r => `<p class="review-item">✔ <b>${pEsc(REVIEW_TXT[r.decision] || r.decision)}</b>
      por ${pEsc(r.reviewer)} · ${pEsc(pDate(r.created_at))}${r.comment ? `<br><span class="wf-muted">“${pEsc(r.comment)}”</span>` : ''}</p>`).join('');
  const canReview = pHas('workflow:review') && ['PENDING','NOT_REQUIRED'].includes(ev.review_status) && PILOT.me && PILOT.me.subject !== ev.requested_by;
  const reviewHint = ev.review_status === 'PENDING' && !canReview
    ? '<p class="wf-muted">Pendiente: debe registrarla un usuario con rol de revisor distinto de quien solicitó la evaluación.</p>' : '';
  const s = ev.summary || {};

  box.innerHTML = `
    <div class="pilot-cols">
      <section class="wf-card" aria-label="Resultado explicable">
        <h3 class="wf-subtitle" style="margin:0">Resultado explicable · apoyo, no decisión</h3>
        <div class="wf-callout" style="--accent:${col}" id="pilot-summary"></div>
        ${pXaiMetrics(xai.metrics)}
        <p class="wf-muted">Despliegue cada regla en «Explicación por regla» para ver la norma, los hechos, la evidencia y el cálculo.</p>
      </section>
      <div class="pilot-stack">
        <section class="wf-card review-box" aria-label="Revisión humana">
          <h3 class="wf-subtitle" style="margin:0">Revisión humana</h3>
          ${reviews || '<p class="wf-muted">Sin revisión registrada.</p>'}
          ${reviewHint}
          ${ev.review_status === 'NOT_REQUIRED' ? '<p class="wf-muted">El motor no exige revisión, pero una confirmación independiente es necesaria para incluir esta causa en Open Data.</p>' : ''}
          ${canReview ? `<label class="wf-field"><span>Observación del revisor (obligatoria al corregir o rechazar)</span>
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
          <button class="vis-ctrl-btn" style="align-self:flex-start" onclick="pilotVerifyRecord()">✔ Verificar explicación y anclaje</button>
          <div id="pilot-verify" class="wf-status" aria-live="polite"></div>
        </section>
      </div>
    </div>
    <section class="wf-card" aria-label="Explicación por regla">
      <h3 class="wf-subtitle" style="margin:0">🧠 Explicación por regla (XAI) · norma, hechos, evidencia, cálculo y contrafactual</h3>
      <div class="xai-rules">${explanations}</div>
    </section>
    <section class="wf-card" aria-label="Evidencia documental">
      <h3 class="wf-subtitle" style="margin:0">📄 Evidencia documental · extracción con página y fragmento verificados</h3>
      <div class="xai-docs">${pDocuments(xai.documents)}</div>
    </section>
    <section class="wf-card" aria-label="Orquestación de agentes">
      <h3 class="wf-subtitle" style="margin:0">Orquestación determinista de agentes · secuencia fija</h3>
      <div class="agent-steps">${agents}</div>
    </section>
    <div class="pilot-cols">
      <section class="wf-card" aria-label="Huellas criptográficas">
        <h3 class="wf-subtitle" style="margin:0">Huellas criptográficas y trazabilidad</h3>
        <dl class="wf-kv">${pKv([
          ['Entrada', pShort(ev.input_hash), ev.input_hash],
          ['Conocimiento', pShort(ev.knowledge_hash), ev.knowledge_hash],
          ['Evidencia', pShort(xai.evidence_hash), xai.evidence_hash],
          ['Resultado', pShort(ev.result_hash), ev.result_hash],
          ['Expediente', pShort(ev.case_source_root), ev.case_source_root],
          ['Solicitada por', ev.requested_by],
          ['Fecha', pDate(ev.created_at), ev.created_at],
        ])}</dl>
      </section>
      <section class="wf-card" aria-label="Registro de modelos">
        <h3 class="wf-subtitle" style="margin:0">Registro de modelos y componentes de IA</h3>
        ${pModels(xai.models)}
      </section>
    </div>
    <section class="wf-card" aria-label="Consulta normativa">
      <h3 class="wf-subtitle" style="margin:0">🔎 Consulta normativa del COGEP (recuperación explicable)</h3>
      <div class="xai-search">
        <label class="wf-field"><span>Pregunta o referencia (por ejemplo: «término para contestar la demanda» o «Art. 333»)</span>
          <input id="pilot-legal-q" type="search" maxlength="200" onkeydown="if(event.key==='Enter')pilotLegalSearch()"></label>
        <button class="vis-ctrl-btn" onclick="pilotLegalSearch()">Buscar</button>
      </div>
      <div id="pilot-legal-results" class="xai-list" aria-live="polite"></div>
    </section>`;
  document.getElementById('pilot-summary').textContent = s.summary || 'Sin resumen.';
  pilotLoadProof(ev.integrity_record_id);
}

async function pilotLegalSearch() {
  const q = (document.getElementById('pilot-legal-q') || {}).value || '';
  const out = document.getElementById('pilot-legal-results');
  if (q.trim().length < 3) { out.innerHTML = '<p class="wf-muted">Escriba al menos 3 caracteres.</p>'; return; }
  out.innerHTML = '<p class="wf-muted">Buscando…</p>';
  const { ok, body } = await pFetch('/api/v1/xai/legal-search?q=' + encodeURIComponent(q.trim()));
  if (!ok) { out.innerHTML = '<p class="wf-bad">No se pudo consultar el índice normativo.</p>'; return; }
  out.innerHTML = (body.items || []).map(r => `<div class="xai-norm">
      <div class="xai-norm__head"><b>${pEsc(r.article)}</b> · ${pEsc(r.title)} <span class="wf-muted">pág. ${pEsc(r.page)} ·
        ${r.score == null ? 'referencia directa' : 'BM25 ' + pEsc(r.score)}</span></div>
      ${Object.keys(r.matched_terms || {}).length ? `<div>${Object.entries(r.matched_terms).map(([t, w]) => `<span class="xai-term" title="peso ${pEsc(w)}">${pEsc(t)}</span>`).join(' ')}</div>` : ''}
      <blockquote class="xai-quote">${pEsc(r.excerpt)}</blockquote></div>`).join('') || '<p class="wf-muted">Sin resultados.</p>';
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
      <p class="wf-muted">El trabajador agrupa los registros en un lote Merkle y los envía a la red. El estado se actualiza automáticamente.</p>`;
    pilotTechChain('Evidencia pendiente de anclaje (' + body.status + ').', 'wf-warn');
    setTimeout(() => { if (PILOT.evaluation && PILOT.evaluation.integrity_record_id === recordId) pilotLoadProof(recordId); }, 6000);
    return;
  }
  el.innerHTML = `<p><span class="wf-chip wf-ok">✔ ANCLADA</span></p>
    <dl class="wf-kv">${pKv([
      ['Red', body.backend === 'fabric' ? 'Hyperledger Fabric · Raft · canal ' + body.channel : 'Besu QBFT · cadena ' + body.chain_id],
      ['Bloque', body.block_number],
      ['Transacción', pShort(body.tx_hash), body.tx_hash],
      ['Raíz Merkle', pShort(body.merkle_root), body.merkle_root],
      ['Posición', `hoja ${body.leaf_index + 1} de ${body.tree_size} · prueba de ${(body.inclusion_path || []).length} nodos`],
      ['Contrato', pShort(body.contract_address), body.contract_address],
      ['Testigo', body.witness_status || 'PENDING'],
      ['Esquema del registro', body.record_schema_version === 2 ? 'S7 · JCS · sal de 32 bytes' : 'Versión anterior conservada'],
    ])}</dl><p class="wf-muted">El recibo del testigo permite comprobar la raíz por separado. Un testigo local de laboratorio no aporta independencia institucional.</p>
    <button class="vis-ctrl-btn" onclick="pilotExportProof()">Descargar prueba verificable</button>
    <button class="vis-ctrl-btn" onclick="pilotShowTrace()">Ver procedencia del registro</button>
    <div id="pilot-record-trace" class="wf-muted"></div>`;
  pilotTechChain(`Evidencia anclada en el bloque ${body.block_number} (${body.backend === 'fabric' ? 'Fabric' : 'Besu'}).`, 'wf-ok');
}

async function pilotExportProof() {
  if (!PILOT.evaluation) return;
  const { ok, body } = await pFetch('/api/v1/integrity/records/' + encodeURIComponent(PILOT.evaluation.integrity_record_id) + '/export');
  if (!ok) { pilotSetStatus('No se pudo exportar la prueba.', 'var(--bad)'); return; }
  const url = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], {type:'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = 'prueba-integridad.json'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function pilotShowTrace() {
  if (!PILOT.evaluation) return;
  const { ok, body } = await pFetch('/api/v1/integrity/records/' + encodeURIComponent(PILOT.evaluation.integrity_record_id) + '/trace');
  const el = document.getElementById('pilot-record-trace');
  if (!el) return;
  el.textContent = ok ? JSON.stringify(body, null, 2) : 'No se pudo consultar la procedencia.';
  el.style.whiteSpace = 'pre-wrap'; el.style.overflowWrap = 'anywhere';
}

async function pilotVerifyRecord() {
  const el = document.getElementById('pilot-verify');
  if (!PILOT.evaluation) return;
  el.style.color = ''; el.textContent = '⏳ Recalculando la hoja y la prueba, y leyendo la raíz desde la cadena…';
  const { body } = await pFetch('/api/v1/workflow-evaluations/' + encodeURIComponent(PILOT.evaluation.evaluation_id) + '/verify', { method: 'POST' });
  const okv = body.status === 'VERIFIED';
  const LABELS = { payload_matches_leaf: 'registro = hoja', inclusion_proof_vs_db_root: 'prueba vs. base', inclusion_proof_vs_chain_root: 'prueba vs. cadena', chain_record_count_matches: 'tamaño del lote' };
  Object.assign(LABELS, { result_matches_record: 'explicación y resultado', evidence_matches_hash: 'evidencia completa', schema_matches: 'versión de integridad', evaluation_id_matches: 'evaluación original' });
  LABELS.document_sources_unchanged = 'archivos originales sin cambios';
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
  pilotSetStatus('⏳ Cerrando el lote Merkle y registrándolo en la red…');
  const { status, body } = await pFetch('/api/v1/integrity/anchor-batches', { method: 'POST' });
  if (status !== 200) { pilotSetStatus('No se pudo anclar: ' + (body.title || status), 'var(--bad)'); return; }
  const n = (body.anchoring || []).filter(r => r.status === 'ANCHORED').length;
  const pending = (body.anchoring || []).some(r => r.status !== 'ANCHORED');
  pilotSetStatus(pending ? 'Hay lotes pendientes o en conflicto. El trabajador conservará los pendientes y reintentará.' : n ? `${n} lote(s) anclado(s) en la cadena.` : 'No había registros pendientes de anclaje.', pending ? 'var(--warn)' : 'var(--ok)');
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
    await pilotLoadSecurity();
    if (typeof legacyBoot === 'function') legacyBoot();
    pilotSelectProcess141();
    pilotSelectRequestedCase();
  };

  function pilotSelectRequestedCase(attempt = 0) {
    const ref = new URLSearchParams(location.search).get('case_ref');
    if (!ref) return;
    const pair = Object.entries(PILOT.cases).find(([, c]) => c.case_ref === ref);
    const select = document.getElementById('wf-causa');
    if (pair && select && [...select.options].some(o => o.value === pair[0])) {
      select.value = pair[0]; wfLoadCausa(pair[0]); return;
    }
    if (attempt < 40) setTimeout(() => pilotSelectRequestedCase(attempt + 1), 250);
  }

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

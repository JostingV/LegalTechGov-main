'use strict';
// All dynamic content is textContent; no dataset, criterion or reason is HTML.
let identity = {permissions: []};
const has = permission => (identity.permissions || []).includes(permission);
const el = id => document.getElementById(id);
const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };
function notice(message) { el('notice').textContent = message; }
function link(text, href) { const n = node('a', text); n.href = href; return n; }
function button(text, action, secondary = false) {
  const n = node('button', text, secondary ? 'secondary' : ''); n.type = 'button';
  n.addEventListener('click', async () => { n.disabled = true; try { await action(); } catch (e) { notice(e.message); } finally { n.disabled = false; } }); return n;
}
async function api(path, method = 'GET', body, key) {
  const headers = {'Content-Type': 'application/json'};
  if (key) headers['Idempotency-Key'] = key;
  const response = await fetch(path, {method, credentials: 'same-origin', headers, body: body === undefined ? undefined : JSON.stringify(body)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.title || result.error || 'No se pudo completar la solicitud');
  return result;
}
function rowsTable(rows) {
  const wrap = node('div', null, 'table-wrap'), table = node('table'), head = node('tr');
  ['Proceso', 'Categoría', 'Casos (redondeados)'].forEach(t => head.append(node('th', t))); table.append(head);
  rows.forEach(r => { const tr = node('tr'); [r.process, r.outcome, r.cases_rounded].forEach(v => tr.append(node('td', v))); table.append(tr); });
  wrap.append(table); return wrap;
}
async function catalog() {
  const data = await api('/api/public/opendata/catalog'), box = el('catalog-items'); box.replaceChildren();
  if (!data['dcat:dataset'].length) box.append(node('p', 'Aún no hay datasets publicados. El catálogo aparecerá aquí tras la revisión y publicación autorizadas.', 'empty'));
  for (const d of data['dcat:dataset']) {
    const id = d['dct:identifier'], path = '/api/public/opendata/datasets/' + encodeURIComponent(id), card = node('article', null, 'card');
    card.append(node('span', 'VERSIÓN ' + d['dcat:version'], 'badge'), node('h3', d['dct:title']), node('p', d['dct:description']));
    const actions = node('div', null, 'actions');
    ['csv','json','jsonld','proof'].forEach(fmt => actions.append(link(fmt === 'proof' ? 'Evidencia' : fmt.toUpperCase(), path + '/' + fmt)));
    actions.append(button('Ver datos y evidencia', async () => {
      const values = await api(path + '/json'), proof = await api(path + '/proof');
      preview.replaceChildren(rowsTable(values.data), node('p', 'Integridad: ' + proof.verification.status), node('pre', 'SHA-256 del contenido: ' + proof.content_hash));
    }, true));
    const preview = node('div'); card.append(actions, preview); box.append(card);
  }
}
function lotBody() {
  const kind = el('lot-kind').value, criteria = {kind, size: Number(el('lot-size').value), random_percent: Number(el('lot-random').value)};
  if (kind === 'UNIT') criteria.unit = el('lot-unit').value.trim();
  if (kind === 'PERIOD') { criteria.start = el('lot-start').value; criteria.end = el('lot-end').value; }
  return {criteria, reason: el('lot-reason').value.trim()};
}
async function lots() {
  const data = await api('/api/v1/review-batches'), box = el('lot-items'); box.replaceChildren();
  if (!data.items.length) box.append(node('p', 'Todavía no se han solicitado lotes.', 'empty'));
  data.items.forEach(r => {
    const card = node('article', null, 'card'); card.append(node('span', r.criteria.kind, 'badge'), node('h3', 'Lote ' + r.batch_id.slice(0,8)),
      node('p', new Date(r.created_at).toLocaleString('es')), button('Ver avance y prioridades', () => showLot(r.batch_id))); box.append(card);
  });
  await schedules();
}
async function showLot(id) {
  const data = await api('/api/v1/review-batches/' + encodeURIComponent(id)), box = el('lot-detail'); box.replaceChildren();
  box.append(node('h3', 'Avance: ' + data.completed + ' / ' + data.total + ' casos procesados'), node('p', data.reason),
    node('p', 'Prioridad COGEP: plazos excedidos, alertas, evidencia insuficiente y controles de cobertura.'),
    button('Actualizar este lote', () => showLot(id), true));
  const wrap = node('div', null, 'table-wrap'), table = node('table'), head = node('tr');
  ['Caso aleatorio', 'Estado', 'Motivo de prioridad', 'Acción'].forEach(t => head.append(node('th', t))); table.append(head);
  for (const item of data.items) {
    const tr = node('tr'); tr.append(node('td', item.item_id.slice(0,8) + (item.random_selection ? ' · muestra aleatoria' : '')),
      node('td', item.status + ' · paso ' + item.step), node('td', item.priority.reason + ' ' + item.priority.rules.map(r => r.rule_id).join(', ')));
    const action = node('td'); action.append(button('Abrir caso', async () => {
      const result = await api('/api/v1/review-batches/' + encodeURIComponent(id) + '/items/' + encodeURIComponent(item.item_id));
      location.href = 'workflow.html?case_ref=' + encodeURIComponent(result.case_ref) + (result.evaluation_id ? '&evaluation_id=' + encodeURIComponent(result.evaluation_id) : '');
    }, true)); tr.append(action); table.append(tr);
  }
  wrap.append(table); box.append(wrap);
}
async function schedules() {
  const data = await api('/api/v1/workflow-schedules'), box = el('schedule-items'); box.replaceChildren();
  if (!data.items.length) box.append(node('p', 'Sin programaciones. La periodicidad predeterminada es de 14 días.'));
  data.items.forEach(s => { const row = node('div', null, 'card'); row.append(node('p', (s.enabled ? 'Activa' : 'Pausada') + ' · cada ' + s.interval_days + ' días · próxima: ' + new Date(s.next_run_at).toLocaleString('es')),
    node('p', s.reason + (s.last_error ? ' · último resultado: ' + s.last_error : '')),
    button(s.enabled ? 'Pausar' : 'Activar', async () => { await api('/api/v1/workflow-schedules/' + encodeURIComponent(s.id) + '/state', 'POST', {enabled: !s.enabled}); await schedules(); }, true)); box.append(row); });
}
async function candidates() {
  const data = await api('/api/v1/opendata/datasets'), box = el('candidate-items'); box.replaceChildren();
  if (!data.items.length) box.append(node('p', 'No hay datasets preparados.', 'empty'));
  for (const d of data.items) {
    const card = node('article', null, 'card'); card.append(node('span', d.status, 'badge'), node('h3', 'Dataset · versión ' + d.version),
      node('p', 'Preparado por: ' + d.created_by), rowsTable(d.data));
    if (d.reviewed_by) card.append(node('p', 'Revisión: ' + d.reviewed_by + ' · ' + d.review_reason));
    if (has('opendata:approve') && d.created_by !== identity.subject) {
      const path = '/api/v1/opendata/datasets/' + encodeURIComponent(d.id);
      if (d.status === 'DRAFT') {
        const reason = node('textarea'); reason.placeholder = 'Motivo de la revisión'; reason.maxLength = 1000; reason.setAttribute('aria-label', 'Motivo de revisión de la versión ' + d.version);
        card.append(reason);
        ['APPROVED','REJECTED'].forEach(decision => card.append(button(decision === 'APPROVED' ? 'Aprobar' : 'Rechazar', async () => {
          await api(path + '/reviews', 'POST', {decision, reason: reason.value}); notice('Revisión registrada.'); await candidates();
        }, decision === 'REJECTED')));
      }
      if (d.status === 'APPROVED') card.append(button('Publicar dataset', async () => { await api(path + '/publish', 'POST'); notice('Dataset publicado en el catálogo local.'); await candidates(); await catalog(); }));
    }
    if (has('opendata:approve') && ['PUBLISHED','APPROVED'].includes(d.status)) {
      const reason = node('input'); reason.placeholder = 'Motivo de retirada'; reason.maxLength = 1000; reason.setAttribute('aria-label', 'Motivo de retirada de la versión ' + d.version);
      card.append(reason, button('Retirar', async () => { await api('/api/v1/opendata/datasets/' + encodeURIComponent(d.id) + '/withdraw', 'POST', {reason: reason.value}); notice('Dataset retirado; nuevas descargas bloqueadas.'); await candidates(); await catalog(); }, true));
    }
    box.append(card);
  }
}
async function boot() {
  const me = await api('/auth/me'); identity = me.identity;
  const auth = el('identity');
  if (identity.authenticated) auth.append(node('p', identity.subject + ' · ' + identity.roles.join(', ')), link('Cambiar sesión', 'workflow.html'));
  else auth.append(link('Iniciar sesión para gestionar revisiones y publicaciones', '/auth/login?next=/pages/workflow-operations.html'));
  el('lots').hidden = !has('workflow:batch');
  el('governance').hidden = !(has('opendata:prepare') || has('opendata:approve'));
  el('prepare').hidden = !has('opendata:prepare');
  await catalog();
  if (has('workflow:batch')) await lots();
  if (!el('governance').hidden) await candidates();
}
el('refresh-catalog').onclick = () => catalog().catch(e => notice(e.message));
el('refresh-lots').onclick = () => lots().catch(e => notice(e.message));
el('refresh-candidates').onclick = () => candidates().catch(e => notice(e.message));
el('lot-kind').onchange = () => { el('unit-field').hidden = el('lot-kind').value !== 'UNIT'; ['start-field','end-field'].forEach(id => el(id).hidden = el('lot-kind').value !== 'PERIOD'); };
el('lot-form').onsubmit = async event => { event.preventDefault(); const submit = event.submitter; submit.disabled = true; try { const data = await api('/api/v1/review-batches', 'POST', lotBody(), crypto.randomUUID()); notice('Lote en cola. El avance se conserva si se cierra esta página.'); await lots(); await showLot(data.batch_id); } catch(e) { notice(e.message); } finally { submit.disabled = false; } };
el('schedule-lot').onclick = async () => { if (!el('lot-form').reportValidity()) return; try { await api('/api/v1/workflow-schedules', 'POST', {...lotBody(), interval_days: Number(el('lot-days').value)}); notice('Programación creada.'); await schedules(); } catch(e) { notice(e.message); } };
el('prepare').onclick = async () => { el('prepare').disabled = true; try { await api('/api/v1/opendata/datasets', 'POST', {}, crypto.randomUUID()); notice('Dataset preparado. Necesita revisión de otra persona.'); await candidates(); } catch(e) { notice(e.message); } finally { el('prepare').disabled = false; } };
boot().catch(e => notice(e.message));

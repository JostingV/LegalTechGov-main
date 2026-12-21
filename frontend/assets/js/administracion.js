'use strict';
// Página de administración: asignaciones, bitácora, blockchain y Open Data.
// Todo el contenido dinámico se inserta con textContent (nunca como HTML).
let me = { authenticated: false };
const el = id => document.getElementById(id);
const node = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = String(text); if (cls) n.className = cls; return n; };
const short = h => h ? String(h).slice(0, 10) + '…' + String(h).slice(-6) : '—';
const fecha = iso => { try { return new Date(iso).toLocaleString('es-EC', { dateStyle: 'medium', timeStyle: 'short' }); } catch (e) { return iso || '—'; } };
const ESTADOS = { VERIFICADO: ['✔ Verificado', 'ok'], ANCLADO: ['✔ Anclado', 'ok'], ALTERADO: ['✘ Alterado', 'bad'],
  PENDIENTE: ['En cola', 'warn'], PENDIENTE_DE_ANCLAJE: ['Pendiente de anclaje', 'warn'], PENDIENTE_DE_LOTE: ['En cola', 'warn'],
  FABRIC_NO_DISPONIBLE: ['Fabric no responde', 'warn'] };
const estado = e => { const [t, c] = ESTADOS[e] || [e || '—', '']; return node('span', t, c); };
function notice(msg) { el('notice').textContent = msg || ''; }

async function api(path, method = 'GET', body) {
  const r = await fetch(path, { method, credentials: 'same-origin',
    headers: { 'Accept': 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.title || data.error || ('Error ' + r.status));
  return data;
}
function button(text, action, secondary) {
  const b = node('button', text, secondary ? 'secondary' : ''); b.type = 'button';
  b.addEventListener('click', async () => { b.disabled = true; try { await action(); } catch (e) { notice(e.message); } finally { b.disabled = false; } });
  return b;
}
function table(headers, rows) {
  const wrap = node('div', null, 'table-wrap'), t = node('table'), h = node('tr');
  headers.forEach(x => h.append(node('th', x))); t.append(h);
  rows.forEach(cells => { const tr = node('tr'); cells.forEach(c => { const td = node('td'); td.append(c instanceof Node ? c : node('span', c)); tr.append(td); }); t.append(tr); });
  wrap.append(t); return wrap;
}

// ── Estado de los pilares ─────────────────────────────────────────────
async function cargarEstado() {
  const s = await api('/api/v1/estado'), box = el('estado-items'); box.replaceChildren();
  const pilar = (titulo, valor, detalle, cls) => { const p = node('div', null, 'pillar'); p.append(node('p', titulo, 'eyebrow'), node('b', valor, cls), node('span', detalle)); box.append(p); };
  const zt = s.zero_trust, bc = s.blockchain;
  pilar('ZERO TRUST', `${zt.accesos.permitidos} permitidos · ${zt.accesos.denegados} denegados`, 'Keycloak verifica cada petición; 2 roles; cada acceso en la bitácora.');
  pilar('BLOCKCHAIN', bc.disponible ? 'Fabric en línea' : 'Fabric no responde',
    `${bc.registros} registros · ${bc.lotes_anclados} lotes anclados · ${bc.lotes_pendientes} pendientes`, bc.disponible ? 'ok' : 'bad');
  pilar('WORKFLOW', `${s.workflow.agentes} agentes`, 'Los agentes proponen; el juez confirma, corrige o rechaza.');
  pilar('OPEN DATA', 'Catálogo DCAT público', `Grupos de menos de ${s.open_data.grupo_minimo} causas no se publican.`);
}

// ── Asignaciones ──────────────────────────────────────────────────────
async function cargarAsignaciones() {
  const data = await api('/api/v1/asignaciones'), box = el('assign-items');
  const usuarios = [...new Set(['juez.demo', 'juez2.demo', ...data.items.map(a => a.usuario)])];
  el('known-users').replaceChildren(...usuarios.map(u => { const o = node('option'); o.value = u; return o; }));
  // Un bloque plegable por juez: la lista completa no satura la página.
  box.replaceChildren(node('p', `${data.items.length} asignaciones vigentes.`, 'empty'), ...usuarios.filter(u => data.items.some(a => a.usuario === u)).map(u => {
    const propias = data.items.filter(a => a.usuario === u), d = node('details', null, 'group');
    d.append(node('summary', `${u} · ${propias.length} causas`),
      table(['Causa', 'Proceso', 'Asignada por', 'Fecha', ''], propias.map(a => [a.numero, a.proceso, a.asignada_por, fecha(a.asignada_en),
        button('Retirar', async () => { await api('/api/v1/asignaciones', 'DELETE', { usuario: a.usuario, numero: a.numero });
          notice(`Causa ${a.numero} retirada a ${a.usuario}.`); await cargarAsignaciones(); }, true)])));
    return d;
  }));
}
async function asignar(ev) {
  ev.preventDefault();
  const usuario = el('assign-user').value.trim(), numero = el('assign-number').value.trim();
  try {
    const r = await api('/api/v1/asignaciones', 'POST', { usuario, numero });
    notice(r.cambio ? `Causa ${numero} asignada a ${usuario}.` : `${usuario} ya tenía asignada la causa ${numero}.`);
    el('assign-number').value = ''; await cargarAsignaciones();
  } catch (e) { notice(e.message); }
}

// ── Bitácora ──────────────────────────────────────────────────────────
async function cargarBitacora() {
  const q = new URLSearchParams({ limite: '30', usuario: el('log-user').value.trim(), decision: el('log-decision').value });
  const data = await api('/api/v1/bitacora?' + q);
  el('log-items').replaceChildren(node('p', `${data.resumen.permitidos} accesos permitidos y ${data.resumen.denegados} denegados en total. Se muestran los últimos 30.`, 'empty'),
    table(['#', 'Fecha', 'Usuario', 'Rol', 'Petición', 'Decisión', 'Motivo', 'Hash'], data.items.map(e => [
      e.id, fecha(e.fecha), e.usuario, e.rol || '—', `${e.metodo} ${e.ruta}`,
      node('span', e.decision, e.decision === 'PERMITIDO' ? 'ok' : 'bad'), e.motivo || '—', node('span', short(e.hash), 'mono')])));
}
async function verificarBitacora() {
  const v = await api('/api/v1/bitacora/verificar'), box = el('log-verify'); box.replaceChildren();
  const ancla = v.punto_anclado;
  box.append(node('p', v.valida ? `✔ Cadena íntegra: ${v.entradas} entradas encadenadas.` : `✘ La cadena no es válida (${v.entradas_alteradas.length} entradas alteradas).`, v.valida ? 'ok' : 'bad'),
    node('p', ancla ? `Último punto anclado: entrada ${ancla.hasta_id} · ${ancla.coincide_con_la_bitacora ? 'coincide con la bitácora' : 'NO coincide con la bitácora'} · blockchain: ${(ancla.blockchain || {}).estado || '—'}`
      : 'Aún no hay un punto de la bitácora anclado (se ancla cada 5 minutos).'));
}

// ── Blockchain ────────────────────────────────────────────────────────
async function cargarLotes() {
  const data = await api('/api/v1/blockchain/lotes'), r = data.resumen, f = data.fabric;
  el('batch-summary').replaceChildren(node('p', `${f.disponible ? 'Fabric en línea' : 'Fabric no responde'} · canal ${f.canal || 'legaltech'} · ${f.peers || 2} peers · consenso ${f.consenso || 'Raft'} · ${r.registros} registros (${r.sin_lote} en cola) · ${r.lotes_anclados} lotes anclados.`, f.disponible ? '' : 'bad'));
  el('batch-items').replaceChildren(table(['Cerrado', 'Registros', 'Raíz Merkle', 'Estado', 'Bloque', ''], data.items.map(l => {
    const out = node('span');
    return [fecha(l.cerrado_en), l.registros, node('span', short(l.raiz), 'mono'), estado(l.estado), l.bloque ?? '—',
      (() => { const c = node('div', null, 'row-actions'); c.append(button('Verificar', async () => {
        const v = await api('/api/v1/blockchain/lotes/' + l.lote_id + '/verificar', 'POST');
        out.replaceChildren(estado(v.estado), node('span', v.raiz_en_fabric ? ` · raíz en Fabric ${short(v.raiz_en_fabric)}` : ''));
      }, true), out); return c; })()];
  })));
}

// ── Open Data ─────────────────────────────────────────────────────────
function filasTabla(filas) {
  return table(['Proceso', 'Regla', 'Artículo', 'Resultado', 'Causas'], filas.map(f => [f.proceso, f.regla, f.articulo, f.resultado, f.causas]));
}
async function vistaPrevia() {
  const d = await api('/api/v1/opendata/vista-previa'), box = el('preview-box');
  box.replaceChildren(node('p', `${d.causas_revisadas} causas revisadas · ${d.filas.length} grupos publicables · ${d.grupos_omitidos} grupos omitidos por tener menos de ${d.manifiesto.grupo_minimo} causas.`),
    d.filas.length ? filasTabla(d.filas) : node('p', 'Aún no hay grupos suficientemente grandes para publicar.', 'empty'));
}
async function publicar() {
  const d = await api('/api/v1/opendata/publicar', 'POST');
  notice(`Versión ${d.version} publicada. Su huella se anclará en Fabric en unos segundos.`);
  await cargarCatalogo();
}
async function cargarCatalogo() {
  const c = await api('/api/public/opendata/catalogo'), box = el('catalog-items'); box.replaceChildren();
  if (!c['dcat:dataset'].length) { box.append(node('p', 'Aún no hay datasets publicados.', 'empty')); return; }
  for (const d of c['dcat:dataset']) {
    const card = node('article', null, 'card'), res = node('div'), acciones = node('div', null, 'actions');
    card.append(node('span', 'VERSIÓN ' + d['dcat:version'], 'badge'), node('h3', d['dct:title']), node('p', fecha(d['dct:issued'])),
      node('p', 'SHA-256 ' + short(d.hash_contenido), 'mono'));
    d['dcat:distribution'].forEach(x => { const a = node('a', x['dcat:mediaType'] === 'text/csv' ? 'CSV' : 'JSON'); a.href = x['dcat:downloadURL']; acciones.append(a); });
    acciones.append(button('Verificar contra la blockchain', async () => {
      const v = await api(d.verificacion);
      res.replaceChildren(estado(v.estado), node('p', 'Huella recalculada: ' + short(v.hash_contenido), 'mono'));
    }, true));
    card.append(acciones, res); box.append(card);
  }
}

// ── Arranque ──────────────────────────────────────────────────────────
async function iniciar() {
  try { me = (await api('/auth/me')).identity || me; } catch (e) { /* anónimo */ }
  const auth = el('identity');
  if (!me.authenticated) {
    const a = node('a', 'Iniciar sesión como administrador'); a.href = '/auth/login?next=/pages/administracion.html'; auth.append(a);
  } else auth.append(node('p', `${me.subject} · ${me.role === 'administrador' ? 'Administrador' : 'Juez'}`));
  const admin = me.role === 'administrador';
  ['admin-nav', 'estado', 'asignaciones', 'bitacora', 'blockchain', 'publish-box'].forEach(id => { el(id).hidden = !admin; });
  if (me.authenticated && !admin) notice('Esta sección es del administrador. Como juez puede consultar el catálogo de datos abiertos.');
  el('refresh-catalog').addEventListener('click', () => cargarCatalogo().catch(e => notice(e.message)));
  await cargarCatalogo().catch(e => notice(e.message));
  if (!admin) return;
  el('assign-form').addEventListener('submit', asignar);
  el('refresh-estado').addEventListener('click', () => cargarEstado().catch(e => notice(e.message)));
  el('refresh-log').addEventListener('click', () => cargarBitacora().catch(e => notice(e.message)));
  el('log-decision').addEventListener('change', () => cargarBitacora().catch(e => notice(e.message)));
  el('log-user').addEventListener('change', () => cargarBitacora().catch(e => notice(e.message)));
  el('verify-log').addEventListener('click', () => verificarBitacora().catch(e => notice(e.message)));
  el('refresh-batches').addEventListener('click', () => cargarLotes().catch(e => notice(e.message)));
  el('anchor-now').addEventListener('click', async () => { try { await api('/api/v1/blockchain/anclar', 'POST'); notice('Lote cerrado y enviado a Fabric.'); await cargarLotes(); } catch (e) { notice(e.message); } });
  el('preview').addEventListener('click', () => vistaPrevia().catch(e => notice(e.message)));
  el('publish').addEventListener('click', () => publicar().catch(e => notice(e.message)));
  await Promise.all([cargarEstado(), cargarAsignaciones(), cargarBitacora(), cargarLotes()].map(p => p.catch(e => notice(e.message))));
}
document.addEventListener('DOMContentLoaded', iniciar);

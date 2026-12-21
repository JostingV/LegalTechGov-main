"""Orquestación del Harness XAI: estado de la causa, opciones, ejecución y evaluación en lote.

Modo 1 «validacion»: se corta la causa en una etapa (o tras una actuación) y se ocultan las
actuaciones posteriores. El juez elige una opción de la etapa siguiente o del catálogo
transversal; el harness la evalúa, redacta la providencia y la compara con la real.

Modo 2 «continuacion»: la causa se toma completa; se desbloquea la etapa siguiente a la más
avanzada. Si existe un documento posterior que corresponda a la opción, se compara con él;
si no, la efectividad se mide frente a providencias reales del mismo tipo en otras causas.

Ruta especulativa (continuación): las actuaciones que el juez va eligiendo se agregan como
antecedentes hipotéticos, cada una redactada por el harness, hasta llegar a un evento FIN.
Supuesto declarado: entre actuaciones especuladas transcurren 15 días hábiles sin impugnación.
En el FIN se dicta el auto de conclusión y archivo; su confianza es la media geométrica del
sustento de cada paso y su efectividad combina la similitud de la ruta con las trayectorias
reales del corpus y la de cada providencia con providencias reales del mismo tipo.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from . import HARNESS_ID, HARNESS_VERSION, planner
from .catalog import catalog_hash, family_by_id, family_of
from .compare import compare, cosine, tokens
from .dates import find_dates, fold
from .documents import analyze_case, public
from .drafting import AVISO, conclusion_type, draft
from .flow import ProcessModel, Step, norm_label
from .ranking import Corpus, CaseState, _cid, months_between, rank, why

ACCEPTANCE = 0.70
MODES = ("validacion", "continuacion")
HYP_GAP_DAYS = 15           # días hábiles supuestos entre actuaciones especuladas (términos de ley sin impugnación)
MAX_ROUTE = 30
CORPUS_TOP = 3              # providencias reales más parecidas con que se compara (otra causa)
CORPUS_LCS_TOKENS = 600


@dataclass
class Deps:
    """Dependencias que inyecta la aplicación (sin estado global en el módulo)."""
    cases_dir: Path
    kb: dict
    workflow_for: Callable[[str], dict | None]            # código de flujo → grafo BPMN normalizado
    load_case: Callable[[str], dict]                      # archivo → expediente con «pasos»
    list_cases: Callable[[], list[str]]
    business_days: Callable[[datetime, datetime], int]
    match_activity: Callable
    legal_index: Any = None
    legal_basis: Callable[[str, Any], dict | None] | None = None
    cache_dir: Path | None = None
    log: Callable[..., None] | None = None
    today: Callable[[], date] = date.today
    load_case_light: Callable[[str], dict] | None = None   # sin enriquecimientos, para el corpus


class HarnessError(ValueError):
    pass


_CORPUS: dict[str, tuple[str, Corpus]] = {}
_CORPUS_TEXTS: dict[str, tuple[str, dict[str, list[tuple[str, str]]]]] = {}
_EFF_CACHE: dict[str, dict | None] = {}
_ROUTE_CACHE: dict[str, tuple] = {}
_ROUTE_MAX = 256
_PLAN_CACHE: dict[str, dict] = {}   # rutas al FIN ya calculadas (por causa, fecha, corpus y antecedentes)
_PLAN_MAX = 64
_DOCS: dict[tuple, dict] = {}
_DOCS_MAX = 8


def _case_number(data: dict, file: str) -> str:
    return re.sub(r"\W", "", str(data.get("juicio") or Path(file).stem))


def _flow_code(pasos: list[dict]) -> str:
    for p in pasos:
        g = str(p.get("IdGrafoFlujoEstructura") or "")
        if "-" in g and g.split("-", 1)[0].isdigit():
            return g.split("-", 1)[0]
    return ""


def model_for(deps: Deps, data: dict) -> ProcessModel:
    code = _flow_code(data.get("pasos") or [])
    wf = deps.workflow_for(code) if code else None
    if not wf or "error" in wf:
        raise HarnessError(f"No hay flujo BPMN para el procedimiento {code or 'desconocido'} de esta causa.")
    return ProcessModel(wf)


def corpus_for(deps: Deps, model: ProcessModel, code: str) -> Corpus:
    files = sorted(deps.list_cases())
    stamp = _corpus_stamp(deps, files)
    cached = _CORPUS.get(code)
    if cached and cached[0] == stamp:
        return cached[1]
    cases = []
    for f in files:
        try:
            d = (deps.load_case_light or deps.load_case)(f)
        except Exception:
            continue
        if not isinstance(d, dict) or "error" in d or _flow_code(d.get("pasos") or []) != code:
            continue
        cases.append((f, model.trace(d.get("pasos") or [])))
    corpus = Corpus.build(cases, model)
    _CORPUS[code] = (stamp, corpus)
    return corpus


STAMP_TTL = 30.0            # segundos: cada cuánto se vuelve a comprobar en disco si cambió el corpus
_STAMPS: dict[tuple, tuple[float, str]] = {}


def _corpus_stamp(deps: Deps, files: list[str]) -> str:
    """Huella del corpus (nombre y fecha de modificación de cada causa).

    Consultar la fecha de 70 archivos en un volumen de Windows cuesta segundos, así que la
    huella se recalcula como máximo cada ``STAMP_TTL`` segundos; si cambia la lista de causas,
    se recalcula de inmediato."""
    key = (str(deps.cases_dir), tuple(files))
    cached = _STAMPS.get(key)
    now = time.monotonic()
    if cached and now - cached[0] < STAMP_TTL:
        return cached[1]
    stamp = hashlib.sha256("|".join(f"{f}:{(deps.cases_dir / f).stat().st_mtime_ns}" for f in files
                                    if (deps.cases_dir / f).exists()).encode()).hexdigest()
    _STAMPS.clear()
    _STAMPS[key] = (now, stamp)
    return stamp


_FOLDERS: dict[str, tuple[float, tuple]] = {}


def _folder_signature(folder: Path) -> tuple:
    """Nombre, tamaño y fecha de los archivos de la causa, con la misma ventana que el corpus."""
    cached = _FOLDERS.get(str(folder))
    now = time.monotonic()
    if cached and now - cached[0] < STAMP_TTL:
        return cached[1]
    files = sorted(folder.iterdir()) if folder.is_dir() else []
    sig = tuple((f.name, st.st_size, st.st_mtime_ns) for f in files for st in [f.stat()] if f.is_file())
    if len(_FOLDERS) > 64:
        _FOLDERS.clear()
    _FOLDERS[str(folder)] = (now, sig)
    return sig


def corpus_texts(deps: Deps, model: ProcessModel, code: str) -> dict[str, list[tuple[str, str]]]:
    """Providencias reales con texto (ProvidenciaTexto del SATJE) por familia, en causas del mismo flujo."""
    files = sorted(deps.list_cases())
    stamp = _corpus_stamp(deps, files)
    cached = _CORPUS_TEXTS.get(code)
    if cached and cached[0] == stamp:
        return cached[1]
    out: dict[str, list[tuple[str, str]]] = {}
    for f in files:
        try:
            d = (deps.load_case_light or deps.load_case)(f)
        except Exception:
            continue
        if not isinstance(d, dict) or "error" in d or _flow_code(d.get("pasos") or []) != code:
            continue
        number = _case_number(d, f)
        for s in model.trace(d.get("pasos") or []):
            text = s.raw.get("ProvidenciaTexto")
            if isinstance(text, str) and len(text.strip()) > 200:
                out.setdefault(s.family["id"], []).append((number, text))
    _CORPUS_TEXTS[code] = (stamp, out)
    return out


def corpus_effectiveness(deps: Deps, model: ProcessModel, code: str, family: str, generated: str, ctx: dict,
                         number: str) -> dict | None:
    """Efectividad frente a las providencias reales del mismo tipo en otras causas (las más parecidas)."""
    key = _digest([code, family, number, generated])
    if key in _EFF_CACHE:
        return _EFF_CACHE[key]
    refs = [t for c, t in corpus_texts(deps, model, code).get(family, []) if c != number]
    result = None
    if refs:
        tg = tokens(generated)
        top = sorted(refs, key=lambda t: -cosine(tg, tokens(t)))[:CORPUS_TOP]
        scores = [compare(generated, t, family=family, real_family=family, real_date=None, draft_date=None, ctx=ctx,
                          index=deps.legal_index, cross_case=True, lcs_tokens=CORPUS_LCS_TOKENS)["efectividad"]
                  for t in top]
        result = {"efectividad": round(sum(scores) / len(scores), 4), "referencias": len(refs), "comparadas": len(top),
                  "base": f"providencias reales del mismo tipo en otras causas del flujo {code} (las {len(top)} más parecidas)"}
    if len(_EFF_CACHE) > 512:
        _EFF_CACHE.clear()
    _EFF_CACHE[key] = result
    return result


def _documents(deps: Deps, number: str, pasos: list[dict], ocr: bool) -> dict:
    """Análisis documental en memoria mientras no cambien los archivos de la causa ni la caché OCR."""
    key = (number, ocr, _folder_signature(deps.cases_dir / number),
           _digest([(p.get("seq"), p.get("NombreProvidencia"), str(p.get("FechaProvidencia"))) for p in pasos]))
    if key in _DOCS:
        return _DOCS[key]
    result = _analyze(deps, number, pasos, ocr)
    if not ocr or not result["resumen"]["paginas_pendientes_ocr"]:
        if len(_DOCS) >= _DOCS_MAX:
            _DOCS.pop(next(iter(_DOCS)))
        _DOCS[key] = result
    return result


def _analyze(deps: Deps, number: str, pasos: list[dict], ocr: bool) -> dict:
    return analyze_case(deps.cases_dir / number, case_number=number, pasos=pasos, acts=deps.kb.get("actos", []),
                        index=deps.legal_index, cache_dir=deps.cache_dir, ocr=ocr, match_activity=deps.match_activity)


def _texts_by_seq(docs: dict, pasos: list[dict] | None = None) -> dict[int, tuple[str, str]]:
    """Mejor texto disponible por actuación: PDF propio, texto de la providencia en el JSON de la causa
    (ProvidenciaTexto) y, en último caso, el expediente electrónico."""
    out: dict[int, tuple[str, str]] = {}
    for d in docs["documentos"]:
        link = d.get("actuacion_vinculada")
        if link and link.get("relacion") == "documento_de" and len(d["_texto"].strip()) > 40:
            if link["seq"] not in out or d["tipo_documental"] not in ("boleta_citacion",):
                out[link["seq"]] = (d["_texto"], d["archivo"])
    for p in pasos or []:
        text = p.get("ProvidenciaTexto")
        if p.get("seq") is not None and p["seq"] not in out and isinstance(text, str) and len(text.strip()) > 40:
            out[p["seq"]] = (text, "texto de la providencia (SATJE)")
    for e in docs["expediente_electronico"]:
        if e.get("seq") and e["seq"] not in out and len(e["texto"]) > 40:
            out[e["seq"]] = (e["texto"], "expediente electrónico (SATJE)")
    return out


def _state(steps: list[Step], docs: dict, texts: dict, reference: date, deps: Deps) -> CaseState:
    seqs = {s.seq for s in steps}
    before = [d for d in docs["documentos"]
              if ((d.get("actuacion_vinculada") or {}).get("seq") in seqs)
              or (not d.get("actuacion_vinculada") and ((d.get("fecha_pronunciamiento") or d.get("fecha_nombre_archivo") or {}).get("fecha") or "9999") <= reference.isoformat()
                  and d["tipo_documental"] not in ("expediente_electronico",))
              or d.get("demanda")                         # la petición inicial antecede a todo corte
              # el acta del citador es anterior a la razón que la recibe: cuenta por su propia fecha
              or (d["tipo_documental"] == "boleta_citacion"
                  and ((d.get("fecha_pronunciamiento") or {}).get("fecha") or "9999") <= reference.isoformat())
              or ((d.get("contestacion") or {}).get("fecha_recepcion") or "9999") <= reference.isoformat()]
    return CaseState(steps=steps, docs=before, texts={k: v[0] for k, v in texts.items() if k in seqs},
                     reference=reference, business_days=deps.business_days, materia=docs["partes"].get("materia", ""))


def _evidence_texts(state: CaseState, texts: dict) -> list[tuple[str, str]]:
    out = [(texts[s.seq][1], texts[s.seq][0]) for s in state.steps[-12:] if s.seq in texts]
    return list(reversed(out))


def _scenario(deps: Deps, file: str, modo: str, corte: str | None, fecha: str | None, ocr: bool) -> dict:
    if modo not in MODES:
        raise HarnessError("modo debe ser «validacion» o «continuacion».")
    data = deps.load_case(file)
    if not isinstance(data, dict) or "error" in data:
        raise HarnessError(f"Causa inválida o desconocida: {file}")
    pasos = data.get("pasos") or []
    number = _case_number(data, file)
    model = model_for(deps, data)
    code = _flow_code(pasos)
    steps = model.trace(pasos)
    reached = model.reached(steps)
    if modo == "validacion":
        if not corte:
            raise HarnessError("El modo validación necesita un corte: una etapa («1.4») o una actuación («seq:21»).")
        if str(corte).startswith("seq:"):
            try:
                cut = int(str(corte)[4:])
            except ValueError:
                raise HarnessError("Corte por actuación inválido: use «seq:<número>».")
            if not 0 < cut < len(steps):
                raise HarnessError(f"El corte debe dejar actuaciones posteriores (1–{len(steps) - 1}).")
            cut_stage = model.reached(steps[:cut])
        else:
            cut_stage = model.find_stage(corte)
            if cut_stage is None:
                raise HarnessError(f"La etapa {corte} no existe en el flujo {model.codigo}.")
            if reached is None or cut_stage > reached:
                raise HarnessError(f"La causa no llegó a la etapa {corte}; la más avanzada es {model.stage_num(reached) or 'ninguna'}.")
            cut = model.cut_at_stage(steps, cut_stage)
        if cut >= len(steps):
            raise HarnessError("No hay actuaciones decisivas posteriores al corte: use el modo continuación.")
        hidden = steps[cut:]
        real_next = model.next_decisive(steps, cut)
        reference = date.fromisoformat(fecha) if fecha else date.fromisoformat((real_next or hidden[0]).fecha)
        unlocked = (cut_stage + 1) if cut_stage is not None and cut_stage + 1 < len(model.stages) else None
    else:
        cut, cut_stage, hidden, real_next = len(steps), reached, [], None
        reference = date.fromisoformat(fecha) if fecha else deps.today()
        unlocked = _unlocked(model, reached)
    docs = _documents(deps, number, pasos, ocr)
    texts = _texts_by_seq(docs, pasos)
    state = _state(steps[:cut], docs, texts, reference, deps)
    return {"data": data, "pasos": pasos, "number": number, "model": model, "code": code, "steps": steps,
            "reached": reached, "cut": cut, "cut_stage": cut_stage, "hidden": hidden, "real_next": real_next,
            "reference": reference, "unlocked": unlocked, "docs": docs, "texts": texts, "state": state,
            "start_stage": cut_stage, "ruta": []}


def _unlocked(model: ProcessModel, reached: int | None) -> int | None:
    return (reached + 1) if reached is not None and reached + 1 < len(model.stages) else None


def _parse_route(ruta) -> list[str]:
    if not ruta:
        return []
    items = [r.strip() for r in (ruta.split(",") if isinstance(ruta, str) else ruta) if r and r.strip()]
    if len(items) > MAX_ROUTE:
        raise HarnessError(f"La ruta admite como máximo {MAX_ROUTE} actuaciones.")
    return items


def _apply_route(deps: Deps, sc: dict, corpus: Corpus, file: str, ruta: list[str]) -> None:
    """Agrega como antecedentes hipotéticos las actuaciones elegidas por el juez, cada una redactada."""
    if not ruta:
        return
    if sc["hidden"]:
        raise HarnessError("La ruta especulativa solo aplica en el modo continuación.")
    model: ProcessModel = sc["model"]
    base = [sc["number"], sc["reference"].isoformat(), catalog_hash(),
            [(s.seq, s.nombre, s.fecha) for s in sc["state"].steps], sorted(d.get("sha256") or "" for d in sc["docs"]["documentos"])]
    steps, texts = list(sc["state"].steps), dict(sc["texts"])
    # Prefijo ya especulado (la interfaz agrega una actuación por vez): se reanuda desde él.
    start = 0
    for k in range(len(ruta), 0, -1):
        hit = _ROUTE_CACHE.get(_digest(base + [ruta[:k]]))
        if hit:
            steps, texts, reference, records = list(hit[0]), dict(hit[1]), hit[2], [dict(r) for r in hit[3]]
            reached = model.reached(steps)
            sc["ruta"] = records
            sc.update(reference=reference, texts=texts, cut_stage=reached, unlocked=_unlocked(model, reached),
                      state=_state(steps, sc["docs"], texts, reference, deps))
            start = k
            break
    for i, node_id in enumerate(ruta[start:], start + 1):
        ranked = _ranked(model, sc, corpus, file)
        opt = next((o for o in ranked if o["nodeId"] == node_id), None)
        if opt is None:
            raise HarnessError(f"El paso {i} de la ruta ya no está disponible en ese punto del proceso.")
        if opt["grupo"] == "fin":
            raise HarnessError("La ruta ya llegó al evento FIN: no admite más actuaciones.")
        if opt["procede"] is False:
            failed = "; ".join(c["descripcion"] for c in opt["precondiciones"] if c["cumple"] is False) or ", ".join(opt["bloqueos"])
            raise HarnessError(f"El paso {i} de la ruta («{opt['actividad']}») está bloqueado: {failed}.")
        ctx = _context(sc, opt)
        prov = draft(opt, ctx)
        seq = (steps[-1].seq if steps else 0) + 1
        when = sc["reference"]
        step = model.trace([{"seq": seq, "FechaProvidencia": when.isoformat(), "NombreProvidencia": opt["actividad"],
                             "TipoProvidencia": opt["tipo_providencia"], "nodeId": node_id, "_hipotetica": True}])[0]
        steps.append(step)
        texts[seq] = (prov["texto"], "providencia especulada por el harness")
        sc["ruta"].append({"paso": i, "seq": seq, "nodeId": node_id, "actividad": opt["actividad"], "grupo": opt["grupo"],
                           "familia": opt["familia"], "fecha": when.isoformat(), "puntaje": opt["puntaje"],
                           "procede": opt["procede"], "texto": prov["texto"], "_texto": prov["texto"], "_ctx": ctx})
        reference = _add_business_days(deps, when, HYP_GAP_DAYS)
        reached = model.reached(steps)
        sc.update(reference=reference, texts=texts, cut_stage=reached, unlocked=_unlocked(model, reached),
                  state=_state(steps, sc["docs"], texts, reference, deps))
        if len(_ROUTE_CACHE) >= _ROUTE_MAX:
            _ROUTE_CACHE.pop(next(iter(_ROUTE_CACHE)))
        _ROUTE_CACHE[_digest(base + [ruta[:i]])] = (list(steps), dict(texts), reference, [dict(r) for r in sc["ruta"]])


def _public_route(sc: dict) -> list[dict]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in sc["ruta"]]


def _context(sc: dict, option: dict) -> dict:
    st: CaseState = sc["state"]
    docs = sc["docs"]
    final = st.final_resolution()
    eje = st.last("ejecutoria", "ejecutoria_superior")
    useful = [s for s in st.steps if s.tipo.upper().startswith(("AUTO", "RESOLUCION", "SENTENCIA"))]
    last_useful = max(useful, key=lambda s: (s.fecha, s.seq)) if useful else None
    inact = None
    for s in reversed(st.steps):
        text = st.texts.get(s.seq, "")
        if re.search(r"han\s+transcurrido\s+(?:mas|m[aá]s)\s+de\s+(?:6|seis)\s+meses", fold(text)):
            inact = s
            break
    quotes = {}
    for art in option.get("articulos") or []:
        basis = sc["deps"].legal_basis(art, sc["deps"].legal_index) if sc["deps"].legal_basis else None
        if basis and (basis.get("texto") or basis.get("cita")):
            quotes[art] = basis
    for extra in ("Art. 245", "Art. 246", "Art. 371", "Art. 233", "Art. 234", "Art. 89"):
        if extra not in quotes and sc["deps"].legal_basis:
            basis = sc["deps"].legal_basis(extra, sc["deps"].legal_index)
            if basis and basis.get("texto"):
                quotes[extra] = basis
    partes = docs.get("partes", {})
    actas = [d for d in st.docs if d.get("acta_resumen")]
    acta = max(actas, key=lambda d: (d.get("acta_resumen") or {}).get("fecha") or "")["acta_resumen"] if actas else None
    # La sentencia resume la petición inicial: la demanda más antigua que no sea aclaración o complemento.
    claims = sorted((d["demanda"] for d in st.docs if d.get("demanda")),
                    key=lambda c: (c.get("complemento", False), c.get("fecha_recepcion") or "9999"))
    dem = claims[0] if claims else None
    answers = sorted((d["contestacion"] for d in st.docs if d.get("contestacion")),
                     key=lambda c: c.get("fecha_recepcion") or "9999")
    citation = _citation_context(sc, partes, answers[0] if answers else None)
    hearing = _hearing_call(st)
    failed = [d["citacion_fallida"] for d in st.docs if (d.get("citacion_fallida") or {}).get("fecha")]
    return {"acta": acta, "demanda": dem, "contestacion": answers[0] if answers else None, "citacion": citation, "audiencia_convocada": hearing, "citacion_fallida": max(failed, key=lambda c: c["fecha"]) if failed else None, "procedimiento": partes.get("procedimiento") or sc["model"].nombre, "juicio": sc["number"], "judicatura": docs.get("judicatura"), "ciudad": docs.get("ciudad"),
            "fecha": sc["reference"], "actor": partes.get("actor"), "demandado": partes.get("demandado"),
            "materia": partes.get("materia"), "asunto": partes.get("asunto"),
            "final": {"seq": final.seq, "fecha": final.fecha, "nombre": final.nombre, "familia": final.family["id"]} if final else None,
            "texto_resolucion": st.texts.get(final.seq, "") if final else "",
            "ejecutoria": {"fecha": eje.fecha, "seq": eje.seq} if eje else None,
            "ultima_util": {"fecha": last_useful.fecha, "seq": last_useful.seq} if last_useful else None,
            "razon_inactividad": {"fecha": inact.fecha, "seq": inact.seq} if inact else None,
            "meses_inactividad": months_between(date.fromisoformat(last_useful.fecha), sc["reference"]) if last_useful else None,
            "citas": quotes}


ANSWER_TERMS = ((r"ninez|adolescencia", 10, "Art. 333"), (r"sumario", 15, "Art. 333"), (r"ordinario", 30, "Art. 291"))


def _add_business_days(deps: Deps, start: date, n: int) -> date:
    a = datetime.combine(start, datetime.min.time())
    cur = start
    for _ in range(n * 3 + 30):
        cur += timedelta(days=1)
        if deps.business_days(a, datetime.combine(cur, datetime.min.time())) >= n:
            return cur
    return cur


def _hearing_call(st: CaseState) -> dict | None:
    """Fecha y hora de la audiencia única señaladas en la última convocatoria anterior al corte."""
    calls = [s for s in st.steps if s.family["id"] == "convocatoria" or re.search(r"convoca", fold(s.nombre))]
    for step in reversed(calls):
        # En una convocatoria la única fecha futura respecto de su propia emisión es la de la audiencia.
        for d in find_dates(st.texts.get(step.seq, "")):
            if d["fecha"] > step.fecha[:10] and d.get("rol") != "referencia_normativa":
                return {"fecha": d["fecha"], "hora": d.get("hora"), "seq": step.seq}
    return None


def _citation_context(sc: dict, partes: dict, answer: dict | None) -> dict | None:
    """Última citación realizada antes del corte y término para contestar según el procedimiento."""
    acts = [d["citacion"] for d in sc["state"].docs if d.get("citacion") and d["citacion"].get("fecha")]
    if not acts:
        return None
    cit = max(acts, key=lambda c: c["fecha"])
    out = dict(cit)
    kind = fold(f"{partes.get('procedimiento') or ''} {partes.get('materia') or ''} {sc['model'].nombre or ''}")
    term = next(((days, art) for rx, days, art in ANSWER_TERMS if re.search(rx, kind)), None)
    if term:
        due = _add_business_days(sc["deps"], date.fromisoformat(cit["fecha"]), term[0])
        out.update(termino_contestacion=term[0], articulo_termino=term[1], vence=due.isoformat(),
                   vencido=sc["reference"] > due)
        filed = (answer or {}).get("fecha_recepcion")
        out["contestacion_en_termino"] = (filed <= due.isoformat()) if filed else None
    return out


def _real_reference(sc: dict, option: dict) -> dict | None:
    """Documento real con el que se compara: la misma opción después del corte o, si no, la decisión real."""
    fam = option["familia"]
    candidates = [s for s in sc["hidden"] if s.node_id == option["nodeId"]
                  or norm_label(s.label) == norm_label(option["actividad"]) or s.family["id"] == fam]
    same = candidates[0] if candidates else None
    target, relation = (same, "misma_opcion") if same else (sc["real_next"], "decision_real_distinta")
    if sc["hidden"] == [] or target is None:
        # Modo continuación: un documento de la causa posterior al último paso que corresponda a la opción.
        last_date = sc["steps"][-1].fecha if sc["steps"] else ""
        for d in sc["docs"]["documentos"]:
            when = (d.get("fecha_pronunciamiento") or d.get("fecha_nombre_archivo") or {}).get("fecha") or ""
            if when > last_date and family_of(d["archivo"])["id"] == fam and len(d["_texto"].strip()) > 40:
                return {"relacion": "documento_posterior", "fuente": d["archivo"], "texto": d["_texto"], "fecha": when,
                        "familia": fam, "seq": None, "nombre": d["archivo"]}
        return None
    text, source = sc["texts"].get(target.seq, (None, None))
    if not text:
        return {"relacion": relation, "fuente": None, "texto": None, "fecha": target.fecha, "familia": target.family["id"],
                "seq": target.seq, "nombre": target.nombre, "actividad_bpmn": target.node_label}
    return {"relacion": relation, "fuente": source, "texto": text, "fecha": target.fecha, "familia": target.family["id"],
            "seq": target.seq, "nombre": target.nombre, "actividad_bpmn": target.node_label}


def _confidence(option: dict, ranked: list[dict]) -> dict:
    """Confianza sin documento real: sustento de la opción y margen frente a la siguiente."""
    best = ranked[0]
    others = [o for o in ranked if o["nodeId"] != option["nodeId"]]
    margin = option["puntaje"] - (others[0]["puntaje"] if others else 0)
    return {"confianza": option["puntaje"], "componentes": option["componentes"], "pesos": option["pesos"],
            "margen_sobre_siguiente": round(margin, 4), "es_la_mejor": option["nodeId"] == best["nodeId"],
            "base": "antecedentes, precondiciones legales, flujo BPMN y corpus (sin documento real para comparar)"}


def _verdict(option: dict, ranked: list[dict]) -> str:
    best = ranked[0]
    if option["nodeId"] == best["nodeId"] or option["puntaje"] >= best["puntaje"] - 0.02:
        return "optima"
    if option["procede"] and option["puntaje"] >= 0.5:
        return "admisible"
    return "no_recomendada"


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# ── API del servicio ──────────────────────────────────────────────────────────────

def status(deps: Deps) -> dict:
    return {"componente": "Harness XAI", "id": HARNESS_ID, "version": HARNESS_VERSION, "modos": list(MODES),
            "modelos_de_lenguaje": "ninguno: reglas, plantillas y estadística descriptiva reproducibles",
            "catalogo_hash": catalog_hash(), "umbral_aceptacion": ACCEPTANCE,
            "ocr": "Tesseract local (spa) con caché por hash", "aviso": AVISO}


def case_overview(deps: Deps, file: str, *, ocr: bool = False) -> dict:
    data = deps.load_case(file)
    if not isinstance(data, dict) or "error" in data:
        raise HarnessError(f"Causa inválida o desconocida: {file}")
    model = model_for(deps, data)
    steps = model.trace(data.get("pasos") or [])
    reached = model.reached(steps)
    cuts = []
    for idx in range(reached + 1 if reached is not None else 0):
        cut = model.cut_at_stage(steps, idx)
        nxt = model.next_decisive(steps, cut)
        if nxt:
            cuts.append({"corte": model.stage_num(idx), "etapa": model.stage_name(idx), "antecedentes": cut,
                         "siguiente_real": {"seq": nxt.seq, "nombre": nxt.nombre, "actividad_bpmn": nxt.node_label,
                                            "etapa": model.stage_name(nxt.stage_idx)}})
    unlocked = (reached + 1) if reached is not None and reached + 1 < len(model.stages) else None
    return {"causa": _case_number(data, file), "flujo": model.codigo, "procedimiento": model.nombre,
            "etapas": [{"numero": model.stage_num(i), "nombre": model.stage_name(i)} for i in range(len(model.stages))],
            "etapa_alcanzada": model.stage_name(reached), "trayectoria": [s.public(model) for s in steps],
            "modo_validacion": {"cortes_disponibles": cuts},
            "modo_continuacion": {"etapa_desbloqueada": model.stage_name(unlocked),
                                  "nota": None if unlocked is not None else "La causa está en la última etapa: se ofrecen las actividades pendientes de esa etapa y el catálogo transversal."}}


def case_documents(deps: Deps, file: str, *, ocr: bool = True) -> dict:
    data = deps.load_case(file)
    if not isinstance(data, dict) or "error" in data:
        raise HarnessError(f"Causa inválida o desconocida: {file}")
    number = _case_number(data, file)
    docs = _documents(deps, number, data.get("pasos") or [], ocr)
    return {"causa": number, "resumen": docs["resumen"], "partes": docs["partes"], "judicatura": docs["judicatura"],
            "ciudad": docs["ciudad"], "documentos": [public(d) for d in docs["documentos"]],
            "expediente_electronico": [{k: v for k, v in e.items() if k != "texto"} | {"caracteres": len(e["texto"])}
                                       for e in docs["expediente_electronico"]]}


def _ranked(model: ProcessModel, sc: dict, corpus: Corpus, file: str) -> list[dict]:
    ranked = rank(model, sc["state"], corpus=corpus, case_name=file, cut_stage=sc["cut_stage"], unlocked=sc["unlocked"],
                  evidence_texts=_evidence_texts(sc["state"], sc["texts"]))
    if not ranked:
        raise HarnessError("El flujo de esta causa no ofrece actividades en este punto del proceso "
                           "(ni en la etapa desbloqueada ni en el catálogo transversal).")
    return ranked


def options(deps: Deps, file: str, modo: str, corte: str | None = None, fecha: str | None = None,
            limit: int = 15, ocr: bool = False, ruta=None) -> dict:
    sc = _scenario(deps, file, modo, corte, fecha, ocr)
    sc["deps"] = deps
    model: ProcessModel = sc["model"]
    corpus = corpus_for(deps, model, sc["code"])
    _apply_route(deps, sc, corpus, file, _parse_route(ruta))
    ranked = _ranked(model, sc, corpus, file)
    best = ranked[0]
    for o in ranked[:limit]:
        o["por_que"] = why(o, best, model.codigo)
    return {"causa": sc["number"], "modo": modo, "corte": corte, "fecha_decision": sc["reference"].isoformat(),
            "etapa_corte": model.stage_name(sc["cut_stage"]), "etapa_desbloqueada": model.stage_name(sc["unlocked"]),
            "antecedentes": [s.public(model) for s in sc["state"].steps],
            "ruta": _public_route(sc), "fin_disponible": any(o["grupo"] == "fin" for o in ranked),
            "supuesto_ruta": (f"Cada actuación especulada se dicta {HYP_GAP_DAYS} días hábiles después de la anterior, "
                              "sin impugnación de las partes.") if sc["ruta"] else None,
            "ocultas": len(sc["hidden"]), "opciones": ranked[:limit],
            "resto": [{"nodeId": o["nodeId"], "actividad": o["actividad"], "puntaje": o["puntaje"], "grupo": o["grupo"]}
                      for o in ranked[limit:]],
            "recomendada": {"nodeId": best["nodeId"], "actividad": best["actividad"], "puntaje": best["puntaje"]}}


def warm(deps: Deps) -> dict:
    """Precarga el modelo y el corpus de cada flujo presente (se llama al arrancar, en segundo plano)."""
    t = time.perf_counter()
    por_flujo: dict[str, dict] = {}
    for f in sorted(deps.list_cases()):
        try:
            d = (deps.load_case_light or deps.load_case)(f)
        except Exception:
            continue
        if isinstance(d, dict) and "error" not in d:
            por_flujo.setdefault(_flow_code(d.get("pasos") or []), d)
    for code, d in por_flujo.items():
        try:
            corpus_for(deps, model_for(deps, d), code)
        except Exception:
            continue
    return {"flujos": len(por_flujo), "segundos": round(time.perf_counter() - t, 2)}


def optimal_route(deps: Deps, file: str, *, ocr: bool = False) -> dict:
    """Rutas hacia el evento FIN desde el estado actual, con tres criterios (ver planner.py).

    Cada paso es una opción que el Harness declara procedente tras especular la ruta hasta ahí; el grafo
    de familias (BPMN + trayectorias reales del corpus, dejar-uno-fuera) aporta probabilidad y duración."""
    sc = _scenario(deps, file, "continuacion", None, None, ocr)
    model: ProcessModel = sc["model"]
    corpus = corpus_for(deps, model, sc["code"])
    sc["deps"] = deps
    key = _digest(["ruta-optima", sc["number"], sc["reference"].isoformat(), catalog_hash(), _CORPUS[sc["code"]][0],
                   [(s.seq, s.nombre, s.fecha) for s in sc["state"].steps], sorted(d.get("sha256") or "" for d in sc["docs"]["documentos"])])
    if key in _PLAN_CACHE:
        return _PLAN_CACHE[key]
    last = next((s for s in reversed(sc["state"].steps) if s.node_id and s.decisive), None)
    if last is None:
        raise HarnessError("La causa aún no tiene actuaciones decisivas desde las cuales planificar.")
    inicio = last.family["id"]
    arcos = planner.build_graph(model, corpus, file)
    base = dict(sc)
    cache: dict[tuple, list[dict]] = {(): _ranked(model, sc, corpus, file)}

    def expand(prefijo: tuple) -> list[dict]:
        if prefijo not in cache:
            # Copia del escenario base: _apply_route reemplaza (no modifica) pasos, textos y estado.
            s = dict(base, ruta=[])
            try:
                _apply_route(deps, s, corpus, file, list(prefijo))
                cache[prefijo] = _ranked(model, s, corpus, file)
            except HarnessError:
                cache[prefijo] = []
        return cache[prefijo]

    rutas = {}
    for criterio in planner.CRITERIOS:
        hallada = planner.search(expand, arcos, inicio, criterio)
        if hallada:
            ruta, validada = hallada
            rutas[criterio] = planner.describe(ruta) | {"validada_completa": validada}
            rutas[criterio]["corpus"] = planner.same_route(corpus, file, inicio, [e.destino for e in ruta])
    if not rutas:
        raise HarnessError("Ni el flujo BPMN ni las causas del corpus conectan el estado actual con un evento FIN.")
    out = {
        "harness": HARNESS_ID, "version": HARNESS_VERSION, "causa": sc["number"],
        "desde": {"familia": inicio, "actividad": last.label, "fecha": last.fecha, "etapa": model.stage_name(last.stage_idx)},
        "criterios": planner.CRITERIOS, "rutas": rutas, "estados_evaluados": len(cache),
        "grafo": {"familias": len({f for f in arcos} | {e.destino for outs in arcos.values() for e in outs.values()}),
                  "arcos": sum(len(outs) for outs in arcos.values()),
                  "causas_corpus": sum(1 for n, _, _ in corpus.timelines if n != _cid(file))},
        "supuestos": [f"Sin datos de duración se suponen {planner.SUPUESTO_DIAS} días calendario por actuación "
                      f"({HYP_GAP_DAYS} días hábiles sin impugnación).",
                      "Las probabilidades combinan el sustento del Harness con causas reales del mismo procedimiento; "
                      "no son una predicción del caso."],
    }
    if len(_PLAN_CACHE) >= _PLAN_MAX:
        _PLAN_CACHE.pop(next(iter(_PLAN_CACHE)))
    _PLAN_CACHE[key] = out
    return out


def corpus_endings(deps: Deps, file: str) -> dict:
    """Cómo concluyeron las otras causas del mismo flujo (dejar-uno-fuera) y cuánto tardaron.

    Solo cifras agregadas: nunca números ni textos de otras causas."""
    data = deps.load_case(file)
    if not isinstance(data, dict) or "error" in data:
        raise HarnessError(f"Causa inválida o desconocida: {file}")
    model = model_for(deps, data)
    code = _flow_code(data.get("pasos") or [])
    corpus = corpus_for(deps, model, code)
    me = _cid(file)
    otras = [(n, t, d) for n, t, d in corpus.timelines if n != me]
    finales = Counter(f for n, f in corpus.endings if n != me)
    duraciones: dict[str, list[int]] = defaultdict(list)
    for n, t, d in otras:
        if d and len(t) >= 1:
            try:
                dias = (date.fromisoformat(t[-1][1][:10]) - date.fromisoformat(t[0][1][:10])).days
            except (TypeError, ValueError):
                continue
            duraciones[t[-1][0]].append(dias)
    concluidas = sum(finales.values())
    todas = [x for v in duraciones.values() for x in v]
    return {"flujo": model.codigo, "procedimiento": model.nombre, "causas": len(otras), "concluidas": concluidas,
            "duracion_mediana_dias": int(statistics.median(todas)) if todas else None,
            "finales": [{"familia": f, "nombre": family_by_id(f)["nombre"], "causas": k,
                         "porcentaje": round(100 * k / concluidas) if concluidas else 0,
                         "duracion_mediana_dias": int(statistics.median(duraciones[f])) if duraciones.get(f) else None}
                        for f, k in finales.most_common()],
            "nota": "Duración: desde la primera hasta la última actuación decisiva de cada causa concluida."}


def run(deps: Deps, file: str, modo: str, opcion: str, corte: str | None = None, fecha: str | None = None,
        ocr: bool = False, actor: str = "harness", ruta=None) -> dict:
    sc = _scenario(deps, file, modo, corte, fecha, ocr)
    sc["deps"] = deps
    model: ProcessModel = sc["model"]
    corpus = corpus_for(deps, model, sc["code"])
    _apply_route(deps, sc, corpus, file, _parse_route(ruta))
    ranked = _ranked(model, sc, corpus, file)
    option = next((o for o in ranked if o["nodeId"] == opcion), None)
    if option is None:
        raise HarnessError("La opción elegida no está disponible en este punto del proceso "
                           "(solo la etapa desbloqueada y el catálogo transversal).")
    best = ranked[0]
    option["por_que"] = why(option, best, model.codigo)
    ctx = _context(sc, option)
    is_end = option["grupo"] == "fin"
    if is_end:
        ctx["conclusion"] = {**option["conclusion"], "articulos": option["articulos"]}
    providencia = draft(option, ctx)
    reference = None if is_end else _real_reference(sc, option)
    comparison = None
    if reference and reference.get("texto"):
        comparison = compare(providencia["secciones"]["cuerpo"] + "\n" + providencia["secciones"]["encabezado"],
                             reference["texto"], family=option["familia"], real_family=reference["familia"],
                             real_date=reference.get("fecha"), draft_date=providencia["fecha"], ctx=ctx,
                             business_days=deps.business_days, index=deps.legal_index)
    confidence = _confidence(option, ranked)
    corpus_eff = None if comparison else corpus_effectiveness(
        deps, model, sc["code"], option["familia"], providencia["secciones"]["cuerpo"], ctx, sc["number"])
    # En continuación (sin documento real): efectividad de la ruta hasta esta actuación frente al corpus.
    route_eval = None if comparison or sc["hidden"] else _route_evaluation(deps, sc, corpus, option, corpus_eff, end=is_end)
    if route_eval:
        if is_end or sc["ruta"]:
            confidence = {**confidence, "confianza": route_eval["confianza"], "confianza_actuacion": option["puntaje"],
                          "base": "media geométrica del sustento de cada actuación de la ruta" + (" y del cierre" if is_end else "")}
        corpus_eff = route_eval["efectividad"]
    eff_value = comparison["efectividad"] if comparison else (corpus_eff or {}).get("efectividad")
    metric = eff_value if eff_value is not None else confidence["confianza"]
    metric_type = "efectividad" if comparison else ("efectividad_corpus" if eff_value is not None else "confianza")
    result = {
        "causa": sc["number"], "modo": modo, "corte": corte, "fecha_decision": sc["reference"].isoformat(),
        "etapa_corte": model.stage_name(sc["cut_stage"]), "etapa_desbloqueada": model.stage_name(sc["unlocked"]),
        "antecedentes": {"actuaciones": len(sc["state"].steps), "documentos_analizados": len(sc["state"].docs),
                         "con_texto": len(sc["state"].texts), "ultima": sc["state"].steps[-1].public(model) if sc["state"].steps else None,
                         "resumen_documental": sc["docs"]["resumen"]},
        "opcion": option, "veredicto": _verdict(option, ranked),
        "recomendada": {k: best[k] for k in ("nodeId", "actividad", "puntaje", "familia")},
        "alternativas": [{k: o[k] for k in ("nodeId", "actividad", "puntaje", "grupo", "procede")} for o in ranked[:8]],
        "providencia": providencia,
        "referencia_real": {k: v for k, v in (reference or {}).items() if k != "texto"} or None,
        "texto_real": (reference or {}).get("texto"),
        "comparacion": comparison, "confianza": confidence, "efectividad_corpus": corpus_eff,
        "ruta": route_eval["pasos"] if route_eval else _public_route(sc),
        "conclusion": ({"tipo": conclusion_type(option["conclusion"]["familia"], option["conclusion"]["actividad"]),
                        **option["conclusion"]} if is_end else None),
        "supuesto_ruta": (f"Cada actuación especulada se dicta {HYP_GAP_DAYS} días hábiles después de la anterior, "
                          "sin impugnación de las partes.") if sc["ruta"] else None,
        "metrica": {"tipo": metric_type, "valor": round(metric, 4),
                    "umbral": ACCEPTANCE, "aceptada": metric >= ACCEPTANCE},
        "trazabilidad": {"harness": f"{HARNESS_ID}@{HARNESS_VERSION}", "catalogo_hash": catalog_hash(),
                         "documentos": sorted({d["sha256"] for d in sc["state"].docs if d.get("sha256")}),
                         "sin_llm": True},
    }
    result["trazabilidad"]["resultado_hash"] = _digest({k: result[k] for k in ("causa", "modo", "corte", "opcion", "providencia",
                                                                              "comparacion", "ruta")})
    if deps.log:
        try:
            deps.log(actor=f"sistema/{HARNESS_ID}", accion="harness_xai",
                     detalle=(f"causa={sc['number']} modo={modo} corte={corte or '-'} opcion={option['actividad']} "
                              f"metrica={result['metrica']['tipo']}:{metric:.3f} hash={result['trazabilidad']['resultado_hash'][:12]}"),
                     refs=["/api/harness/ejecutar"], tipo="sistema")
        except Exception:
            pass
    return result


def _route_evaluation(deps: Deps, sc: dict, corpus: Corpus, end_option: dict, end_eff: dict | None,
                      end: bool = True) -> dict:
    """Confianza y efectividad de la ruta especulada hasta la opción elegida (el evento FIN, si end)."""
    model: ProcessModel = sc["model"]
    steps = []
    for r in sc["ruta"]:
        eff = corpus_effectiveness(deps, model, sc["code"], r["familia"], r["_texto"], r["_ctx"], sc["number"])
        steps.append({**{k: v for k, v in r.items() if not k.startswith("_")},
                      "efectividad": (eff or {}).get("efectividad"), "referencias": (eff or {}).get("referencias", 0)})
    scores = [max(s["puntaje"], 0.01) for s in steps] + [max(end_option["puntaje"], 0.01)]
    confidence = round(math.exp(sum(math.log(v) for v in scores) / len(scores)), 4)
    families = [s["familia"] for s in steps] + ["fin" if end else end_option["familia"]]
    traj = corpus.trajectory_similarity(sc["start_stage"], families, sc["number"]) if corpus else None
    docs = [s["efectividad"] for s in steps if s["efectividad"] is not None]
    if end_eff and end_eff.get("efectividad") is not None:
        docs.append(end_eff["efectividad"])
    parts = {"trayectoria": traj["similitud"] if traj else None,
             "documental": round(sum(docs) / len(docs), 4) if docs else None}
    used = [v for v in parts.values() if v is not None]
    value = round(sum(used) / len(used), 4) if used else None
    return {"pasos": steps, "confianza": confidence,
            "efectividad": None if value is None else {
                "efectividad": value, "componentes": parts,
                "referencias": sum(s["referencias"] for s in steps) + ((end_eff or {}).get("referencias") or 0),
                "causas_comparadas": (traj or {}).get("causas_comparadas", 0),
                "base": ("similitud de la ruta con las trayectorias reales de otras causas desde la misma etapa"
                         + ("" if end else " (qué parte de la ruta siguieron, en orden)") + " y, cuando existen, de cada providencia con "
                         "providencias reales del mismo tipo")}}


def evaluate(deps: Deps, files: list[str], *, ocr: bool = False) -> dict:
    """Modo validación sobre cada corte disponible de cada causa: el juez elige la opción real."""
    rows = []
    for f in files:
        try:
            overview = case_overview(deps, f)
        except Exception as exc:          # una causa defectuosa no detiene la evaluación: queda registrada
            rows.append({"causa": f, "error": f"{type(exc).__name__}: {exc}"})
            continue
        for cut in overview["modo_validacion"]["cortes_disponibles"]:
            try:
                opts = options(deps, f, "validacion", cut["corte"], ocr=ocr, limit=200)
            except Exception as exc:
                rows.append({"causa": f, "corte": cut["corte"], "error": f"{type(exc).__name__}: {exc}"})
                continue
            real = cut["siguiente_real"]
            ranked = opts["opciones"] + opts["resto"]
            pos = next((i for i, o in enumerate(ranked, 1) if norm_label(o["actividad"]) == norm_label(real["actividad_bpmn"] or real["nombre"])), None)
            chosen = ranked[pos - 1] if pos else None
            real_family = family_of(real["actividad_bpmn"] or real["nombre"])["id"]
            best_family = ranked[0]["familia"] if ranked else None
            row = {"causa": overview["causa"], "flujo": overview["flujo"], "corte": cut["corte"],
                   "real": real["actividad_bpmn"] or real["nombre"], "familia_real": real_family,
                   "recomendada": opts["recomendada"]["actividad"], "familia_recomendada": best_family,
                   "posicion_real": pos, "top1": pos == 1, "top3": bool(pos and pos <= 3),
                   "top1_familia": best_family == real_family, "en_opciones": pos is not None}
            if chosen:
                try:
                    res = run(deps, f, "validacion", chosen["nodeId"], cut["corte"], ocr=ocr, actor="evaluacion")
                except HarnessError as exc:
                    rows.append({**row, "error": str(exc)})
                    continue
                row.update(metrica=res["metrica"]["tipo"], valor=res["metrica"]["valor"], aceptada=res["metrica"]["aceptada"],
                           efectividad=(res["comparacion"] or {}).get("efectividad"), confianza=res["confianza"]["confianza"],
                           componentes=(res["comparacion"] or {}).get("componentes"), fuente_real=(res["referencia_real"] or {}).get("fuente"))
            rows.append(row)
    ok = [r for r in rows if "error" not in r]
    eff = [r["efectividad"] for r in ok if r.get("efectividad") is not None]
    conf = [r["confianza"] for r in ok if r.get("confianza") is not None]
    def mean(v):
        return round(sum(v) / len(v), 4) if v else None
    def summary(sub):
        e = [r["efectividad"] for r in sub if r.get("efectividad") is not None]
        return {"cortes": len(sub), "top1": mean([1.0 if r["top1"] else 0.0 for r in sub]),
                "top3": mean([1.0 if r["top3"] else 0.0 for r in sub]),
                "top1_familia": mean([1.0 if r["top1_familia"] else 0.0 for r in sub]),
                "real_en_opciones": mean([1.0 if r["en_opciones"] else 0.0 for r in sub]),
                "efectividad_media": mean(e), "con_documento_real": len(e)}
    flows = sorted({r["flujo"] for r in ok})
    return {"cortes_evaluados": len(ok), "errores": len(rows) - len(ok),
            "por_flujo": {f: summary([r for r in ok if r["flujo"] == f]) for f in flows},
            "top1_familia": mean([1.0 if r["top1_familia"] else 0.0 for r in ok]),
            "real_en_opciones": mean([1.0 if r["en_opciones"] else 0.0 for r in ok]),
            "top1": mean([1.0 if r["top1"] else 0.0 for r in ok]), "top3": mean([1.0 if r["top3"] else 0.0 for r in ok]),
            "efectividad_media": mean(eff), "con_documento_real": len(eff),
            "confianza_media": mean(conf), "aceptadas": sum(1 for r in ok if r.get("aceptada")),
            "umbral": ACCEPTANCE, "filas": rows}

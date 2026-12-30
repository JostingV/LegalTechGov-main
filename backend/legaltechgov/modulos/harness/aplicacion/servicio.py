"""Orquestación del Harness XAI: estado de la causa, opciones, redacción por API y evaluación en lote.

Modo «validacion» (Verificar): se corta la causa tras una actuación (o en una etapa) y se ocultan
las posteriores. El juez elige la actividad siguiente; la providencia se redacta solo con lo anterior
al corte y se compara con la real.

Modo «continuacion» (Continuar): la causa se toma completa y se desbloquea la etapa siguiente.
En los dos modos se ofrece también lo que sigue dentro de la etapa actual (dominio/ranking.py, ``options_for``).
Las actuaciones que el juez va eligiendo se agregan como antecedentes hipotéticos, con su señal mínima
(dominio/senales.py) o, si la generó y la aceptó, con la providencia redactada, hasta un evento FIN.
Supuesto declarado: entre actuaciones especuladas transcurren 15 días hábiles sin impugnación.

Solo ``generate`` llama al modelo, por el puerto Redactor (puertos.py), una vez por causa, punto del recorrido, actividad,
modelo y versión de las instrucciones (adaptadores/cache.py). Las opciones, la ruta óptima, la evaluación en lote,
la precarga y el Asistente COGEP no gastan tokens.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from legaltechgov.modulos.harness import HARNESS_ID, HARNESS_VERSION
from legaltechgov.modulos.harness.adaptadores.cache import Generaciones, huella
from legaltechgov.modulos.harness.aplicacion import contexto as ctxmod, redaccion
from legaltechgov.modulos.harness.aplicacion.contexto import add_business_days as _add_business_days
from legaltechgov.modulos.harness.aplicacion.documentos import analyze_case
from legaltechgov.modulos.harness.dominio import (
    avance, confianza, norma, planificador as planner, ubicacion, verificacion
)
from legaltechgov.modulos.harness.dominio.catalogo import FAMILIES, catalog_hash, family_by_id, family_of
from legaltechgov.modulos.harness.dominio.comparacion import compare
from legaltechgov.modulos.harness.dominio.documentos import public
from legaltechgov.modulos.harness.dominio.flujo import ProcessModel, Step, norm_label
from legaltechgov.modulos.harness.dominio.ranking import CaseState, Corpus, _cid, rank, score_option, why
from legaltechgov.modulos.harness.dominio.sanear import sanear
from legaltechgov.modulos.harness.dominio.senales import senal
from legaltechgov.modulos.harness.dominio.seudonimos import marcadores
from legaltechgov.modulos.harness.puertos import Deps, RedaccionError, Redactor


log = logging.getLogger(__name__)

MODES = ("validacion", "continuacion")
HYP_GAP_DAYS = 15           # días hábiles supuestos entre actuaciones especuladas (términos de ley sin impugnación)
MAX_ROUTE = 30
AVISO = "Borrador generado por IA · requiere revisión humana"


class HarnessError(ValueError):
    def __init__(self, mensaje: str, *, estado: int = 400, detalle: dict | None = None):
        super().__init__(mensaje)
        self.estado, self.detalle = estado, detalle or {}


_CORPUS: dict[str, tuple[str, Corpus]] = {}
_CORPUS_TEXTS: dict[str, tuple[str, dict[str, list[tuple[str, str]]]]] = {}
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
        unlocked = _unlocked(model, cut_stage)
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
    """Etapa siguiente a la alcanzada; la primera si la causa aún no tiene actuaciones de etapa; None en la última."""
    if reached is None:
        return 0 if model.stages else None
    return reached + 1 if reached + 1 < len(model.stages) else None


def _parse_route(ruta) -> list[str]:
    if not ruta:
        return []
    items = [r.strip() for r in (ruta.split(",") if isinstance(ruta, str) else ruta) if r and r.strip()]
    if len(items) > MAX_ROUTE:
        raise HarnessError(f"La ruta admite como máximo {MAX_ROUTE} actuaciones.")
    return items


def _parse_accepted(aceptadas, ruta: list[str]) -> dict[int, str]:
    """«1:<id>,3:<id>» o lista de ids alineada con la ruta (vacío = no aceptada) → {paso: id de generación}."""
    if not aceptadas:
        return {}
    out: dict[int, str] = {}
    items = aceptadas.split(",") if isinstance(aceptadas, str) else list(aceptadas)
    for i, item in enumerate(items, 1):
        item = (item or "").strip()
        if not item:
            continue
        paso, _, gid = item.rpartition(":") if ":" in item else (str(i), "", item)
        if not re.fullmatch(r"[0-9a-f]{64}", gid) or not paso.isdigit() or not 1 <= int(paso) <= len(ruta):
            raise HarnessError("Identificador de providencia aceptada inválido.")
        out[int(paso)] = gid
    return out


def _apply_route(deps: Deps, sc: dict, corpus: Corpus, file: str, ruta: list[str],
                 aceptadas: dict[int, str] | None = None) -> None:
    """Agrega como antecedentes hipotéticos las actuaciones elegidas, cada una con su señal mínima (senales.py)
    o, si el juez generó la providencia y la aceptó, con ese texto (leído de la caché, sin llamar a la API)."""
    if not ruta:
        return
    if sc["hidden"]:
        raise HarnessError("La ruta especulativa solo aplica en el modo continuación.")
    aceptadas = aceptadas or {}
    model: ProcessModel = sc["model"]
    base = [sc["number"], sc["reference"].isoformat(), catalog_hash(),
            [(s.seq, s.nombre, s.fecha) for s in sc["state"].steps], sorted(d.get("sha256") or "" for d in sc["docs"]["documentos"]),
            sorted(aceptadas.items())]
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
        generada = _accepted_text(deps, sc, i, node_id, aceptadas.get(i))
        opt = next((o for o in ranked if o["nodeId"] == node_id), None)
        if opt is None and generada:
            # Actividad de una etapa posterior que el juez confirmó, generó y aceptó: entra a la ruta.
            opt = next((o for o in _later(model, sc, corpus, file, ranked) if o["nodeId"] == node_id), None)
        if opt is None:
            raise HarnessError(f"El paso {i} de la ruta ya no está disponible en ese punto del proceso.")
        if opt["grupo"] == "fin":
            raise HarnessError("La ruta ya llegó al evento FIN: no admite más actuaciones.")
        if opt["procede"] is False and not generada:
            failed = "; ".join(c["descripcion"] for c in opt["precondiciones"] if c["cumple"] is False) or ", ".join(opt["bloqueos"])
            raise HarnessError(f"El paso {i} de la ruta («{opt['actividad']}») está bloqueado: {failed}.")
        hechos = senal(opt, ctxmod.contexto(sc, opt))
        seq = (steps[-1].seq if steps else 0) + 1
        when = sc["reference"]
        step = model.trace([{"seq": seq, "FechaProvidencia": when.isoformat(), "NombreProvidencia": opt["actividad"],
                             "TipoProvidencia": opt["tipo_providencia"], "nodeId": node_id, "_hipotetica": True}])[0]
        steps.append(step)
        texts[seq] = (generada, "providencia generada y aceptada por el juez") if generada else (hechos, "señal de la actuación especulada")
        sc["ruta"].append({"paso": i, "seq": seq, "nodeId": node_id, "actividad": opt["actividad"], "grupo": opt["grupo"],
                           "familia": opt["familia"], "fecha": when.isoformat(), "puntaje": opt["puntaje"],
                           "procede": opt["procede"], "senal": hechos,
                           **({"generacion": aceptadas[i], "aceptada": True} if generada else {}),
                           **({"confirmada": True} if opt["procede"] is False else {})})
        reference = _add_business_days(deps, when, HYP_GAP_DAYS)
        reached = model.reached(steps)
        sc.update(reference=reference, texts=texts, cut_stage=reached, unlocked=_unlocked(model, reached),
                  state=_state(steps, sc["docs"], texts, reference, deps))
        if len(_ROUTE_CACHE) >= _ROUTE_MAX:
            _ROUTE_CACHE.pop(next(iter(_ROUTE_CACHE)))
        _ROUTE_CACHE[_digest(base + [ruta[:i]])] = (list(steps), dict(texts), reference, [dict(r) for r in sc["ruta"]])


def _public_route(sc: dict) -> list[dict]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in sc["ruta"]]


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


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _ia(deps: Deps) -> dict:
    return deps.ia if deps.ia is not None else redaccion.configuracion()


def _store(deps: Deps) -> Generaciones:
    return Generaciones(deps.generaciones_dir or deps.cases_dir / ".harness_cache" / "generaciones")


def _accepted_text(deps: Deps, sc: dict, paso: int, node_id: str, gid: str | None) -> str | None:
    """Texto restaurado de una providencia generada que el juez aceptó en ese paso de la ruta."""
    if not gid:
        return None
    entry = _store(deps).leer(gid)
    if not entry or entry.get("causa") != sc["number"] or entry.get("opcion") != node_id \
            or entry.get("modo") != "continuacion" or entry.get("paso") != paso:
        raise HarnessError(f"La providencia aceptada del paso {paso} no corresponde a esa actuación: vuelva a generarla.")
    return _restore(entry)["documento"]


def _restore(entry: dict) -> dict:
    tabla = entry.get("seudonimos") or {}
    def r(v):
        if isinstance(v, str):
            return re.sub(r"\b(?:PERSONA|CEDULA|RUC|CORREO|TELEFONO|CUENTA|DIRECCION|IDENTIFICADOR|JUICIO)_\d+\b",
                          lambda m: tabla.get(m.group(0), m.group(0)), v)
        if isinstance(v, list):
            return [r(x) for x in v]
        if isinstance(v, dict):
            return {k: r(x) for k, x in v.items()}
        return v
    return r(entry["respuesta"])


# ── API del servicio ──────────────────────────────────────────────────────────────

def status(deps: Deps) -> dict:
    return {"componente": "Harness XAI", "id": HARNESS_ID, "version": HARNESS_VERSION, "modos": list(MODES),
            "etiqueta": "IA explicable · vía API, sin entrenamiento",
            "modelos_de_lenguaje": ("redacción por la API de Anthropic, solo al elegir una actividad; opciones, rutas y "
                                    "verificación por reglas y estadística descriptiva reproducibles"),
            "ia": redaccion.estado_publico(_ia(deps)),
            "catalogo_hash": catalog_hash(), "ocr": "Tesseract local (spa) con caché por hash", "aviso": AVISO}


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
    unlocked = _unlocked(model, reached)
    return {"causa": _case_number(data, file), "flujo": model.codigo, "procedimiento": model.nombre,
            "etapas": [{"numero": model.stage_num(i), "nombre": model.stage_name(i)} for i in range(len(model.stages))],
            "etapa_alcanzada": model.stage_name(reached), "trayectoria": [s.public(model) for s in steps],
            "modo_validacion": {"cortes_disponibles": cuts},
            "modo_continuacion": {"etapa_desbloqueada": model.stage_name(unlocked),
                                  "nota": None if unlocked is not None else "La causa está en la última etapa: se ofrecen las actividades pendientes de esa etapa y el catálogo transversal."},
            "avance": avance.resumen(model, _steps_ubicados(deps, model, data, file), deps.today())}


def _steps_ubicados(deps: Deps, model: ProcessModel, data: dict, file: str) -> list:
    """Trayectoria para «¿En qué va esta causa?» con las actuaciones que SATJE no ubicó, ubicadas por su nombre
    (ubicacion.py), como las dibuja el diagrama. Las opciones, el corpus y el Asistente COGEP siguen con la
    ubicación de SATJE: una razón de ejecutoria posterior al archivo, ubicada en la cuadrícula, haría que el
    corpus dejara de contar esa causa como concluida."""
    pasos = [dict(p) for p in data.get("pasos") or []]
    ubicacion.ubicar(pasos, deps.workflow_for(_flow_code(pasos)), Path(file).stem)
    return model.trace(pasos)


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


def _later(model: ProcessModel, sc: dict, corpus: Corpus, file: str, ranked: list[dict]) -> list[dict]:
    """Actividades de etapas posteriores a la desbloqueada: el juez puede elegirlas fuera del orden del flujo.
    No proceden («orden del flujo», con el artículo del procedimiento) y solo se redactan si confirma. No entran
    en el orden de opciones (ni en el chat, la ruta óptima o la evaluación): van aparte."""
    if sc["unlocked"] is None:
        return []                                   # última etapa: lo pendiente ya está entre las opciones
    desde = sc["unlocked"] + 1
    ya = {o["nodeId"] for o in ranked} | {s.node_id for s in sc["state"].steps if s.node_id}
    art = ORDEN_FLUJO_ARTICULO.get((model.codigo or "").split()[0] if model.codigo else "", "")
    previa = model.stage_name(sc["unlocked"]) if sc["unlocked"] is not None else None
    out = []
    for i in range(desde, len(model.stages)):
        for n in model.stage_nodes(i):
            if n["id"] in ya:
                continue
            o = score_option({**n, "_grupo": "posterior"}, model=model, state=sc["state"], corpus=corpus, case_name=file,
                             cut_stage=sc["cut_stage"], evidence_texts=_evidence_texts(sc["state"], sc["texts"]))
            regla = {"id": "orden_flujo", "cumple": False, "articulo": art or f"Flujo {model.codigo}",
                     "descripcion": (f"Corresponde a {model.stage_name(i)}; según el flujo {model.codigo}, antes debe "
                                     f"cumplirse {previa}" if previa else
                                     f"Corresponde a {model.stage_name(i)}, fuera del orden del flujo {model.codigo}"),
                     "evidencia": "El procedimiento avanza por etapas: no se salta a una posterior."}
            o.update(procede=False, posicion=None, precondiciones=[regla] + o["precondiciones"], bloqueos=["orden_flujo"] + o["bloqueos"],
                     flujo_detalle=f"Pertenece a {model.stage_name(i)}, posterior a la etapa que corresponde ahora.")
            out.append(o)
    return out


# Artículo que fija el orden del procedimiento, por flujo (141: procedimiento sumario).
ORDEN_FLUJO_ARTICULO = {"141": "Art. 333"}


def options(deps: Deps, file: str, modo: str, corte: str | None = None, fecha: str | None = None,
            limit: int = 15, ocr: bool = False, ruta=None, aceptadas=None, posteriores: bool = False) -> dict:
    sc = _scenario(deps, file, modo, corte, fecha, ocr)
    sc["deps"] = deps
    model: ProcessModel = sc["model"]
    corpus = corpus_for(deps, model, sc["code"])
    pasos = _parse_route(ruta)
    _apply_route(deps, sc, corpus, file, pasos, _parse_accepted(aceptadas, pasos))
    ranked = _ranked(model, sc, corpus, file)
    best = ranked[0]
    for o in ranked[:limit]:
        o["por_que"] = why(o, best, model.codigo)
    extra = {"posteriores": _later(model, sc, corpus, file, ranked)} if posteriores else {}
    return {**extra, "causa": sc["number"], "modo": modo, "corte": corte, "fecha_decision": sc["reference"].isoformat(),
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
    """Rutas hacia el evento FIN desde el estado actual, con tres criterios (ver dominio/planificador.py).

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




# ── Redacción por API (solo aquí se gastan tokens) ────────────────────────────────

def _prepare(deps: Deps, file: str, modo: str, opcion: str, corte, fecha, ocr: bool, ruta, aceptadas) -> dict:
    """Escenario, actividad elegida, carga seudonimizada y clave de caché. No llama al modelo."""
    sc = _scenario(deps, file, modo, corte, fecha, ocr)
    sc["deps"] = deps
    model: ProcessModel = sc["model"]
    corpus = corpus_for(deps, model, sc["code"])
    pasos = _parse_route(ruta)
    acc = _parse_accepted(aceptadas, pasos)
    _apply_route(deps, sc, corpus, file, pasos, acc)
    ranked = _ranked(model, sc, corpus, file)
    option = next((o for o in ranked if o["nodeId"] == opcion), None) \
        or next((o for o in _later(model, sc, corpus, file, ranked) if o["nodeId"] == opcion), None)
    if option is None:
        raise HarnessError("La actividad elegida no está disponible en este punto del proceso.")
    option["por_que"] = why(option, ranked[0], model.codigo)
    clase = norma.clase_documento(option["tipo_providencia"], option["actividad"])
    normas = norma.textos(deps.legal_index, norma.aplicables(option, clase))
    hechos = ctxmod.contexto(sc, option, estricto=True)
    del_tipo = [f["id"] for f in FAMILIES if norma.clase_documento(f["tipo"], f["nombre"]) == clase]
    ejemplos = ctxmod.ejemplos(corpus_texts(deps, model, sc["code"]), sc["number"], option["familia"],
                               option["tipo_providencia"], del_tipo)
    carga, seud = ctxmod.seudonimizar(ctxmod.carga(sc, option, clase=clase, normas=normas, ejemplos=ejemplos, hechos=hechos))
    mensaje = redaccion.mensaje(carga)
    ia = _ia(deps)
    params = redaccion.parametros(ia, clase)
    # Punto del recorrido y huella de los antecedentes, sin fechas del día (las actuaciones especuladas se
    # fechan desde hoy): volver mañana al mismo punto reutiliza la misma generación.
    punto = f"validacion:{len(sc['state'].steps)}" if modo == "validacion" else "continuacion:" + ",".join(pasos)
    antecedentes = [(s.seq, s.nombre, None if s.raw.get("_hipotetica") else s.fecha[:10],
                     huella((sc["texts"].get(s.seq) or ("", ""))[0])) for s in sc["state"].steps]
    docs = sorted(d.get("sha256") or "" for d in ctxmod.docs_previos(sc))
    # El origen separa los borradores simulados de los reales: pasar a HARNESS_IA_MODO=api no sirve un simulado.
    origen = getattr(deps.redactor, "modo", None) or ia["modo"]
    clave = Generaciones.clave(causa=sc["number"], modo=modo, punto=punto, opcion=opcion, modelo=params["modelo"],
                               esfuerzo=params["esfuerzo"], instrucciones=redaccion.PROMPT_VERSION, origen=origen,
                               antecedentes=huella([antecedentes, docs, sorted(acc.items())]))
    return {"sc": sc, "file": file, "modo": modo, "corte": corte, "option": option, "ranked": ranked, "clase": clase,
            "normas": normas, "hechos": hechos, "mensaje": mensaje, "seud": seud, "ia": ia, "params": params,
            "punto": punto, "paso": len(pasos) + 1 if modo == "continuacion" else None, "clave": clave}


def preview(deps: Deps, file: str, modo: str, opcion: str, corte: str | None = None, fecha: str | None = None, *,
            ocr: bool = False, ruta=None, aceptadas=None) -> dict:
    """Exactamente lo que se enviaría al modelo (instrucciones y mensaje seudonimizado), sin enviarlo."""
    p = _prepare(deps, file, modo, opcion, corte, fecha, ocr, ruta, aceptadas)
    return {"modelo": p["params"]["modelo"], "esfuerzo": p["params"]["esfuerzo"], "max_tokens": p["params"]["max_tokens"],
            "clase": p["clase"], "clave": p["clave"], "en_cache": _store(deps).leer(p["clave"]) is not None,
            "seudonimizacion": p["seud"].resumen(), "dudosas": p["seud"].dudosas.most_common(50),
            "residuos": p["seud"].residuos(p["mensaje"]), "caracteres": len(p["mensaje"]),
            "sistema": redaccion.INSTRUCCIONES, "mensaje": p["mensaje"]}


def generate(deps: Deps, file: str, modo: str, opcion: str, corte: str | None = None, fecha: str | None = None, *,
             ocr: bool = False, ruta=None, aceptadas=None, confirmar: bool = False, actor: str = "harness") -> dict:
    """Redacta la providencia de la actividad elegida (una llamada por clave; luego, desde la caché)."""
    p = _prepare(deps, file, modo, opcion, corte, fecha, ocr, ruta, aceptadas)
    option = p["option"]
    if option["grupo"] == "transversal":
        raise HarnessError("Las actividades transversales son informativas: no se redactan desde el diagrama.")
    if option["grupo"] == "fin" and p["sc"]["hidden"]:
        raise HarnessError("El cierre del proceso solo se redacta en Continuar.")
    if option["procede"] is False and not confirmar:
        motivos = [{"descripcion": c["descripcion"], "articulo": c["articulo"], "evidencia": c.get("evidencia")}
                   for c in option["precondiciones"] if c["cumple"] is False]
        raise HarnessError("La actividad no procede en este punto: confirme para redactarla de todos modos.", estado=409,
                           detalle={"requiere_confirmacion": True, "motivos": motivos})
    store, clave = _store(deps), p["clave"]
    entry, desde_cache = store.leer(clave), True
    if entry is None:
        with store.candado(clave):           # un doble clic espera aquí y luego lee lo que guardó el primero
            entry = store.leer(clave)
            if entry is None:
                desde_cache = False
                entry = _call_model(deps, p, actor)
                store.guardar(clave, entry)
    return _sheet(deps, p, entry, desde_cache)


def _redactor(deps: Deps, ia: dict) -> Redactor:
    if deps.redactor is not None:
        return deps.redactor
    if deps.elegir_redactor is None:
        raise RedaccionError("sin_redactor", "No hay un redactor configurado para el Harness XAI.", estado=503)
    return deps.elegir_redactor(ia)


def _call_model(deps: Deps, p: dict, actor: str) -> dict:
    params = p["params"]
    try:
        cliente = _redactor(deps, p["ia"])
        resp = cliente.generar(modelo=params["modelo"], esfuerzo=params["esfuerzo"], sistema=redaccion.INSTRUCCIONES,
                               mensaje=p["mensaje"], esquema=redaccion.ESQUEMA, max_tokens=params["max_tokens"])
        datos = redaccion.validar(resp.datos)
    except RedaccionError as exc:
        _log(deps, actor, p, None, error=exc.codigo)
        raise HarnessError(exc.mensaje, estado=exc.estado, detalle={"codigo": exc.codigo, **exc.detalle})
    entry = {"clave": p["clave"], "creado": time.strftime("%Y-%m-%dT%H:%M:%S"), "causa": p["sc"]["number"],
             "modo": p["modo"], "punto": p["punto"], "paso": p["paso"], "opcion": p["option"]["nodeId"],
             "actividad": p["option"]["actividad"], "clase": p["clase"], "modelo_pedido": params["modelo"],
             "modelo": resp.modelo, "esfuerzo": params["esfuerzo"], "instrucciones": redaccion.PROMPT_VERSION,
             "simulado": getattr(cliente, "modo", "") == "simulado", "uso": resp.uso, "carga_sha256": huella(p["mensaje"]),
             "respuesta": datos, "seudonimos": dict(p["seud"].originales)}
    _log(deps, actor, p, entry)
    return entry


def _log(deps: Deps, actor: str, p: dict, entry: dict | None, error: str | None = None) -> None:
    """Bitácora de la llamada: modelo, tokens e identificador; nunca texto de la causa."""
    uso = (entry or {}).get("uso") or {}
    detalle = (f"causa={p['sc']['number']} modo={p['modo']} opcion={p['option']['nodeId']} clase={p['clase']} "
               f"modelo={(entry or {}).get('modelo') or p['params']['modelo']} esfuerzo={p['params']['esfuerzo']} "
               f"tokens_entrada={uso.get('input_tokens', 0)} tokens_salida={uso.get('output_tokens', 0)} "
               f"cache_lectura={uso.get('cache_read_input_tokens', 0)} simulado={int(bool((entry or {}).get('simulado')))} "
               f"id={p['clave'][:12]}" + (f" error={error}" if error else ""))
    log.info("harness IA %s", detalle)
    if deps.log:
        try:
            deps.log(actor=actor or "harness", accion="harness_ia", detalle=detalle, refs=["/api/harness/generar"], tipo="sistema")
        except Exception:
            pass


def _pdf_by_seq(sc: dict) -> dict[int, str]:
    out = {}
    for d in sc["docs"]["documentos"]:
        link = (d.get("actuacion_vinculada") or {}).get("seq")
        if link is not None and d["archivo"].lower().endswith(".pdf") and d.get("tipo_documental") != "boleta_citacion":
            out.setdefault(link, d["archivo"])
    return out


def _pdf_url(file: str, archivo: str) -> str:
    from urllib.parse import quote
    return f"/api/harness/pdf?file={quote(file)}&doc={quote(archivo)}"


def _cogep_url(pagina: int | None) -> str:
    return "/api/harness/cogep-pdf" + (f"#page={pagina}" if pagina else "")


def _sheet(deps: Deps, p: dict, entry: dict, desde_cache: bool) -> dict:
    """La hoja: documento, confianza, justificación con el COGEP y el camino que llevó al texto."""
    sc, option, model = p["sc"], p["option"], p["sc"]["model"]
    resp = _restore(entry)
    doc, doc_seud = resp["documento"], entry["respuesta"]["documento"]
    elems = verificacion.elementos(doc_seud, entry["clase"])
    # La verificación corre sobre el texto seudonimizado (sus patrones reconocen PERSONA_n); la evidencia
    # se muestra al juez con los datos restaurados, igual que el documento.
    evid = _restore({"respuesta": [e["evidencia"] for e in elems], "seudonimos": entry.get("seudonimos")})
    elems = [{**e, "evidencia": x} for e, x in zip(elems, evid)]
    arts =verificacion.articulos(doc, resp["articulos_citados"], p["normas"], deps.legal_index, sc["reference"])
    req = confianza.requisitos(option["precondiciones"], elems)
    sup = option.get("corpus_detalle") or {}
    practica = option["componentes"]["corpus"] if sup.get("causas") else None
    real, comparacion = None, None
    pdfs = _pdf_by_seq(sc)
    if p["modo"] == "validacion":
        ref = _real_reference(sc, option)
        if ref:
            step = next((s for s in sc["hidden"] if s.seq == ref.get("seq")), None)
            real = {k: ref.get(k) for k in ("relacion", "seq", "nombre", "actividad_bpmn", "fecha", "fuente", "texto")}
            real["html"] = sanear(step.raw.get("Providencia")) if step is not None else ""
            real["id_providencia"] = step.raw.get("IdProvidencia") if step is not None else None
            real["pdf"] = _pdf_url(p["file"], pdfs[ref["seq"]]) if ref.get("seq") in pdfs else None
            # «Difiere» se mide contra lo que realmente siguió al corte, aunque la misma actividad aparezca después.
            nxt = sc["real_next"]
            real["difiere"] = nxt is None or not (nxt.node_id == option["nodeId"]
                                                  or norm_label(nxt.node_label or nxt.label) == norm_label(option["actividad"]))
            real["actividad_real"] = (nxt.node_label or nxt.nombre) if nxt is not None else None
            real["siguiente"] = ({"seq": nxt.seq, "nombre": nxt.nombre, "actividad": nxt.node_label, "fecha": nxt.fecha[:10]}
                                 if nxt is not None else None)
            if ref.get("texto"):
                comparacion = compare(doc, ref["texto"], family=option["familia"], real_family=ref["familia"],
                                      real_date=ref.get("fecha"), draft_date=sc["reference"].isoformat(), ctx=p["hechos"],
                                      business_days=deps.business_days, index=deps.legal_index)
    conf = confianza.calcular(
        requisitos=req["valor"], articulos=arts["fraccion"], practica=practica,
        parecido=comparacion["efectividad"] if comparacion else None,
        detalle={"requisitos": {"items": req["items"]}, "articulos": {"validos": arts["validos"], "total": arts["total"]},
                 "practica": {"corpus": sup}, "parecido": {"componentes": (comparacion or {}).get("componentes")}})
    entregados = {n["numero"] for n in p["normas"]}
    extra = [norma.articulo(deps.legal_index, a["numero"]) for a in arts["citados"] if a["existe"] and a["numero"] not in entregados]
    cogep = [{**n, "url": _cogep_url(n["pagina"]), "entregado": n["numero"] in entregados,
              "reformas_posteriores": norma.reformas_posteriores(n, sc["reference"])}
             for n in sorted(p["normas"] + [x for x in extra if x], key=lambda n: n["numero"])]
    # Bloque en que está el proceso (el que se decide ahora) y el de la actividad elegida, si es otro. Si la actividad
    # sigue dentro de la etapa del corte, el proceso aún está en ella: no se da por cumplida.
    if option.get("etapa") and option["etapa"] == model.stage_name(sc["cut_stage"]):
        en = sc["cut_stage"]
    else:
        en = sc["unlocked"] if sc["unlocked"] is not None else sc["cut_stage"]
    actual = model.stage_name(en)
    elegida = option.get("etapa") or actual
    flujo = (model.codigo or "").split()[0]
    return {
        "id": entry["clave"], "desde_cache": desde_cache, "simulado": entry.get("simulado", False),
        "causa": sc["number"], "modo": p["modo"], "corte": p["corte"], "fecha": sc["reference"].isoformat(),
        "paso": entry.get("paso"), "aviso": AVISO,
        "actividad": {k: option.get(k) for k in ("nodeId", "actividad", "familia", "familia_nombre", "tipo_providencia",
                                                 "emisor", "grupo", "procede", "puntaje", "por_que")} | {"clase": entry["clase"]},
        "firma": "secretaría" if option.get("emisor") == "secretario" else "juez",
        "documento": doc,
        "modelo": {"pedido": entry["modelo_pedido"], "respondio": entry["modelo"], "esfuerzo": entry["esfuerzo"],
                   "instrucciones": entry["instrucciones"], "uso": entry.get("uso"), "creado": entry.get("creado")},
        "confianza": conf,
        "justificacion": [{**{k: a[k] for k in ("articulo", "titulo", "motivo", "existe", "entregado", "pagina",
                                                 "reformas_posteriores", "avisos")},
                           "url": _cogep_url(a["pagina"]) if a["pagina"] else None} for a in arts["citados"]],
        "otras_leyes": arts["otras_leyes"],
        "ver_cogep": cogep,
        "camino": {
            "bloques": {"etapas": [{"numero": model.stage_num(i), "nombre": model.stage_name(i),
                                    "actual": model.stage_name(i) == actual, "elegida": model.stage_name(i) == elegida,
                                    "cumplida": en is not None and i < en}
                                   for i in range(len(model.stages))],
                        "flujo": model.codigo, "procedimiento": model.nombre,
                        "pdf": f"/api/harness/flujo-pdf?flujo={flujo}" if flujo else None},
            "actuaciones": [{"seq": s.seq, "id_providencia": s.raw.get("IdProvidencia"), "nombre": s.nombre,
                             "fecha": s.fecha[:10], "tipo": s.tipo, "especulada": bool(s.raw.get("_hipotetica")),
                             "texto": (sc["texts"].get(s.seq) or ("", ""))[0] or None,
                             "fuente": ctxmod._fuente((sc["texts"].get(s.seq) or ("", ""))[1]) if sc["texts"].get(s.seq) else None,
                             "pdf": _pdf_url(p["file"], pdfs[s.seq]) if s.seq in pdfs else None}
                            for s in sc["state"].steps],
            "articulos": [n["articulo"] for n in cogep],
            "requisitos": elems,
        },
        "datos_faltantes": verificacion.corchetes(doc),
        "datos_faltantes_modelo": resp["datos_faltantes"],
        "seudonimos_desconocidos": marcadores(doc),
        "seudonimizacion": dict(Counter(t.split("_")[0] for t in entry.get("seudonimos") or {})),
        "real": real, "comparacion": comparacion,
        "ruta": _public_route(sc),
        "supuesto_ruta": (f"Cada actuación especulada se dicta {HYP_GAP_DAYS} días hábiles después de la anterior, "
                          "sin impugnación de las partes.") if sc["ruta"] else None,
    }


# ── Documentos reales (sin tokens) ────────────────────────────────────────────────

def real_document(deps: Deps, file: str, seq: int) -> dict:
    """Providencia real ya dictada (clic en una actividad cumplida): HTML saneado, texto y PDF."""
    data = deps.load_case(file)
    if not isinstance(data, dict) or "error" in data:
        raise HarnessError(f"Causa inválida o desconocida: {file}")
    paso = next((x for x in data.get("pasos") or [] if x.get("seq") == seq), None)
    if paso is None:
        raise HarnessError("La actuación no existe en esta causa.", estado=404)
    number = _case_number(data, file)
    pdf, texto, fuente = None, paso.get("ProvidenciaTexto"), "texto de la providencia (SATJE)"
    folder = deps.cases_dir / number
    if folder.is_dir():
        docs = _documents(deps, number, data.get("pasos") or [], False)
        pdf = next((d["archivo"] for d in docs["documentos"] if (d.get("actuacion_vinculada") or {}).get("seq") == seq
                    and d["archivo"].lower().endswith(".pdf") and d.get("tipo_documental") != "boleta_citacion"), None)
        if not (isinstance(texto, str) and texto.strip()):
            # causas que solo traen PDF: el texto extraído del documento vinculado (o del expediente electrónico)
            texto, fuente = _texts_by_seq(docs, data.get("pasos") or []).get(seq, (None, None))
            if pdf is None and str(fuente or "").lower().endswith(".pdf"):
                pdf = fuente                        # el PDF del que sale el texto (p. ej., la boleta de citación)
    return {"seq": seq, "id_providencia": paso.get("IdProvidencia"), "nombre": paso.get("NombreProvidencia"),
            "fecha": str(paso.get("FechaProvidencia") or "")[:10], "tipo": paso.get("TipoProvidencia"),
            "html": sanear(paso.get("Providencia")), "texto": texto or None,
            "fuente": ctxmod._fuente(fuente) if texto else None, "pdf": _pdf_url(file, pdf) if pdf else None}


def case_pdf(deps: Deps, file: str, doc: str) -> Path:
    """Ruta de un PDF de la causa, solo si su nombre está en el listado de la carpeta (nunca una ruta arbitraria)."""
    data = deps.load_case(file)
    if not isinstance(data, dict) or "error" in data:
        raise HarnessError(f"Causa inválida o desconocida: {file}", estado=404)
    folder = deps.cases_dir / _case_number(data, file)
    if not folder.is_dir():
        raise HarnessError("La causa no tiene documentos PDF.", estado=404)
    found = next((f for f in folder.iterdir() if f.is_file() and f.name == doc and f.suffix.lower() == ".pdf"), None)
    if found is None:
        raise HarnessError("El documento no está en la carpeta de la causa.", estado=404)
    return found


def evaluate(deps: Deps, files: list[str], *, ocr: bool = False) -> dict:
    """Verificar en lote, sin redactar ni gastar tokens: ¿en qué posición ordena el Harness la actividad real?"""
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
            real_family = family_of(real["actividad_bpmn"] or real["nombre"])["id"]
            best_family = ranked[0]["familia"] if ranked else None
            rows.append({"causa": overview["causa"], "flujo": overview["flujo"], "corte": cut["corte"],
                         "real": real["actividad_bpmn"] or real["nombre"], "familia_real": real_family,
                         "recomendada": opts["recomendada"]["actividad"], "familia_recomendada": best_family,
                         "posicion_real": pos, "top1": pos == 1, "top3": bool(pos and pos <= 3),
                         "top1_familia": best_family == real_family, "en_opciones": pos is not None})
    ok = [r for r in rows if "error" not in r]

    def mean(v):
        return round(sum(v) / len(v), 4) if v else None

    def summary(sub):
        return {"cortes": len(sub), "top1": mean([1.0 if r["top1"] else 0.0 for r in sub]),
                "top3": mean([1.0 if r["top3"] else 0.0 for r in sub]),
                "top1_familia": mean([1.0 if r["top1_familia"] else 0.0 for r in sub]),
                "real_en_opciones": mean([1.0 if r["en_opciones"] else 0.0 for r in sub])}
    flows = sorted({r["flujo"] for r in ok})
    return {"cortes_evaluados": len(ok), "errores": len(rows) - len(ok),
            "por_flujo": {f: summary([r for r in ok if r["flujo"] == f]) for f in flows},
            **summary(ok), "filas": rows,
            "nota": "Solo el ordenamiento de opciones: la evaluación en lote no redacta ni llama al modelo."}
